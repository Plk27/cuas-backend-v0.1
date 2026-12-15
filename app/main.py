import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.control_sim import router as control_sim_router
from app.api.health import router as health_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.database.database import create_database_engine
from app.database.models import Base
from app.daemon.client import UnixSocketDaemonClient
from app.daemon.mock_client import MockDaemonClient
from app.services.session_manager import SessionManager
from sqlalchemy.ext.asyncio import async_sessionmaker


logger = logging.getLogger("cuas")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_database_engine(settings.database_url)
    app.state.database_engine = engine
    session_maker = async_sessionmaker(
        engine,
        expire_on_commit=False,
    )
    app.state.session_maker = session_maker
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    daemon = (
        MockDaemonClient()
        if settings.mock_daemon
        else UnixSocketDaemonClient(
            settings.daemon_socket_path,
            settings.daemon_timeout_seconds,
        )
    )
    app.state.daemon = daemon
    app.state.session_manager = SessionManager(
        engine=engine,
        session_maker=session_maker,
        daemon=daemon,
    )
    interrupted_count = await app.state.session_manager.recover_interrupted_sessions()
    if interrupted_count:
        logger.warning(
            "interrupted_sessions_detected",
            extra={"event": "interrupted_sessions_detected", "count": interrupted_count},
        )
    await app.state.session_manager.start_timer()
    logger.info("backend_startup", extra={"event": "backend_startup"})
    yield
    await app.state.session_manager.stop_timer()
    await engine.dispose()
    logger.info("backend_shutdown", extra={"event": "backend_shutdown"})


settings = get_settings()
configure_logging(settings.log_level)

app = FastAPI(
    title="CUAS C2 Backend",
    version="0.1.0",
    description="FastAPI backend for CUAS jamming control simulation.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(health_router)
app.include_router(control_sim_router)

