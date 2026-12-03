"""Minimal asyncio implementation of the Xiaomi miIO UDP protocol (port 54321).

Packet layout (all big-endian):
  0  magic   uint16  0x2131
  2  length  uint16  total packet length
  4  unknown uint32  0 (0xFFFFFFFF in hello)
  8  did     uint32  device id
  12 stamp   uint32  device uptime counter
  16 md5     16 B    MD5(header[0:16] + token + payload)   (hello: 0xFF * 16)
  32 payload         AES-128-CBC(key=MD5(token), iv=MD5(key+token)), PKCS#7

The token never leaves this module and is never logged.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import struct
import time
from dataclasses import dataclass
from typing import Any

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

_LOGGER = logging.getLogger(__name__)

MAGIC = 0x2131
HEADER = struct.Struct(">HHIII16s")
HELLO = bytes.fromhex("21310020" + "ff" * 28)


class MiioError(Exception):
    """Generic protocol error."""


class MiioTimeout(MiioError):
    """Device did not answer."""


class MiioDeviceError(MiioError):
    """Device answered with an error object."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"device error {code}: {message}")
        self.code = code
        self.message = message


@dataclass
class HelloInfo:
    did: int
    stamp: int
    rtt_ms: float
    reply_ip: str | None = None


class _Endpoint(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.queue: asyncio.Queue[tuple[bytes, str]] = asyncio.Queue()

    def datagram_received(self, data: bytes, addr: Any) -> None:
        # The socket is ephemeral and used for one request, so anything arriving is a reply.
        # ijai.vacuum.v19 was seen answering from a different IP than the one addressed.
        self.queue.put_nowait((data, addr[0]))

    def error_received(self, exc: Exception) -> None:  # pragma: no cover - OS specific
        _LOGGER.debug("UDP error: %s", exc)


class _Collector(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.replies: list[tuple[bytes, str]] = []

    def datagram_received(self, data: bytes, addr: Any) -> None:
        self.replies.append((data, addr[0]))


async def discover(did: int | None = None, timeout: float = 3.0, port: int = 54321) -> dict[int, str]:
    """Broadcast a miIO hello; returns {did: ip} of devices that answered (optionally only `did`)."""
    loop = asyncio.get_running_loop()
    transport, proto = await loop.create_datagram_endpoint(
        _Collector, local_addr=("0.0.0.0", 0), allow_broadcast=True)
    try:
        for _ in range(2):
            transport.sendto(HELLO, ("255.255.255.255", port))
            await asyncio.sleep(timeout / 2)
    finally:
        transport.close()
    found: dict[int, str] = {}
    for data, ip in proto.replies:
        if len(data) >= HEADER.size:
            magic, _len, _unk, rdid, _stamp, _ = HEADER.unpack_from(data)
            if magic == MAGIC and (did is None or rdid == did):
                found[rdid] = ip
    return found


class MiioProtocol:
    def __init__(self, host: str, token_hex: str, port: int = 54321, timeout: float = 5.0, retries: int = 3,
                 did: int | None = None) -> None:
        """`did`: if given and `host` stops answering, the device is looked up by broadcast."""
        self.host = host
        self.did_hint = did
        self.port = port
        self.timeout = timeout
        self.retries = retries
        self._token = bytes.fromhex(token_hex)
        self._key = hashlib.md5(self._token).digest()
        self._iv = hashlib.md5(self._key + self._token).digest()
        self._did: int | None = None
        self._stamp: int = 0
        self._stamp_at: float = 0.0
        self._msg_id = int(time.time()) % 10000
        self._lock = asyncio.Lock()
        self.last_reply_ip: str | None = None

    # ---- crypto -------------------------------------------------------
    def _encrypt(self, plain: bytes) -> bytes:
        return AES.new(self._key, AES.MODE_CBC, self._iv).encrypt(pad(plain, 16))

    def _decrypt(self, data: bytes) -> bytes:
        return unpad(AES.new(self._key, AES.MODE_CBC, self._iv).decrypt(data), 16)

    def build_packet(self, payload: bytes, did: int, stamp: int) -> bytes:
        enc = self._encrypt(payload)
        length = HEADER.size + len(enc)
        head = struct.pack(">HHIII", MAGIC, length, 0, did, stamp)
        checksum = hashlib.md5(head + self._token + enc).digest()
        return head + checksum + enc

    def parse_packet(self, data: bytes) -> tuple[int, int, bytes]:
        if len(data) < HEADER.size:
            raise MiioError("short packet")
        magic, length, _unk, did, stamp, checksum = HEADER.unpack_from(data)
        if magic != MAGIC:
            raise MiioError("bad magic")
        enc = data[HEADER.size:length]
        if not enc:
            return did, stamp, b""
        expected = hashlib.md5(data[:16] + self._token + enc).digest()
        if checksum != expected:
            raise MiioError("checksum mismatch — wrong token?")
        try:
            plain = self._decrypt(enc)
        except ValueError as exc:
            raise MiioError("decryption failed — wrong token?") from exc
        return did, stamp, plain

    # ---- transport ----------------------------------------------------
    async def _exchange(self, packet: bytes, match: Any = None) -> bytes:
        loop = asyncio.get_running_loop()
        # Unconnected socket: a connected UDP socket drops replies coming from another source IP
        # (seen on ijai.vacuum.v19, which has two IPs with the same MAC).
        transport, proto = await loop.create_datagram_endpoint(_Endpoint, local_addr=("0.0.0.0", 0))
        try:
            transport.sendto(packet, (self.host, self.port))
            deadline = loop.time() + self.timeout
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise MiioTimeout(f"no answer from {self.host}:{self.port}")
                try:
                    data, src = await asyncio.wait_for(proto.queue.get(), remaining)
                except asyncio.TimeoutError as exc:
                    raise MiioTimeout(f"no answer from {self.host}:{self.port}") from exc
                if match is None or match(data):
                    self.last_reply_ip = src
                    return data
        finally:
            transport.close()

    async def hello(self) -> HelloInfo:
        t0 = time.monotonic()
        try:
            data = await self._exchange(HELLO)
        except MiioTimeout:
            # The cloud may report a stale IP, and ijai robots answer from a second address.
            if not self.did_hint:
                raise
            found = await discover(self.did_hint, timeout=2.0, port=self.port)
            ip = found.get(self.did_hint)
            if not ip or ip == self.host:
                raise
            _LOGGER.info("robot found at %s (was %s)", ip, self.host)
            self.host = ip
            t0 = time.monotonic()
            data = await self._exchange(HELLO)
        rtt = (time.monotonic() - t0) * 1000
        magic, _length, _unk, did, stamp, _ = HEADER.unpack_from(data)
        if magic != MAGIC:
            raise MiioError("bad hello answer")
        self._did, self._stamp, self._stamp_at = did, stamp, time.monotonic()
        return HelloInfo(did=did, stamp=stamp, rtt_ms=round(rtt, 1), reply_ip=self.last_reply_ip)

    def _current_stamp(self) -> int:
        return self._stamp + int(time.monotonic() - self._stamp_at) + 1

    async def send(self, method: str, params: Any = None) -> Any:
        async with self._lock:
            last_exc: Exception | None = None
            for attempt in range(self.retries):
                try:
                    if self._did is None or attempt > 0:
                        await self.hello()
                    self._msg_id = (self._msg_id + 1) % 100000 or 1
                    msg_id = self._msg_id
                    payload = json.dumps(
                        {"id": msg_id, "method": method, "params": params if params is not None else []},
                        separators=(",", ":"),
                    ).encode()
                    assert self._did is not None
                    packet = self.build_packet(payload, self._did, self._current_stamp())
                    holder: dict[str, Any] = {}

                    def _match(raw: bytes) -> bool:
                        try:
                            _did, stamp, plain = self.parse_packet(raw)
                            reply = json.loads(plain.rstrip(b"\x00").decode("utf-8", "replace"))
                        except (MiioError, json.JSONDecodeError) as exc:
                            holder["error"] = exc
                            return True
                        self._stamp, self._stamp_at = stamp, time.monotonic()
                        if reply.get("id") != msg_id:
                            _LOGGER.debug("skip stale reply id=%s", reply.get("id"))
                            return False
                        holder["reply"] = reply
                        return True

                    await self._exchange(packet, _match)
                    if "error" in holder:
                        raise holder["error"]
                    reply = holder["reply"]
                    if "error" in reply:
                        err = reply["error"]
                        raise MiioDeviceError(int(err.get("code", -1)), str(err.get("message", "")))
                    return reply.get("result")
                except MiioDeviceError:
                    raise
                except (MiioError, OSError, json.JSONDecodeError) as exc:
                    last_exc = exc
                    _LOGGER.debug("miio %s attempt %d failed: %s", method, attempt + 1, exc)
                    await asyncio.sleep(0.3 * (attempt + 1))
            raise last_exc if isinstance(last_exc, MiioError) else MiioError(str(last_exc))
