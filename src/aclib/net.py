# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""TCP raw (JetDirect :9100) transport and LAN discovery for ESC/POS printers.

Aclas Ethernet/Wi-Fi drivers use TCP port **9100** by default (raw ESC/POS).
LAN probes send only ``ESC @`` — never Epson ``GS ( E`` paper-width.
"""

from __future__ import annotations

import ipaddress
import os
import select
import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Iterable, Optional
from urllib.parse import urlparse

DEFAULT_PORT = 9100
CONNECT_TIMEOUT = 1.5
IO_TIMEOUT = 5.0


@dataclass(frozen=True)
class NetEndpoint:
    host: str
    port: int = DEFAULT_PORT
    source: str = ""  # scan / cli / env / cups / cache

    @property
    def uri(self) -> str:
        return f"socket://{self.host}:{self.port}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "uri": self.uri,
            "source": self.source,
        }

    def tsv_line(self) -> str:
        return f"{self.uri}\t{self.host}\t{self.port}\t{self.source}"


def parse_uri(uri: str) -> NetEndpoint:
    """Parse ``socket://host:port``, ``tcp://host:port``, or bare ``host[:port]``."""
    text = (uri or "").strip()
    if not text:
        raise ValueError("empty network URI")
    if "://" not in text:
        text = f"socket://{text}"
    u = urlparse(text)
    scheme = (u.scheme or "socket").lower()
    if scheme not in ("socket", "tcp", "raw", "jetdirect"):
        raise ValueError(f"unsupported URI scheme {u.scheme!r} (want socket://)")
    host = u.hostname or ""
    if not host:
        raise ValueError(f"missing host in URI {uri!r}")
    port = u.port or DEFAULT_PORT
    return NetEndpoint(host=host, port=int(port), source="uri")


def endpoint_from_env() -> Optional[NetEndpoint]:
    """``ACLAS_URI`` or ``ACLAS_HOST`` [+ ``ACLAS_PORT``]."""
    uri = os.environ.get("ACLAS_URI") or os.environ.get("ACLAS_SOCKET")
    if uri:
        ep = parse_uri(uri)
        return NetEndpoint(host=ep.host, port=ep.port, source="env")
    host = os.environ.get("ACLAS_HOST")
    if not host:
        return None
    port = int(os.environ.get("ACLAS_PORT") or DEFAULT_PORT)
    return NetEndpoint(host=host, port=port, source="env")


class NetworkDevice:
    """Bidirectional raw ESC/POS over TCP (port 9100)."""

    def __init__(self, host: str, port: int = DEFAULT_PORT, *, timeout: float = IO_TIMEOUT):
        self.host = host
        self.port = int(port)
        self.timeout = timeout
        self._sock: Optional[socket.socket] = None

    @property
    def path(self) -> str:
        return f"socket://{self.host}:{self.port}"

    def __enter__(self) -> "NetworkDevice":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def open(self) -> None:
        if self._sock is not None:
            return
        sock = socket.create_connection((self.host, self.port), timeout=CONNECT_TIMEOUT)
        sock.settimeout(self.timeout)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self._sock = sock

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            finally:
                self._sock = None

    def _req(self) -> socket.socket:
        if self._sock is None:
            raise RuntimeError("network device not open")
        return self._sock

    def drain(self, timeout: float = 0.2) -> bytes:
        sock = self._req()
        end = time.time() + timeout
        chunks: list[bytes] = []
        sock.setblocking(False)
        try:
            while time.time() < end:
                r, _, _ = select.select([sock], [], [], max(0.0, end - time.time()))
                if not r:
                    break
                try:
                    data = sock.recv(4096)
                except BlockingIOError:
                    break
                if not data:
                    break
                chunks.append(data)
                end = time.time() + 0.1
        finally:
            sock.settimeout(self.timeout)
        return b"".join(chunks)

    def write(self, data: bytes | str) -> int:
        if isinstance(data, str):
            data = data.encode("ascii", errors="replace")
        if not data:
            return 0
        sock = self._req()
        view = memoryview(data)
        total = 0
        while total < len(data):
            n = sock.send(view[total:])
            if n <= 0:
                raise OSError(f"send to {self.path} returned {n}")
            total += n
        return total

    def read(self, timeout: float = 1.0) -> bytes:
        sock = self._req()
        end = time.time() + timeout
        chunks: list[bytes] = []
        sock.settimeout(max(0.05, min(self.timeout, timeout)))
        while time.time() < end:
            remaining = end - time.time()
            if remaining <= 0:
                break
            try:
                sock.settimeout(remaining)
                data = sock.recv(4096)
            except socket.timeout:
                if chunks:
                    break
                continue
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
            end = time.time() + 0.35
        sock.settimeout(self.timeout)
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


def _local_ipv4_subnets() -> list[ipaddress.IPv4Network]:
    """IPv4 networks for interfaces that look like LAN (skip docker/wg/lo)."""
    nets: list[ipaddress.IPv4Network] = []
    try:
        import psutil  # type: ignore

        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        for name, alist in addrs.items():
            st = stats.get(name)
            if st is not None and not st.isup:
                continue
            low = name.lower()
            if low.startswith(
                ("lo", "docker", "br-", "veth", "wg", "awg", "tun", "tap", "virbr")
            ):
                continue
            for a in alist:
                if getattr(a, "family", None) != socket.AF_INET:
                    continue
                ip = a.address
                if not ip or ip.startswith("127."):
                    continue
                mask = a.netmask or "255.255.255.0"
                try:
                    net = ipaddress.IPv4Network(f"{ip}/{mask}", strict=False)
                except ValueError:
                    continue
                if net.prefixlen < 16 or net.prefixlen > 30:
                    continue
                if net not in nets:
                    nets.append(net)
        if nets:
            return nets
    except Exception:
        pass

    # Fallback: parse `ip -4 -o addr`
    import subprocess

    try:
        out = subprocess.check_output(
            ["ip", "-4", "-o", "addr", "show", "scope", "global"],
            text=True,
            errors="replace",
        )
    except (OSError, subprocess.CalledProcessError):
        return nets
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        iface = parts[1]
        low = iface.lower()
        if low.startswith(
            ("lo", "docker", "br-", "veth", "wg", "awg", "tun", "tap", "virbr")
        ):
            continue
        cidr = parts[3]
        try:
            net = ipaddress.IPv4Network(cidr, strict=False)
        except ValueError:
            continue
        if net.prefixlen < 16 or net.prefixlen > 30:
            continue
        if net not in nets:
            nets.append(net)
    return nets


def _port_open(host: str, port: int, *, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe_escpos(host: str, port: int = DEFAULT_PORT) -> Optional[dict[str, Any]]:
    """Open TCP and send ESC @ only — confirm a raw ESC/POS listener.

    Do **not** send Epson ``GS ( E`` fn6 paper-width here: LPBCCFN prints
    ``This command is not supported`` on the label. Width comes from cache /
    ``--width``.
    """
    from . import escpos

    try:
        with NetworkDevice(host, port, timeout=2.0) as dev:
            # Drain any greeting; init is in the Aclas PP7 allowlist.
            raw = dev.transact(escpos.init(), wait=0.35)
    except OSError:
        return None
    return {
        "host": host,
        "port": port,
        "uri": f"socket://{host}:{port}",
        "responded": True,
        "paper_width_mm": None,
        "raw_hex": raw.hex() if raw else "",
    }


def discover_network(
    *,
    port: int = DEFAULT_PORT,
    subnets: Optional[Iterable[str]] = None,
    probe: bool = False,
    workers: int = 64,
) -> list[NetEndpoint]:
    """Scan LAN subnet(s) for open TCP *port* (default 9100).

    When *probe* is true, keep only hosts that answer an ESC/POS paper-width
    query (filters out unrelated JetDirect devices such as Epson inkjets).
    """
    nets: list[ipaddress.IPv4Network] = []
    if subnets:
        for s in subnets:
            nets.append(ipaddress.IPv4Network(s, strict=False))
    else:
        nets = _local_ipv4_subnets()

    hosts: list[str] = []
    for net in nets:
        # Cap huge scans
        if net.num_addresses > 1024:
            continue
        for ip in net.hosts():
            hosts.append(str(ip))

    found: list[NetEndpoint] = []
    if not hosts:
        return found

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_port_open, h, port): h for h in hosts}
        open_hosts = []
        for fut in as_completed(futs):
            h = futs[fut]
            try:
                if fut.result():
                    open_hosts.append(h)
            except Exception:
                continue

    open_hosts.sort(key=lambda h: tuple(int(x) for x in h.split(".")))
    for h in open_hosts:
        if probe:
            info = probe_escpos(h, port)
            if not info:
                continue
            # Prefer hosts that return a plausible label width (40–90 mm)
            mm = info.get("paper_width_mm")
            source = "scan+escpos" if mm else "scan+open"
            if mm is None and not info.get("raw_hex"):
                # Open port but silent — still list when not strictly filtering
                source = "scan"
            found.append(NetEndpoint(host=h, port=port, source=source))
        else:
            found.append(NetEndpoint(host=h, port=port, source="scan"))
    return found


def discover_network_escpos(
    *,
    port: int = DEFAULT_PORT,
    subnets: Optional[Iterable[str]] = None,
) -> list[tuple[NetEndpoint, dict[str, Any]]]:
    """Scan :9100 then ESC/POS-probe; return endpoints that answered."""
    open_eps = discover_network(port=port, subnets=subnets, probe=False)
    out: list[tuple[NetEndpoint, dict[str, Any]]] = []
    for ep in open_eps:
        info = probe_escpos(ep.host, ep.port)
        if not info:
            continue
        out.append(
            (
                NetEndpoint(host=ep.host, port=ep.port, source="scan+escpos"),
                info,
            )
        )
    return out
