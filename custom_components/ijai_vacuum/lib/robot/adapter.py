"""Protocol-independent robot interface used by the API and services.

The UI talks only to this interface. A different robot/library = a new adapter.
"""

from __future__ import annotations

import abc
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from ..map.ijai_map import MapModel


class Support(str, Enum):
    VERIFIED = "verified"          # checked on the real device
    EXPERIMENTAL = "experimental"  # in the device spec, not yet checked: UI shows it with a warning
    UNSUPPORTED = "unsupported"    # not available: UI hides/disables it


@dataclass
class Capability:
    key: str
    support: Support
    note: str = ""
    options: list[str] | None = None


@dataclass
class Consumable:
    key: str
    life_percent: int | None
    hours_left: int | None


@dataclass
class RobotState:
    local_ok: bool = False
    cloud_ok: bool = False
    cloud_auth_required: bool = False
    updated_at: float | None = None
    status: str = "unknown"       # sleep idle paused returning charging sweeping sweeping_mopping mopping upgrading
    status_code: int | None = None
    is_cleaning: bool = False
    fault: int | None = None
    battery: int | None = None
    mode: str | None = None       # sweep | sweep_mop | mop
    suction: str | None = None    # silent | standard | medium | turbo
    water: str | None = None      # low | mid | high
    repeat: bool | None = None
    sweep_type: str | None = None
    water_tank: str | None = None  # none | dust_box | water_tank | two_in_one
    mop_attached: bool | None = None
    cleaning_time_min: int | None = None
    cleaning_area_m2: int | None = None
    current_map_id: int | None = None
    map_count: int | None = None
    volume: int | None = None
    carpet_booster: bool | None = None
    dnd_enabled: bool | None = None
    dnd_start: str | None = None  # "HH:MM"
    dnd_end: str | None = None
    room_settings: dict[int, dict[str, Any]] = field(default_factory=dict)  # per-room preferences
    room_settings_on: bool | None = None
    consumables: list[Consumable] = field(default_factory=list)
    model: str | None = None
    firmware: str | None = None
    name: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CommandError(Exception):
    """A command could not be executed. Message is safe to show to the user."""


class RobotAdapter(abc.ABC):
    @abc.abstractmethod
    async def start(self) -> None: ...

    @abc.abstractmethod
    async def close(self) -> None: ...

    @abc.abstractmethod
    def capabilities(self) -> list[Capability]: ...

    @abc.abstractmethod
    async def read_state(self) -> RobotState: ...

    @abc.abstractmethod
    async def fetch_map(self) -> tuple[MapModel | None, str | None]:
        """Return (map, version). version changes when the map file changes."""

    # commands
    @abc.abstractmethod
    async def clean_all(self) -> None: ...

    @abc.abstractmethod
    async def clean_rooms(self, room_ids: list[int]) -> None: ...

    @abc.abstractmethod
    async def pause(self) -> None: ...

    @abc.abstractmethod
    async def resume(self) -> None: ...

    @abc.abstractmethod
    async def stop(self) -> None: ...

    @abc.abstractmethod
    async def dock(self) -> None: ...

    @abc.abstractmethod
    async def locate(self) -> None: ...

    @abc.abstractmethod
    async def set_cleaning_settings(self, mode: str | None = None, suction: str | None = None,
                                    water: str | None = None, repeat: bool | None = None) -> None: ...
