import uuid

from app.daemon.client import DaemonClient, DaemonResponse


class MockDaemonClient(DaemonClient):
    def __init__(self, fail_start: bool = False) -> None:
        self.fail_start = fail_start

    async def start_session(
        self,
        request_id: str,
        session_id: str,
        band_ids: list[str],
    ) -> DaemonResponse:
        if self.fail_start:
            return DaemonResponse(
                request_id=request_id,
                acknowledged=False,
                session_id=session_id,
                state="FAILED",
                message="Mock daemon configured to reject session start",
            )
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
        return DaemonResponse(
            request_id=request_id,
            acknowledged=True,
            session_id=session_id,
            state="COMPLETED",
        )

    async def check_available(self) -> bool:
        return not self.fail_start
