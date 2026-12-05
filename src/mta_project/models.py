"""Request models for the existing MTA API v1."""

from datetime import datetime

from pydantic import BaseModel, Field


class Heartbeat(BaseModel):
    device_id: str
    state: str
    active_error: str


class DeviceEvent(BaseModel):
    event_id: str
    device_id: str
    event_type: str
    session_id: str | None = None
    created_at: datetime
    data: dict = Field(default_factory=dict)
