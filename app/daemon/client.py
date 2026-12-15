import asyncio
import json
from abc import ABC, abstractmethod
from typing import Optional

from pydantic import BaseModel, Field, ValidationError


class DaemonUnavailableError(Exception):
    pass


class DaemonMalformedResponseError(Exception):
    pass


class DaemonRequest(BaseModel):
    request_id: str
    action: str
    session_id: str
    band_ids: list[str] = Field(default_factory=list)


class DaemonResponse(BaseModel):
    request_id: str
    acknowledged: bool
    session_id: str
    state: str
    message: Optional[str] = None


class DaemonClient(ABC):
    @abstractmethod
    async def start_session(
        self,
        request_id: str,
        session_id: str,
        band_ids: list[str],
    ) -> DaemonResponse:
        raise NotImplementedError

    @abstractmethod
    async def stop_session(
        self,
        request_id: str,
        session_id: str,
    ) -> DaemonResponse:
        raise NotImplementedError

    @abstractmethod
    async def check_available(self) -> bool:
        raise NotImplementedError


class UnixSocketDaemonClient(DaemonClient):
    def __init__(self, socket_path: str, timeout_seconds: float = 1.0) -> None:
        self.socket_path = socket_path
        self.timeout_seconds = timeout_seconds

    async def _open_connection(self):
        opener = getattr(asyncio, "open_unix_connection", None)
        if opener is None:
            raise DaemonUnavailableError(
                "Unix domain sockets are not available on this platform"
            )
        return await asyncio.wait_for(
            opener(self.socket_path),
            timeout=self.timeout_seconds,
        )

    async def _send(self, request: DaemonRequest) -> DaemonResponse:
        try:
            reader, writer = await self._open_connection()
        except (OSError, asyncio.TimeoutError, DaemonUnavailableError) as exc:
            raise DaemonUnavailableError("Daemon socket is unavailable") from exc

        try:
            writer.write((request.model_dump_json() + "\n").encode("utf-8"))
            await asyncio.wait_for(writer.drain(), timeout=self.timeout_seconds)
            line = await asyncio.wait_for(
                reader.readline(),
                timeout=self.timeout_seconds,
            )
        except asyncio.TimeoutError as exc:
            raise DaemonUnavailableError("Daemon acknowledgement timed out") from exc
        finally:
            writer.close()
            await writer.wait_closed()

        if not line:
            raise DaemonMalformedResponseError("Daemon returned an empty response")
        try:
            payload = json.loads(line.decode("utf-8"))
            response = DaemonResponse.model_validate(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            raise DaemonMalformedResponseError(
                "Daemon response does not match the proposed contract"
            ) from exc

        if response.request_id != request.request_id:
            raise DaemonMalformedResponseError(
                "Daemon acknowledgement has a mismatched request_id"
            )
        if not response.acknowledged:
            raise DaemonUnavailableError(
                response.message or "Daemon rejected the request"
            )
        return response

    async def start_session(
        self,
        request_id: str,
        session_id: str,
        band_ids: list[str],
    ) -> DaemonResponse:
        return await self._send(
            DaemonRequest(
                request_id=request_id,
                action="start_simulated_session",
                session_id=session_id,
                band_ids=band_ids,
            )
        )

    async def stop_session(
        self,
        request_id: str,
        session_id: str,
    ) -> DaemonResponse:
        return await self._send(
            DaemonRequest(
                request_id=request_id,
                action="stop_simulated_session",
                session_id=session_id,
            )
        )

    async def check_available(self) -> bool:
        try:
            reader, writer = await self._open_connection()
            writer.close()
            await writer.wait_closed()
            return True
        except (OSError, asyncio.TimeoutError, DaemonUnavailableError):
            return False
