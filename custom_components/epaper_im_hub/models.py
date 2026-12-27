"""Runtime data model for the hub config entry."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .inbox import InboxStore


@dataclass(slots=True)
class HubRuntime:
    inbox: InboxStore
    clients: dict[str, Any] = field(default_factory=dict)
