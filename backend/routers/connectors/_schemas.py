"""Request/response models for connectors (sending content to other services)."""
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field


class ConnectorTarget(BaseModel):
    label: str
    required: bool


class ConnectorChoice(BaseModel):
    value: Union[str, int, float, bool]
    label: str


class ConnectorOption(BaseModel):
    """A setting the send dialog offers, as the add-on declares it."""

    label: str
    type: Literal["boolean", "number", "text", "select"]
    default: Union[str, int, float, bool, None] = None
    help: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    choices: list[ConnectorChoice] = Field(default_factory=list)


class ConnectorSendKind(BaseModel):
    """One kind of content a connector takes, and what the send dialog asks for."""

    label: str = ""
    targets: dict[str, ConnectorTarget]
    options: dict[str, ConnectorOption]


class ConnectorConnectionInfo(BaseModel):
    """The caller's saved connection. Never carries the key itself."""

    address: str
    uses_instance: bool
    # The key's last few characters, or "" for a short key.
    key_hint: str
    account: Optional[str] = None
    checked_at: Optional[str] = None
    updated_at: Optional[str] = None
    # Why the connection cannot be used now: "address_changed", "own_address_off"
    # or "key_unreadable". Null when it can.
    problem: Optional[str] = None


class ConnectorInfo(BaseModel):
    id: str
    name: str
    description: str = ""
    homepage: str = ""
    address_label: str = ""
    address_placeholder: str = ""
    # The add-on names one public service; nobody chooses an address.
    fixed_address: bool
    # The server's own address for this service, set by an admin, if any.
    instance_address: Optional[str] = None
    # Where people open the server's own service in a browser, when it differs
    # (the address above may be a Docker one). Links are built on it.
    instance_public_address: Optional[str] = None
    # Whether users may enter their own (public, https) address.
    user_addresses: bool
    key_label: str = ""
    key_help: str = ""
    key_help_url: str = ""
    sends: dict[str, ConnectorSendKind]
    connection: Optional[ConnectorConnectionInfo] = None
    # Admins only: the instance address is pinned by CONNECTOR_ADDRESSES.
    instance_address_pinned: Optional[bool] = None
    # Admins only: the public address is pinned by CONNECTOR_ADDRESSES.
    instance_public_address_pinned: Optional[bool] = None


class ConnectorList(BaseModel):
    connectors: list[ConnectorInfo]


class ConnectionSave(BaseModel):
    """Save a key. ``address`` null or empty means the server's own address."""

    address: Optional[str] = Field(default=None, max_length=500)
    key: str = Field(max_length=1000)


class ConnectorAdminSettings(BaseModel):
    """An admin's settings for a connector. An omitted field is left as it is;
    an empty ``instance_address`` or ``instance_public_address`` clears it."""

    instance_address: Optional[str] = Field(default=None, max_length=500)
    instance_public_address: Optional[str] = Field(default=None, max_length=500)
    allow_user_addresses: Optional[bool] = None


class TargetOption(BaseModel):
    id: str
    name: str
    detail: Optional[str] = None


class TargetList(BaseModel):
    items: list[TargetOption]


class SentRecord(BaseModel):
    connector_id: str
    # The address it went to; sending again updates it only at the same one.
    address: str
    targets: dict[str, str]
    sent_at: Optional[str] = None
    # Sending again to the same targets updates this copy instead of making one.
    updates: bool


class SentList(BaseModel):
    sends: list[SentRecord]
