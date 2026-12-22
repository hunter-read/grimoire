"""Connections to other services, and what was sent to them.

A connector add-on describes a service - a virtual tabletop, a chat bot - that
Grimoire can send maps, tokens, audio, handouts and characters to. Each user
connects with their own key. See ``backend/services/connectors``.
"""
import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, _utcnow, _uuid


class ConnectorConnection(Base):
    """One user's key for one server of a connector's service.

    A user may have several for one connector: one for the server's own
    address, set by an admin, and any number of their own (a friend's virtual
    tabletop, one they run themselves), one per address.

    The key is stored only sealed under SECRET_KEY (``token_vault.seal_secret``),
    which backups do not hold, so a copy of the database cannot use it. Nothing
    returns it: the API reports ``credential_hint``, its last few characters.

    ``address`` is the address the key was saved for. ``uses_instance`` says it
    was the server's own address, set by an admin; if that changes, the key is
    not sent to the new one until its owner saves it again. A key is only ever
    sent to the address it was given for.
    """

    __tablename__ = "connector_connections"
    __table_args__ = (
        UniqueConstraint("user_id", "connector_id", "address", name="uq_connector_connection"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    connector_id: Mapped[str] = mapped_column(String(64), nullable=False)
    address: Mapped[str] = mapped_column(String(500), nullable=False)
    uses_instance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The user's own name for it ("Mira's table"); empty for the server's own.
    label: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    credential_sealed: Mapped[str] = mapped_column(Text, nullable=False)
    credential_hint: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    # Who the key belongs to on the other side, when the service says.
    account: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    checked_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)


class ConnectorSend(Base):
    """One item sent through a connector, so sending it again can update it.

    ``targets`` is the canonical JSON of the targets picked (a campaign id), and
    ``remote_id`` what the service called the result, when the connector keeps
    one. Rows go with their user; an item that no longer exists leaves a row
    nothing reads.
    """

    __tablename__ = "connector_sends"
    __table_args__ = (
        Index("ix_connector_sends_item", "user_id", "connector_id", "content_kind", "item_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    connector_id: Mapped[str] = mapped_column(String(64), nullable=False)
    address: Mapped[str] = mapped_column(String(500), nullable=False)
    content_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    item_id: Mapped[str] = mapped_column(String(64), nullable=False)
    targets: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    remote_id: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    sent_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
