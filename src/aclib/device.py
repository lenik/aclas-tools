# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""USB usblp discovery and bidirectional raw I/O."""

from __future__ import annotations

import glob
import os
import select
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

DEVICE_LIST_FIELDS: tuple[str, ...] = (
    "lp_path",
    "vid_pid",
    "manufacturer",
    "product",
    "serial",
    "busnum",
    "devnum",
    "ieee1284_id",
    "cups_uri",
)


@dataclass(frozen=True)
class DeviceInfo:
    lp_path: str
    sysfs: str
    vid: int
    pid: int
    manufacturer: str
    product: str
    serial: str
    ieee1284_id: str
    busnum: int
    devnum: int

    @property
    def vid_pid(self) -> str:
        return f"{self.vid:04x}:{self.pid:04x}"

    @property
    def cups_uri(self) -> str:
        if self.serial:
            return f"usb://{self.manufacturer}/{self.product}?serial={self.serial}"
        return f"usb://{self.manufacturer}/{self.product}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "lp_path": self.lp_path,
            "sysfs": self.sysfs,
            "vid": self.vid,
            "pid": self.pid,
            "vid_pid": self.vid_pid,
            "manufacturer": self.manufacturer,
            "product": self.product,
            "serial": self.serial,
            "ieee1284_id": self.ieee1284_id,
            "busnum": self.busnum,
            "devnum": self.devnum,
            "cups_uri": self.cups_uri,
        }

    def list_props(self) -> dict[str, Any]:
        full = self.as_dict()
        return {k: full[k] for k in DEVICE_LIST_FIELDS}

    def tsv_line(self) -> str:
        def _cell(v: Any) -> str:
            s = str(v)
            return s.replace("\0", "").replace("\t", " ").replace("\r", " ").replace("\n", " ")

        return "\t".join(_cell(self.as_dict()[k]) for k in DEVICE_LIST_FIELDS)


def _read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def _parse_hex(text: str, default: int = 0) -> int:
    try:
        return int(text, 16)
    except ValueError:
        return default


def discover_devices(
    *,
    vid: Optional[int] = None,
    pid: Optional[int] = None,
    product_substr: Optional[str] = None,
) -> list[DeviceInfo]:
    """List /dev/usb/lp* printers, optionally filtered."""
    found: list[DeviceInfo] = []
    for lp in sorted(glob.glob("/dev/usb/lp*")):
        sys_dev = Path(f"/sys/class/usbmisc/{Path(lp).name}/device")
        if not sys_dev.exists():
            continue
        usb_dev = sys_dev.resolve().parent
        id_vendor = _parse_hex(_read_text(usb_dev / "idVendor"))
        id_product = _parse_hex(_read_text(usb_dev / "idProduct"))
        product = _read_text(usb_dev / "product")
        if vid is not None and id_vendor != vid:
            continue
        if pid is not None and id_product != pid:
            continue
        if product_substr and product_substr.lower() not in product.lower():
            continue
        found.append(
            DeviceInfo(
                lp_path=lp,
                sysfs=str(usb_dev),
                vid=id_vendor,
                pid=id_product,
                manufacturer=_read_text(usb_dev / "manufacturer"),
                product=product,
                serial=_read_text(usb_dev / "serial"),
                ieee1284_id=_read_text(sys_dev / "ieee1284_id"),
                busnum=int(_read_text(usb_dev / "busnum") or "0"),
                devnum=int(_read_text(usb_dev / "devnum") or "0"),
            )
        )
    return found


class PrinterDevice:
    """Bidirectional channel to a printer via /dev/usb/lpN."""

    def __init__(self, path: str):
        self.path = path
        self._fd: Optional[int] = None

    def __enter__(self) -> "PrinterDevice":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def open(self) -> None:
        if self._fd is not None:
            return
        try:
            self._fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError as e:
            raise PermissionError(
                f"Cannot open {self.path} (need group 'lp' or root). "
                f"Retry with global --docker, or: sudo usermod -aG lp $USER"
            ) from e
        except FileNotFoundError as e:
            raise FileNotFoundError(
                f"{self.path} missing — is the printer plugged in / powered on?"
            ) from e

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None

    def _fd_req(self) -> int:
        if self._fd is None:
            raise RuntimeError("device not open")
        return self._fd

    def drain(self, timeout: float = 0.2) -> bytes:
        fd = self._fd_req()
        end = time.time() + timeout
        chunks: list[bytes] = []
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], max(0.0, end - time.time()))
            if not r:
                break
            try:
                data = os.read(fd, 4096)
            except BlockingIOError:
                break
            if not data:
                break
            chunks.append(data)
            end = time.time() + 0.15
        return b"".join(chunks)

    def write(self, data: bytes | str) -> int:
        if isinstance(data, str):
            data = data.encode("ascii", errors="replace")
        if not data:
            return 0
        fd = self._fd_req()
        view = memoryview(data)
        total = 0
        deadline = time.time() + max(5.0, 0.002 * len(data) + 2.0)
        while total < len(data):
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError(
                    f"write to {self.path} timed out after {total}/{len(data)} bytes "
                    "(printer busy or stuck — power-cycle if it stays silent)"
                )
            _, w, _ = select.select([], [fd], [], min(2.0, remaining))
            if not w:
                continue
            try:
                n = os.write(fd, view[total:])
            except BlockingIOError:
                continue
            if n <= 0:
                raise OSError(f"write to {self.path} returned {n}")
            total += n
        return total

    def read(self, timeout: float = 1.0) -> bytes:
        fd = self._fd_req()
        end = time.time() + timeout
        chunks: list[bytes] = []
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], max(0.0, end - time.time()))
            if not r:
                if chunks:
                    end = min(end, time.time() + 0.35)
                    continue
                break
            try:
                data = os.read(fd, 4096)
            except BlockingIOError:
                continue
            if not data:
                break
            chunks.append(data)
            end = time.time() + 0.45
        return b"".join(chunks)

    def transact(
        self,
        payload: bytes | str,
        *,
        wait: float = 1.2,
        drain_first: bool = True,
    ) -> bytes:
        if drain_first:
            self.drain(0.15)
        self.write(payload)
        return self.read(timeout=wait)
