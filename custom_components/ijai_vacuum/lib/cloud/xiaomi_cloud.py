"""Async Xiaomi Cloud client (Mi Home account).

Used for: QR-code login (no password is ever handled), device lookup (did, mac, model,
local IP, token), map file download and optional MIoT calls through the cloud.

The request signing / RC4 scheme follows PiotrMachowski's Xiaomi-cloud-tokens-extractor
and Xiaomi Cloud Map Extractor.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import random
import time
from dataclasses import asdict, dataclass
from typing import Any, AsyncIterator

import httpx
from Crypto.Cipher import ARC4

_LOGGER = logging.getLogger(__name__)

REGIONS = ["cn", "de", "us", "ru", "tw", "sg", "in", "i2"]


class CloudError(Exception):
    pass


class CloudAuthError(CloudError):
    """Session missing or expired: user must log in again."""


@dataclass
class CloudSession:
    user_id: str
    ssecurity: str
    service_token: str
    region: str
    created_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CloudSession":
        return cls(**d)


@dataclass
class QrLogin:
    qr_image_url: str
    login_url: str
    long_polling_url: str
    timeout: int


@dataclass
class CloudDevice:
    did: str
    name: str
    model: str
    mac: str | None
    local_ip: str | None
    token: str | None  # secret: never send to frontend
    owner_uid: str
    region: str
    is_online: bool | None

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("token")
        return d


def _agent() -> str:
    agent_id = "".join(chr(random.randint(65, 69)) for _ in range(13))
    random_text = "".join(chr(random.randint(97, 122)) for _ in range(18))
    return f"{random_text}-{agent_id} APP/com.xiaomi.mihome APPV/10.5.201"


def _to_json(text: str) -> Any:
    return json.loads(text.replace("&&&START&&&", ""))


def api_url(region: str) -> str:
    return "https://" + ("" if region == "cn" else region + ".") + "api.io.mi.com/app"


# ---- signing helpers (pure functions, unit-tested) -------------------------
def generate_nonce(millis: int | None = None) -> str:
    millis = int(time.time() * 1000) if millis is None else millis
    return base64.b64encode(os.urandom(8) + (millis // 60000).to_bytes(4, "big")).decode()


def signed_nonce(ssecurity: str, nonce: str) -> str:
    return base64.b64encode(hashlib.sha256(base64.b64decode(ssecurity) + base64.b64decode(nonce)).digest()).decode()


def enc_signature(url: str, method: str, snonce: str, params: dict[str, str]) -> str:
    parts = [method.upper(), url.split("com")[1].replace("/app/", "/")]
    parts += [f"{k}={v}" for k, v in params.items()]
    parts.append(snonce)
    return base64.b64encode(hashlib.sha1("&".join(parts).encode()).digest()).decode()


def rc4(password_b64: str, payload: bytes) -> bytes:
    cipher = ARC4.new(base64.b64decode(password_b64))
    cipher.encrypt(bytes(1024))
    return cipher.encrypt(payload)


def build_enc_params(url: str, method: str, snonce: str, nonce: str, params: dict[str, str], ssecurity: str) -> dict[str, str]:
    p = dict(params)
    p["rc4_hash__"] = enc_signature(url, method, snonce, p)
    p = {k: base64.b64encode(rc4(snonce, v.encode())).decode() for k, v in p.items()}
    p["signature"] = enc_signature(url, method, snonce, p)
    p["ssecurity"] = ssecurity
    p["_nonce"] = nonce
    return p


class XiaomiCloud:
    def __init__(self, session: CloudSession | None = None, region: str = "de",
                 client: httpx.AsyncClient | None = None, api_client: httpx.AsyncClient | None = None) -> None:
        """`client` needs its own cookie jar (QR login) and follow_redirects=True.

        Inside Home Assistant pass clients made with create_async_httpx_client(); creating
        httpx clients directly in the event loop loads SSL certificates synchronously.
        """
        self.session = session
        self.region = session.region if session else region
        self._agent = _agent()
        self._client = client or httpx.AsyncClient(timeout=15, follow_redirects=True)  # login + downloads
        self._api = api_client or httpx.AsyncClient(timeout=15)  # signed API calls, no cookie jar

    async def close(self) -> None:
        await self._client.aclose()
        await self._api.aclose()

    # ---- QR login --------------------------------------------------------
    async def start_qr_login(self) -> QrLogin:
        params = {
            "_qrsize": "480",
            "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
            "callback": "https://sts.api.io.mi.com/sts",
            "_hasLogo": "false",
            "sid": "xiaomiio",
            "serviceParam": "",
            "_locale": "en_GB",
            "_dc": str(int(time.time() * 1000)),
        }
        r = await self._client.get("https://account.xiaomi.com/longPolling/loginUrl", params=params,
                                   headers={"User-Agent": self._agent})
        if r.status_code != 200:
            raise CloudError(f"loginUrl HTTP {r.status_code}")
        d = _to_json(r.text)
        if "qr" not in d:
            raise CloudError(f"loginUrl unexpected answer: code={d.get('code')} desc={d.get('desc')}")
        return QrLogin(d["qr"], d["loginUrl"], d["lp"], int(d.get("timeout", 300)))

    async def qr_image(self, qr: QrLogin) -> bytes:
        r = await self._client.get(qr.qr_image_url)
        r.raise_for_status()
        return r.content

    async def wait_qr_login(self, qr: QrLogin) -> CloudSession:
        start = time.monotonic()
        data: dict[str, Any] | None = None
        while time.monotonic() - start < qr.timeout:
            try:
                r = await self._client.get(qr.long_polling_url, timeout=30)
            except httpx.TimeoutException:
                continue
            if r.status_code == 200:
                data = _to_json(r.text)
                break
            _LOGGER.debug("long polling HTTP %s", r.status_code)
        if data is None:
            raise CloudAuthError("QR code was not scanned in time")
        if "ssecurity" not in data or "location" not in data:
            raise CloudAuthError(f"login rejected: code={data.get('code')} desc={data.get('desc')}")

        await self._client.get(data["location"], headers={"content-type": "application/x-www-form-urlencoded"})
        service_token = None
        for cookie in self._client.cookies.jar:
            if cookie.name == "serviceToken":
                service_token = cookie.value
        if not service_token:
            raise CloudAuthError("serviceToken was not issued")
        self.session = CloudSession(
            user_id=str(data["userId"]), ssecurity=data["ssecurity"], service_token=service_token,
            region=self.region, created_at=time.time(),
        )
        return self.session

    # ---- signed API ------------------------------------------------------
    async def call(self, path: str, data: dict[str, Any] | str, region: str | None = None) -> dict[str, Any]:
        if self.session is None:
            raise CloudAuthError("no cloud session: log in first")
        region = region or self.region
        url = api_url(region) + path
        payload = data if isinstance(data, str) else json.dumps(data, separators=(",", ":"))
        nonce = generate_nonce()
        snonce = signed_nonce(self.session.ssecurity, nonce)
        fields = build_enc_params(url, "POST", snonce, nonce, {"data": payload}, self.session.ssecurity)
        headers = {
            "Accept-Encoding": "identity",
            "User-Agent": self._agent,
            "Content-Type": "application/x-www-form-urlencoded",
            "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
            "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4",
        }
        cookies = {
            "userId": self.session.user_id,
            "yetAnotherServiceToken": self.session.service_token,
            "serviceToken": self.session.service_token,
            "locale": "en_GB",
            "timezone": "GMT+03:00",
            "is_daylight": "0",
            "dst_offset": "0",
            "channel": "MI_APP_STORE",
        }
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        try:
            r = await self._api.post(url, headers=headers, params=fields)
        except httpx.HTTPError as exc:
            raise CloudError(f"{path}: {exc.__class__.__name__}: {exc}") from exc
        if r.status_code in (401, 403):
            raise CloudAuthError(f"HTTP {r.status_code}: session expired")
        if r.status_code != 200:
            raise CloudError(f"{path}: HTTP {r.status_code}")
        try:
            decoded = json.loads(rc4(snonce, base64.b64decode(r.text)))
        except Exception as exc:  # noqa: BLE001
            raise CloudError(f"{path}: cannot decode answer") from exc
        code = decoded.get("code")
        if code not in (0, None):
            if code in (2, 3) or "auth" in str(decoded.get("message", "")).lower():
                raise CloudAuthError(f"{path}: {decoded.get('message')}")
            raise CloudError(f"{path}: code={code} message={decoded.get('message')}")
        return decoded

    # ---- devices ---------------------------------------------------------
    async def iter_devices(self, region: str | None = None) -> AsyncIterator[CloudDevice]:
        region = region or self.region
        seen: set[str] = set()
        try:
            res = await self.call("/home/device_list", {"getVirtualModel": False, "getHuamiDevices": 0}, region)
            for d in (res.get("result") or {}).get("list") or []:
                seen.add(str(d["did"]))
                yield self._device(d, region, str(d.get("uid", "")))
        except CloudAuthError:
            raise
        except CloudError as exc:
            _LOGGER.debug("device_list failed: %s", exc)

        homes = await self.call(
            "/v2/homeroom/gethome",
            {"fg": True, "fetch_share": True, "fetch_share_dev": True, "limit": 300, "app_ver": 7},
            region,
        )
        result = homes.get("result") or {}
        for home in (result.get("homelist") or []) + (result.get("share_home_list") or []):
            res = await self.call(
                "/v2/home/home_device_list",
                {"home_id": int(home["id"]), "home_owner": home["uid"], "limit": 200,
                 "get_split_device": True, "support_smart_home": True},
                region,
            )
            for d in (res.get("result") or {}).get("device_info") or []:
                if str(d["did"]) in seen:
                    continue
                seen.add(str(d["did"]))
                yield self._device(d, region, str(home["uid"]))

    @staticmethod
    def _device(d: dict[str, Any], region: str, owner: str) -> CloudDevice:
        return CloudDevice(
            did=str(d["did"]), name=str(d.get("name", "")), model=str(d.get("model", "")),
            mac=d.get("mac"), local_ip=d.get("localip"), token=d.get("token"),
            owner_uid=owner or str(d.get("uid", "")), region=region, is_online=d.get("isOnline"),
        )

    async def list_devices_all_regions(self) -> list[CloudDevice]:
        """Devices of the account in every Xiaomi region (a device lives in exactly one)."""
        out: list[CloudDevice] = []
        seen: set[str] = set()
        for region in REGIONS:
            try:
                async for dev in self.iter_devices(region):
                    if dev.did not in seen:
                        seen.add(dev.did)
                        out.append(dev)
            except CloudAuthError:
                raise
            except (CloudError, httpx.HTTPError) as exc:
                _LOGGER.debug("region %s: %s", region, exc)
        return out

    async def find_vacuum(self, model: str, did: str | None = None) -> CloudDevice | None:
        async for dev in self.iter_devices():
            if (did and dev.did == did) or (not did and dev.model == model):
                return dev
        return None

    # ---- map file --------------------------------------------------------
    async def get_map_url(self, owner_uid: str, did: str, map_name: str = "0") -> str:
        res = await self.call("/v2/home/get_interim_file_url_pro", {"obj_name": f"{owner_uid}/{did}/{map_name}"})
        url = (res.get("result") or {}).get("url")
        if not url:
            raise CloudError(f"map url not returned: {res.get('message')}")
        return url

    async def download(self, url: str) -> bytes:
        try:
            r = await self._client.get(url)
        except httpx.HTTPError as exc:
            raise CloudError(f"map download: {exc.__class__.__name__}: {exc}") from exc
        if r.status_code != 200:
            raise CloudError(f"map download HTTP {r.status_code}")
        return r.content

    # ---- MIoT through cloud (fallback) -----------------------------------
    async def miot_get_properties(self, did: str, props: list[tuple[int, int]]) -> list[dict[str, Any]]:
        res = await self.call("/miotspec/prop/get",
                              {"params": [{"did": did, "siid": s, "piid": p} for s, p in props]})
        return res.get("result") or []

    async def miot_set_properties(self, did: str, props: list[tuple[int, int, Any]]) -> list[dict[str, Any]]:
        res = await self.call("/miotspec/prop/set",
                              {"params": [{"did": did, "siid": s, "piid": p, "value": v} for s, p, v in props]})
        return res.get("result") or []

    async def miot_action(self, did: str, siid: int, aiid: int, args: list[Any]) -> dict[str, Any]:
        res = await self.call("/miotspec/action",
                              {"params": {"did": did, "siid": siid, "aiid": aiid, "in": args}})
        return res.get("result") or {}
