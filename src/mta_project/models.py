import enum
import uuid

import sqlalchemy as sa
from sqlmodel import Field, SQLModel


class DeviceState(enum.StrEnum):
    IDLE = enum.auto()


class Device(SQLModel, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    state: DeviceState = Field(
        DeviceState.IDLE, 
        sa_column=sa.Column(sa.Enum(DeviceState))
    )
    active_error: str = "NONE"
    name: str | None = None
    location: str | None = None
    last_seen: str | None = None
    
    __tablename__ = "devices"  # pyright: ignore[reportAssignmentType]


class DeviceError(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    code: str
    details: str = "{}"
    occured_at: str
    cleared_at: str
    device_id: uuid.UUID = Field(foreign_key="devices.id")
    set_event_id: uuid.UUID = Field(foreign_key="events.id")
    clear_event_id: uuid.UUID = Field(foreign_key="events.id")

    __tablename__ = "device_errors"  # pyright: ignore[reportAssignmentType]

class Product(SQLModel, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str | None = None

    __tablename__ = "products"  # pyright: ignore[reportAssignmentType]


class Event(SQLModel, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    type: str
    created_at: str
    data: str = "{}"
    device_id: uuid.UUID = Field(foreign_key="devices.id")
    session_id: uuid.UUID | None

    __tablename__ = "events"  # pyright: ignore[reportAssignmentType]


class Inventory(SQLModel, table=True):
    device_id: uuid.UUID = Field(primary_key=True, foreign_key="devices.id")
    product_id: uuid.UUID = Field(primary_key=True, foreign_key="products.id")
    quantity: int = 0


class Sale(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    price: int
    payment: str
    dispense: str
    sold_at: str
    session_id: uuid.UUID
    device_id: uuid.UUID = Field(foreign_key="devices.id")
    product_id: uuid.UUID = Field(foreign_key="products.id")
    event_id: uuid.UUID = Field(foreign_key="events.id")

    __tablename__ = "sales"  # pyright: ignore[reportAssignmentType]

