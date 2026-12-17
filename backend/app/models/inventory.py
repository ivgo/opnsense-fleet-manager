"""Inventory models for client devices discovered via ARP/DHCP/LLDP.

These models are independent of the existing Device model – they represent
*endpoint* devices that are not managed OPNsense firewalls but are observed on
the network.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow


class ClientSource(str, Enum):
    ARP = "arp"
    DHCP = "dhcp"
    LLDP = "lldp"


class ClientStatus(str, Enum):
    ACTIVE = "active"
    BLOCKED = "blocked"
    PAUSED = "paused"


class ClientDevice(Base):
    __tablename__ = "client_devices"
    __table_args__ = (
        Index("ix_client_devices_mac", "mac_address", unique=True),
        Index("ix_client_devices_tenant_source", "tenant_id", "source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("devices.id"), nullable=True, index=True
    )

    mac_address: Mapped[str] = mapped_column(String(17), nullable=False)  # AA:BB:CC:DD:EE:FF
    ip_address: Mapped[str | None] = mapped_column(String, nullable=True)
    hostname: Mapped[str | None] = mapped_column(String, nullable=True)
    vendor: Mapped[str | None] = mapped_column(String, nullable=True)

    source: Mapped[ClientSource] = mapped_column(
        SAEnum(ClientSource, native_enum=False, length=16), nullable=False
    )
    status: Mapped[ClientStatus] = mapped_column(
        SAEnum(ClientStatus, native_enum=False, length=16),
        nullable=False,
        default=ClientStatus.ACTIVE,
    )
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    def __repr__(self) -> str:
        return f"<ClientDevice {self.mac_address} ({self.ip_address}) status={self.status}>"
