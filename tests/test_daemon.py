import asyncio

import pytest

from app.daemon.client import (
    DaemonMalformedResponseError,
    UnixSocketDaemonClient,
)
from app.daemon.mock_client import MockDaemonClient
from app.daemon.client import DaemonResponse
from pydantic import ValidationError


def test_mock_daemon_acknowledges_start_and_stop():
    async def exercise():
        daemon = MockDaemonClient()
        started = await daemon.start_session(
            "request-1",
            "session-1",
            ["band_420_450"],
        )
        stopped = await daemon.stop_session("request-2", "session-1")
        available = await daemon.check_available()
        return started, stopped, available

    started, stopped, available = asyncio.run(exercise())
    assert started.acknowledged is True
    assert started.request_id == "request-1"
    assert stopped.acknowledged is True
    assert available is True


def test_unix_socket_daemon_reports_unavailability():
    client = UnixSocketDaemonClient(
        r"C:\temporarily-missing\cuas-daemon.sock",
        timeout_seconds=0.05,
    )

    async def check():
        return await client.check_available()

    assert asyncio.run(check()) is False


def test_malformed_daemon_response_is_rejected():
    with pytest.raises(ValidationError):
        DaemonResponse.model_validate(
            {
                "request_id": "request-1",
                "acknowledged": "not-a-boolean",
                "session_id": "session-1",
            }
        )
