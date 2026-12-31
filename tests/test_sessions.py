from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app
from app.schemas.session import SessionStatus


def test_session_creation_status_and_stop():
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/control-sim/sessions",
            json={"band_ids": ["band_420_450", "band_2400_2500"]},
        )
        assert created.status_code == 201
        body = created.json()
        assert body["status"] == "RUNNING"
        assert body["operating_mode"] == "SIMULATION"
        assert body["display_id"].startswith("S")
        assert body["created_at_ist"].endswith("+05:30")
        assert 0 < body["remaining_seconds"] <= 30

        session_id = body["session_id"]
        fetched = client.get(f"/api/v1/control-sim/sessions/{session_id}")
        assert fetched.status_code == 200

        stopped = client.post(
            f"/api/v1/control-sim/sessions/{session_id}/stop"
        )
        assert stopped.status_code == 200
        assert stopped.json()["status"] == "INTERRUPTED"
        assert stopped.json()["remaining_seconds"] == 0


def test_duplicate_active_session_is_rejected():
    with TestClient(app) as client:
        first = client.post(
            "/api/v1/control-sim/sessions",
            json={"band_ids": ["band_860_930"]},
        )
        assert first.status_code == 201

        duplicate = client.post(
            "/api/v1/control-sim/sessions",
            json={"band_ids": ["band_1170_1280"]},
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["detail"]["code"] == "active_session_exists"


def test_empty_selection_is_rejected():
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/control-sim/sessions",
            json={"band_ids": []},
        )
    assert response.status_code == 422


def test_unknown_session_and_stop_return_not_found():
    with TestClient(app) as client:
        fetched = client.get("/api/v1/control-sim/sessions/missing")
        stopped = client.post("/api/v1/control-sim/sessions/missing/stop")

    assert fetched.status_code == 404
    assert stopped.status_code == 404


def test_session_persists_in_history():
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/control-sim/sessions",
            json={"band_ids": ["band_420_450"]},
        )
        assert created.status_code == 201
        session_id = created.json()["session_id"]

        history = client.get("/api/v1/control-sim/history")

    assert history.status_code == 200
    matching_event = next(
        event for event in history.json() if event["session_id"] == session_id
    )
    assert matching_event["event_type"] == "JAMMING_SESSION"
    assert matching_event["display_id"].startswith("S")
    assert matching_event["timestamp_ist"].endswith("+05:30")
    assert "timestamp" not in matching_event
    assert "created_at" not in matching_event
    assert "started_at" not in matching_event
    assert "expires_at" not in matching_event
    assert "remaining_seconds" not in matching_event
    assert "frequency_data" not in matching_event
    assert "detection_data" not in matching_event
    assert matching_event["title"] == "SIMULATED_JAMMING_ACTIVE"
    assert matching_event["source"] == "SIMULATED"
    assert matching_event["status_label"] == "SIMULATED"


def test_restart_marks_active_session_interrupted():
    with TestClient(app) as first_client:
        created = first_client.post(
            "/api/v1/control-sim/sessions",
            json={"band_ids": ["band_860_930"]},
        )
        session_id = created.json()["session_id"]

    with TestClient(app) as restarted_client:
        recovered = restarted_client.get(
            f"/api/v1/control-sim/sessions/{session_id}"
        )

    assert recovered.status_code == 200
    assert recovered.json()["status"] == "INTERRUPTED"
    assert recovered.json()["completion"] == "backend_restarted"


def test_expiry_uses_injected_deadline(tmp_path):
    import asyncio

    from app.database.database import create_database_engine
    from app.database.models import Base
    from app.daemon.mock_client import MockDaemonClient
    from app.services.session_manager import SessionManager
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from datetime import datetime, timedelta, timezone

    async def exercise():
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        database_url = "sqlite:///" + str(tmp_path / "expiry.db").replace("\\", "/")
        engine = create_database_engine(database_url)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        manager = SessionManager(
            engine=engine,
            session_maker=maker,
            now_provider=lambda: now,
            daemon=MockDaemonClient(),
        )
        session = await manager.create_session(["band_420_450"])
        assert session.status == SessionStatus.RUNNING

        now = now + timedelta(seconds=31)
        manager._now = lambda: now
        refreshed = await manager.get_session(session.session_id)
        await engine.dispose()
        return refreshed

    refreshed = asyncio.run(exercise())
    assert refreshed is not None
    assert refreshed.status == SessionStatus.COMPLETED
    assert refreshed.completion == "maximum_session_duration_reached"


def test_expiry_sends_daemon_stop_before_completion(tmp_path):
    import asyncio

    from app.database.database import create_database_engine
    from app.database.models import Base
    from app.daemon.client import DaemonClient, DaemonResponse
    from app.services.session_manager import SessionManager
    from sqlalchemy.ext.asyncio import async_sessionmaker

    class RecordingDaemon(DaemonClient):
        def __init__(self):
            self.stop_calls = []

        async def start_session(
            self,
            request_id: str,
            session_id: str,
            band_ids: list[str],
        ) -> DaemonResponse:
            return DaemonResponse(
                request_id=request_id,
                acknowledged=True,
                session_id=session_id,
                state="RUNNING",
            )

        async def stop_session(
            self,
            request_id: str,
            session_id: str,
        ) -> DaemonResponse:
            self.stop_calls.append(session_id)
            return DaemonResponse(
                request_id=request_id,
                acknowledged=True,
                session_id=session_id,
                state="COMPLETED",
            )

        async def check_available(self) -> bool:
            return True

    async def exercise():
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        database_url = "sqlite:///" + str(tmp_path / "stop-on-expiry.db").replace("\\", "/")
        engine = create_database_engine(database_url)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        daemon = RecordingDaemon()
        manager = SessionManager(
            engine=engine,
            session_maker=maker,
            now_provider=lambda: now,
            daemon=daemon,
        )
        session = await manager.create_session(["band_420_450"])
        now = now + timedelta(seconds=31)
        manager._now = lambda: now
        await manager.start_timer()
        await asyncio.sleep(0.4)
        await manager.stop_timer()
        refreshed = await manager.get_session(session.session_id)
        await engine.dispose()
        return refreshed, daemon.stop_calls

    refreshed, stop_calls = asyncio.run(exercise())
    assert refreshed is not None
    assert refreshed.status == SessionStatus.COMPLETED
    assert refreshed.completion == "maximum_session_duration_reached"
    assert stop_calls == [refreshed.session_id]
