"""Base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_DID, CONF_MAC, CONF_MODEL, DOMAIN, SUPPORTED_MODELS
from .coordinator import IjaiConfigEntry, IjaiData, StateCoordinator
from .lib.robot.adapter import RobotState


def device_info(entry: IjaiConfigEntry) -> DeviceInfo:
    d = entry.data
    info = DeviceInfo(
        identifiers={(DOMAIN, d[CONF_DID])},
        name=entry.title,
        manufacturer="Xiaomi",
        model=SUPPORTED_MODELS.get(d[CONF_MODEL], d[CONF_MODEL]),
        model_id=d[CONF_MODEL],
    )
    fw = entry.runtime_data.adapter._info.get("fw_ver") if hasattr(entry, "runtime_data") else None  # noqa: SLF001
    if fw:
        info["sw_version"] = fw
    if d.get(CONF_MAC):
        info["connections"] = {(CONNECTION_NETWORK_MAC, d[CONF_MAC].lower())}
    return info


class IjaiEntity(CoordinatorEntity[StateCoordinator]):
    """Entity backed by the state coordinator."""

    _attr_has_entity_name = True

    def __init__(self, entry: IjaiConfigEntry, key: str) -> None:
        super().__init__(entry.runtime_data.state)
        self.entry = entry
        self._attr_unique_id = f"{entry.data[CONF_DID]}_{key}"
        self._attr_device_info = device_info(entry)

    @property
    def data(self) -> IjaiData:
        return self.entry.runtime_data

    @property
    def st(self) -> RobotState:
        return self.coordinator.data

    async def run(self, fn) -> None:  # noqa: ANN001
        await self.coordinator.run_command(fn, self.data.map)
