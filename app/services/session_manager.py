import asyncio
import json
import logging
import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.bands import MAX_SESSION_DURATION_SECONDS
from app.database.models import (
    SessionRecordModel,
    SessionTransitionModel,
    SystemEventModel,
)
from app.daemon.client import (
    DaemonClient,
    DaemonMalformedResponseError,
    DaemonUnavailableError,
)
from app.schemas.session import SessionStatus


logger = logging.getLogger("cuas")
NowProvider = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class SessionManager:
    def __init__(
        self,
        engine: AsyncEngine,
        session_maker: async_sessionmaker[AsyncSession],
        now_provider: NowProvider = utc_now,
        max_duration_seconds: int = MAX_SESSION_DURATION_SECONDS,
        daemon: Optional[DaemonClient] = None,
    ) -> None:
        self._engine = engine
        self._sessions = session_maker
        self._now = now_provider
        self._max_duration_seconds = max_duration_seconds
        self._daemon = daemon
        self._timer_task: Optional[asyncio.Task] = None

    @staticmethod
    def _from_model(model: SessionRecordModel):
        from app.schemas.session import SessionRecord

        return SessionRecord(
            session_id=model.session_id,
            band_ids=json.loads(model.band_ids),
            created_at=as_aware(model.created_at),
            started_at=as_aware(model.started_at),
            expires_at=as_aware(model.expires_at),
            status=SessionStatus(model.status),
            operating_mode=model.operating_mode,
            completion=model.completion,
        )

    async def _record_transition(
        self,
        db: AsyncSession,
        session_id: str,
        from_status: Optional[str],
        to_status: str,
        detail: Optional[str] = None,
    ) -> None:
        db.add(
            SessionTransitionModel(
                session_id=session_id,
                from_status=from_status,
                to_status=to_status,
                transitioned_at=self._now(),
                detail=detail,
            )
        )

    async def _record_event(
        self,
        db: AsyncSession,
        event_type: str,
        session_id: Optional[str],
        detail: Optional[str] = None,
    ) -> None:
        db.add(
            SystemEventModel(
                event_type=event_type,
                session_id=session_id,
                occurred_at=self._now(),
                detail=detail,
            )
        )

    async def recover_interrupted_sessions(self) -> int:
        async with self._sessions() as db:
            result = await db.execute(
                select(SessionRecordModel).where(
                    SessionRecordModel.status.in_(["RUNNING", "STARTING", "STOPPING"])
                )
            )
            records = list(result.scalars().all())
            for record in records:
                old_status = record.status
                record.status = SessionStatus.INTERRUPTED.value
                record.completion = "backend_restarted"
                await self._record_transition(
                    db,
                    record.session_id,
                    old_status,
                    SessionStatus.INTERRUPTED.value,
                    "backend_restarted",
                )
                await self._record_event(
                    db,
                    "session_interrupted",
                    record.session_id,
                    "backend_restarted",
                )
            await db.commit()
            return len(records)

    async def create_session(self, band_ids: list[str]):
        now = self._now()
        session_id = str(uuid.uuid4())
        request_id = str(uuid.uuid4())

        async with self._sessions() as db:
            result = await db.execute(
                select(SessionRecordModel).where(
                    SessionRecordModel.status.in_(["RUNNING", "STARTING"])
                )
            )
            active_records = list(result.scalars().all())
            for active in active_records:
                await self._expire_if_due(db, active)
            await db.commit()

        if self._daemon is not None:
            ack = await self._daemon.start_session(
                request_id,
                session_id,
                band_ids,
            )
            if not ack.acknowledged:
                raise DaemonUnavailableError(
                    ack.message or "Daemon rejected session start"
                )

        async with self._sessions() as db:
            result = await db.execute(
                select(SessionRecordModel).where(
                    SessionRecordModel.status.in_(["RUNNING", "STARTING"])
                )
            )
            active_records = list(result.scalars().all())
            for active in active_records:
                expires_at = as_aware(active.expires_at)
                if now >= expires_at:
                    active.status = SessionStatus.COMPLETED.value
                    active.completion = "maximum_session_duration_reached"
                    await self._record_transition(
                        db,
                        active.session_id,
                        SessionStatus.RUNNING.value,
                        SessionStatus.COMPLETED.value,
                        "maximum_session_duration_reached",
                    )
                else:
                    await db.commit()
                    raise SessionConflictError(active.session_id)

            model = SessionRecordModel(
                session_id=session_id,
                band_ids=json.dumps(list(band_ids)),
                created_at=now,
                started_at=now,
                expires_at=now + timedelta(seconds=self._max_duration_seconds),
                status=SessionStatus.RUNNING.value,
                operating_mode="SIMULATION",
                completion=None,
            )
            db.add(model)
            await self._record_transition(
                db,
                session_id,
                None,
                SessionStatus.RUNNING.value,
                "session_created_and_started",
            )
            await self._record_event(db, "session_created", session_id)
            await self._record_event(db, "session_started", session_id)
            await db.commit()
            await db.refresh(model)

        logger.info(
            "session_created_and_started",
            extra={"event": "session_created", "session_id": session_id},
        )
        return self._from_model(model)

    async def get_session(self, session_id: str):
        async with self._sessions() as db:
            model = await db.get(SessionRecordModel, session_id)
            if model is None:
                return None
            await self._expire_if_due(db, model)
            await db.commit()
            await db.refresh(model)
            return self._from_model(model)

    async def get_history(self, limit: int = 100):
        async with self._sessions() as db:
            result = await db.execute(
                select(SessionRecordModel)
                .order_by(SessionRecordModel.created_at.desc())
                .limit(limit)
            )
            records = list(result.scalars().all())
            for record in records:
                await self._expire_if_due(db, record)
            await db.commit()
            return [self._from_model(record) for record in records]

    async def display_id_map(self) -> dict[str, str]:
        async with self._sessions() as db:
            result = await db.execute(
                select(SessionRecordModel.session_id)
                .order_by(
                    SessionRecordModel.created_at.asc(),
                    SessionRecordModel.session_id.asc(),
                )
            )
            session_ids = list(result.scalars().all())
        return {
            session_id: f"S{index}"
            for index, session_id in enumerate(session_ids, start=1)
        }

    async def display_id_for(self, session_id: str) -> str:
        display_ids = await self.display_id_map()
        return display_ids.get(session_id, "S?")

    async def stop_session(self, session_id: str):
        async with self._sessions() as db:
            model = await db.get(SessionRecordModel, session_id)
            if model is None:
                return None

            await self._expire_if_due(db, model)
            if model.status not in {"RUNNING", "STARTING"}:
                await db.commit()
                await db.refresh(model)
                return self._from_model(model)

            if self._daemon is not None:
                ack = await self._daemon.stop_session(
                    str(uuid.uuid4()),
                    session_id,
                )
                if not ack.acknowledged:
                    raise DaemonUnavailableError(
                        ack.message or "Daemon rejected session stop"
                    )

            old_status = model.status
            model.status = SessionStatus.INTERRUPTED.value
            model.completion = "manually_stopped"
            await self._record_transition(
                db,
                session_id,
                old_status,
                SessionStatus.INTERRUPTED.value,
                "manually_stopped",
            )
            await self._record_event(db, "session_stopped", session_id)
            await db.commit()
            await db.refresh(model)

        logger.info(
            "session_stopped",
            extra={"event": "session_stopped", "session_id": session_id},
        )
        return self._from_model(model)

    async def _expire_if_due(
        self,
        db: AsyncSession,
        model: SessionRecordModel,
    ) -> None:
        if (
            model.status in {"RUNNING", "STARTING"}
            and self._now() >= as_aware(model.expires_at)
        ):
            if self._daemon is not None:
                ack = await self._daemon.stop_session(
                    str(uuid.uuid4()),
                    model.session_id,
                )
                if not ack.acknowledged:
                    raise DaemonUnavailableError(
                        ack.message or "Daemon rejected session stop"
                    )

            old_status = model.status
            model.status = SessionStatus.COMPLETED.value
            model.completion = "maximum_session_duration_reached"
            await self._record_transition(
                db,
                model.session_id,
                old_status,
                SessionStatus.COMPLETED.value,
                "maximum_session_duration_reached",
            )
            await self._record_event(
                db,
                "session_completed",
                model.session_id,
            )

    def remaining_seconds(self, session) -> int:
        if session.status not in {SessionStatus.RUNNING, SessionStatus.STARTING}:
            return 0
        remaining = (session.expires_at - self._now()).total_seconds()
        return max(0, math.ceil(remaining))

    async def start_timer(self) -> None:
        if self._timer_task is not None:
            return

        async def sweep_expired_sessions() -> None:
            while True:
                await asyncio.sleep(0.25)
                async with self._sessions() as db:
                    result = await db.execute(
                        select(SessionRecordModel).where(
                            SessionRecordModel.status.in_(["RUNNING", "STARTING"])
                        )
                    )
                    records = list(result.scalars().all())
                    for record in records:
                        try:
                            await self._expire_if_due(db, record)
                        except (DaemonUnavailableError, DaemonMalformedResponseError) as exc:
                            logger.warning(
                                "session_expiry_stop_failed",
                                extra={
                                    "event": "session_expiry_stop_failed",
                                    "session_id": record.session_id,
                                    "error": str(exc),
                                },
                            )
                    await db.commit()

        self._timer_task = asyncio.create_task(sweep_expired_sessions())

    async def stop_timer(self) -> None:
        if self._timer_task is None:
            return
        self._timer_task.cancel()
        try:
            await self._timer_task
        except asyncio.CancelledError:
            pass
        self._timer_task = None

    async def check_database(self) -> bool:
        try:
            async with self._engine.connect() as connection:
                await connection.exec_driver_sql("SELECT 1")
            return True
        except Exception:
            return False


class SessionConflictError(Exception):
    def __init__(self, session_id: str) -> None:
        super().__init__("A simulated session is already active")
        self.session_id = session_id
