"""MIoT layer over miIO: get_properties / set_properties / action with batching."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterable

from .ijai_v19_spec import FORBIDDEN_ACTIONS, Action, Prop
from .miio_protocol import MiioProtocol

_LOGGER = logging.getLogger(__name__)


@dataclass
class PropResult:
    prop: Prop
    code: int
    value: Any = None

    @property
    def ok(self) -> bool:
        return self.code == 0


class ForbiddenCommand(Exception):
    pass


class MiotClient:
    def __init__(self, protocol: MiioProtocol, max_properties: int = 4) -> None:
        self.protocol = protocol
        self.max_properties = max_properties

    async def info(self) -> dict[str, Any]:
        return await self.protocol.send("miIO.info", [])

    async def get_properties(self, props: Iterable[Prop]) -> dict[str, PropResult]:
        props = list(props)
        out: dict[str, PropResult] = {}
        for i in range(0, len(props), self.max_properties):
            chunk = props[i:i + self.max_properties]
            params = [{"did": p.name, "siid": p.siid, "piid": p.piid} for p in chunk]
            result = await self.protocol.send("get_properties", params)
            by_key = {(r.get("siid"), r.get("piid")): r for r in (result or [])}
            for p in chunk:
                r = by_key.get((p.siid, p.piid))
                if r is None:
                    out[p.name] = PropResult(p, code=-9999)
                else:
                    out[p.name] = PropResult(p, code=int(r.get("code", -1)), value=r.get("value"))
        return out

    async def get_property(self, prop: Prop) -> Any:
        res = (await self.get_properties([prop]))[prop.name]
        if not res.ok:
            raise RuntimeError(f"get {prop.siid}/{prop.piid} failed with code {res.code}")
        return res.value

    async def set_property(self, prop: Prop, value: Any) -> int:
        result = await self.protocol.send(
            "set_properties", [{"did": prop.name, "siid": prop.siid, "piid": prop.piid, "value": value}]
        )
        return int(result[0].get("code", -1)) if result else -1

    async def action(self, action: Action, args: list[Any] | None = None) -> dict[str, Any]:
        if (action.siid, action.aiid) in FORBIDDEN_ACTIONS:
            raise ForbiddenCommand(f"action {action.siid}/{action.aiid} is blocked by policy")
        params = {"did": f"call-{action.siid}-{action.aiid}", "siid": action.siid, "aiid": action.aiid, "in": args or []}
        result = await self.protocol.send("action", params)
        return result if isinstance(result, dict) else {"raw": result}
