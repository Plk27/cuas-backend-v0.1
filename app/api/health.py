from fastapi import APIRouter, Request
from pydantic import BaseModel


router = APIRouter(prefix="/api/v1", tags=["health"])


class DependencyStatus(BaseModel):
    available: bool
    status: str


class HealthResponse(BaseModel):
    status: str
    backend: DependencyStatus
    database: DependencyStatus
    simulated_daemon: DependencyStatus


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    manager = getattr(request.app.state, "session_manager", None)
    database_available = await manager.check_database() if manager else False
    daemon = getattr(request.app.state, "daemon", None)
    daemon_available = await daemon.check_available() if daemon else False
    return HealthResponse(
        status="ok",
        backend=DependencyStatus(available=True, status="available"),
        database=DependencyStatus(
            available=database_available,
            status="available" if database_available else "unavailable",
        ),
        simulated_daemon=DependencyStatus(
            available=daemon_available,
            status="available" if daemon_available else "unavailable",
        ),
    )

