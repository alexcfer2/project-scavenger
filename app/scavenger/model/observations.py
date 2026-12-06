"""Observations: what a collector reported (docs/MODEL.md §1, schema/v1/observation.schema.json).

Everything here comes from the network or a plug-in and is untrusted (docs/THREAT-MODEL.md §4.1):
strings are length-limited and stripped of control characters on the way in.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_STR = 256
MAX_DATA_STR = 512
MAX_DATA_ITEMS = 64


class Kind(StrEnum):
    HOST_SEEN = "host_seen"
    ADDRESS = "address"
    INTERFACE = "interface"
    NAME = "name"
    PORT_OPEN = "port_open"
    SERVICE = "service"
    MDNS_SERVICE = "mdns_service"
    SSDP_DEVICE = "ssdp_device"
    DHCP_FINGERPRINT = "dhcp_fingerprint"
    HTTP_INFO = "http_info"
    GUEST = "guest"
    CONTAINER = "container"
    LINK = "link"
    VLAN_MEMBER = "vlan_member"
    ROUTE = "route"
    SCAN_COVERAGE = "scan_coverage"


class IdType(StrEnum):
    MAC = "mac"
    IPV4 = "ipv4"
    IPV6 = "ipv6"
    HOSTNAME = "hostname"
    DHCP_CLIENT_ID = "dhcp_client_id"
    MDNS_INSTANCE = "mdns_instance"
    SERIAL = "serial"
    PROXMOX_VMID = "proxmox_vmid"
    CONTAINER_ID = "container_id"
    INTEGRATION_ID = "integration_id"


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean_text(value: str, limit: int = MAX_STR) -> str:
    """Normalise untrusted text: NFC, no control characters, trimmed, length-limited."""
    value = unicodedata.normalize("NFC", value)
    value = _CONTROL.sub("", value).strip()
    return value[:limit]


def clean_data(value: Any, depth: int = 0) -> Any:
    """Bound untrusted payloads: depth, item counts and string sizes."""
    if depth > 4:
        return None
    if isinstance(value, str):
        return clean_text(value, MAX_DATA_STR)
    if isinstance(value, bool | int | float) or value is None:
        return value
    if isinstance(value, list | tuple):
        return [clean_data(v, depth + 1) for v in list(value)[:MAX_DATA_ITEMS]]
    if isinstance(value, dict):
        items = list(value.items())[:MAX_DATA_ITEMS]
        return {clean_text(str(k), 64): clean_data(v, depth + 1) for k, v in items}
    return clean_text(str(value), MAX_DATA_STR)


_MAC = re.compile(r"^[0-9A-F]{12}$")


def normalise_identifier(id_type: IdType, value: str) -> str:
    value = clean_text(value)
    if id_type is IdType.MAC:
        hexes = re.sub(r"[^0-9A-Fa-f]", "", value).upper()
        if not _MAC.match(hexes):
            raise ValueError("invalid MAC address")
        return ":".join(hexes[i : i + 2] for i in range(0, 12, 2))
    if id_type is IdType.IPV4:
        return str(ipaddress.IPv4Address(value))
    if id_type is IdType.IPV6:
        return str(ipaddress.IPv6Address(value))
    if id_type is IdType.HOSTNAME:
        return value.lower().rstrip(".")
    return value


class Identifier(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    type: IdType
    value: str = Field(max_length=MAX_STR)
    scope: str = Field(default="", max_length=128)

    @field_validator("value")
    @classmethod
    def _norm(cls, v: str, info) -> str:  # noqa: ANN001
        return normalise_identifier(info.data["type"], v) if "type" in info.data else clean_text(v)

    @field_validator("scope")
    @classmethod
    def _scope(cls, v: str) -> str:
        return clean_text(v, 128)


class Scope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: str = Field(pattern=r"^(segment|integration)$")
    id: str = Field(max_length=128)


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    collector: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,63}$")
    collector_version: str = Field(default="0", max_length=32)
    probe: str = Field(default="local", max_length=64)
    run: str = Field(max_length=64)
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    scope: Scope
    subject: list[Identifier] = Field(min_length=1, max_length=16)
    kind: Kind
    data: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(default=1.0, ge=0, le=1)

    @field_validator("data")
    @classmethod
    def _bound_data(cls, v: dict[str, Any]) -> dict[str, Any]:
        return clean_data(v) or {}

    @field_validator("observed_at")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        return v if v.tzinfo else v.replace(tzinfo=UTC)
