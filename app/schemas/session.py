from datetime import datetime
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from pydantic import BaseModel

from app.schemas.control_sim import BandSelection


class SessionStatus(str, Enum):
    IDLE = "IDLE"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"


class CreateSessionRequest(BandSelection):
    pass


@dataclass
class SessionRecord:
    session_id: str
    band_ids: list[str]
    created_at: datetime
    started_at: datetime
    expires_at: datetime
    status: SessionStatus
    operating_mode: str
    completion: Optional[str] = None


class SessionResponse(BaseModel):
    session_id: str
    band_ids: list[str]
    created_at: datetime
    started_at: datetime
    expires_at: datetime
    status: SessionStatus
    operating_mode: str
    remaining_seconds: int
    completion: Optional[str] = None


class HistoryEventResponse(SessionResponse):
    timestamp: datetime
    event_type: str
    title: str
    description: str
    source: str
    severity: str
    status_label: str
    icon: str
    detection_data: Optional[dict] = None
    frequency_data: list[dict]

