from fastapi import APIRouter, HTTPException, Query, Request, status

from app.core.bands import MAX_SESSION_DURATION_SECONDS, SUPPORTED_BANDS
from app.daemon.client import (
    DaemonMalformedResponseError,
    DaemonUnavailableError,
)
from app.schemas.control_sim import BandOption, ControlSimConfig
from app.schemas.session import (
    CreateSessionRequest,
    HistoryEventResponse,
    SessionRecord,
    SessionResponse,
)
from app.services.session_manager import SessionConflictError


router = APIRouter(prefix="/api/v1/control-sim", tags=["control-simulation"])


def session_response(request: Request, session: SessionRecord) -> SessionResponse:
    manager = request.app.state.session_manager
    return SessionResponse(
        session_id=session.session_id,
        band_ids=session.band_ids,
        created_at=session.created_at,
        started_at=session.started_at,
        expires_at=session.expires_at,
        status=session.status,
        operating_mode=session.operating_mode,
        remaining_seconds=manager.remaining_seconds(session),
        completion=session.completion,
    )


def history_event_response(
    request: Request, session: SessionRecord
) -> HistoryEventResponse:
    session_data = session_response(request, session)
    operating_mode = session.operating_mode.upper()
    status = session.status.value
    is_simulated = operating_mode == "SIMULATION"
    status_suffix = {
        "RUNNING": "ACTIVE",
        "STARTING": "ACTIVE",
        "STOPPING": "STOPPING",
        "COMPLETED": "COMPLETED",
        "FAILED": "FAILED",
        "INTERRUPTED": "INTERRUPTED",
        "IDLE": "IDLE",
    }.get(status, status)
    title = (
        f"{'SIMULATED_' if is_simulated else ''}JAMMING_{status_suffix}"
    )
    source = "SIMULATED" if is_simulated else operating_mode
    severity = "WARNING" if status in {"FAILED", "INTERRUPTED"} else "INFO"
    status_label = "WARNING" if severity == "WARNING" else source
    frequency_data = [
        {
            "band_id": identifier,
            "display_label": display_label,
        }
        for identifier, display_label in SUPPORTED_BANDS
        if identifier in session.band_ids
    ]
    return HistoryEventResponse(
        **session_data.model_dump(),
        timestamp=session.created_at,
        event_type="JAMMING_SESSION",
        title=title,
        description=(
            f"Jamming session {session.session_id} "
            f"{status_suffix.lower()} for bands "
            f"{', '.join(session.band_ids)}"
        ),
        source=source,
        severity=severity,
        status_label=status_label,
        icon="JAMMING" if status in {"RUNNING", "STARTING"} else "WARNING",
        detection_data=None,
        frequency_data=frequency_data,
    )


@router.get("/config", response_model=ControlSimConfig)
async def get_control_sim_config() -> ControlSimConfig:
    return ControlSimConfig(
        bands=[
            BandOption(identifier=identifier, display_label=display_label)
            for identifier, display_label in SUPPORTED_BANDS
        ],
        max_session_duration_seconds=MAX_SESSION_DURATION_SECONDS,
    )


@router.post(
    "/sessions",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_session(
    payload: CreateSessionRequest,
    request: Request,
) -> SessionResponse:
    manager = request.app.state.session_manager
    try:
        session = await manager.create_session(payload.band_ids)
    except DaemonUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "daemon_unavailable",
                "message": str(exc),
            },
        ) from exc
    except DaemonMalformedResponseError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "malformed_daemon_response",
                "message": str(exc),
            },
        ) from exc
    except SessionConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "active_session_exists",
                "message": "A simulated session is already active",
                "session_id": exc.session_id,
            },
        ) from exc
    return session_response(request, session)


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str, request: Request) -> SessionResponse:
    manager = request.app.state.session_manager
    try:
        session = await manager.get_session(session_id)
    except DaemonUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "daemon_unavailable",
                "message": str(exc),
            },
        ) from exc
    except DaemonMalformedResponseError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "malformed_daemon_response",
                "message": str(exc),
            },
        ) from exc
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "session_not_found", "message": "Session was not found"},
        )
    return session_response(request, session)


@router.post("/sessions/{session_id}/stop", response_model=SessionResponse)
async def stop_session(session_id: str, request: Request) -> SessionResponse:
    manager = request.app.state.session_manager
    try:
        session = await manager.stop_session(session_id)
    except DaemonUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "daemon_unavailable",
                "message": str(exc),
            },
        ) from exc
    except DaemonMalformedResponseError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "malformed_daemon_response",
                "message": str(exc),
            },
        ) from exc
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "session_not_found", "message": "Session was not found"},
        )
    return session_response(request, session)


@router.get("/history", response_model=list[HistoryEventResponse])
async def get_history(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[HistoryEventResponse]:
    manager = request.app.state.session_manager
    try:
        sessions = await manager.get_history(limit)
    except DaemonUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "daemon_unavailable",
                "message": str(exc),
            },
        ) from exc
    except DaemonMalformedResponseError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "malformed_daemon_response",
                "message": str(exc),
            },
        ) from exc
    return [history_event_response(request, session) for session in sessions]

