# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Model plugin SPI — models contribute status/media/cutter/print."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .device import DeviceInfo, PrinterDevice, discover_devices
from .models.base import GlobalOptions, UnsupportedCommand
from .net import NetworkDevice, endpoint_from_env, parse_uri

# USB usblp or TCP :9100 — both expose open/write/read/transact/path.
Transport = PrinterDevice | NetworkDevice


@dataclass
class StatusItem:
    key: str
    value: Any = None
    source: str = ""
    note: str = ""


@dataclass
class StatusReport:
    device: Optional[DeviceInfo]
    model: str
    items: list[StatusItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        usb: dict[str, Any] = {}
        escpos: dict[str, Any] = {}
        cups: dict[str, Any] = {}
        net: dict[str, Any] = {}
        sources: dict[str, str] = {}
        notes: dict[str, str] = {}
        for it in self.items:
            if it.source:
                sources[it.key] = it.source
            if it.note:
                notes[it.key] = it.note
            if it.source.startswith("usb"):
                usb[it.key] = it.value
            elif it.source.startswith("cups"):
                cups[it.key] = it.value
            elif it.source.startswith("net"):
                net[it.key] = it.value
            else:
                escpos[it.key] = it.value

        if self.device and not usb:
            usb = {
                "lp_path": self.device.lp_path,
                "vid_pid": self.device.vid_pid,
                "manufacturer": self.device.manufacturer,
                "product": self.device.product,
                "serial": self.device.serial,
                "ieee1284_id": self.device.ieee1284_id,
            }

        d: dict[str, Any] = {"model": self.model}
        if usb:
            d["usb"] = usb
            d["device"] = usb
        if net:
            d["net"] = net
        if escpos:
            d["escpos"] = escpos
        status: dict[str, Any] = {}
        if usb:
            status.update(usb)
        if net:
            status.update(net)
        if escpos:
            status.update(escpos)
        if status:
            d["status"] = status
        if cups:
            d["cups"] = cups
        if sources:
            d["sources"] = sources
        if notes:
            d["notes"] = notes
        if self.warnings:
            d["warnings"] = self.warnings
        return d


class ModelPlugin:
    name: str = "plugin"
    description: str = ""
    supported_commands: frozenset[str] = frozenset()

    def match_score(self, info: DeviceInfo) -> float:
        return 0.0

    def open_device(
        self, g: GlobalOptions, info: Optional[DeviceInfo]
    ) -> Transport:
        """Open usblp or TCP raw transport (LAN / Wi-Fi JetDirect :9100)."""
        if g.uri:
            ep = parse_uri(g.uri)
            return NetworkDevice(ep.host, ep.port)
        if g.host:
            return NetworkDevice(g.host, g.port or 9100)
        # Env forces LAN even if a USB sibling is also present.
        env = endpoint_from_env()
        if env and not g.device:
            return NetworkDevice(env.host, env.port)
        if g.device:
            return PrinterDevice(g.device)
        if info:
            return PrinterDevice(info.lp_path)
        return PrinterDevice("/dev/usb/lp0")

    def contribute_status(
        self,
        g: GlobalOptions,
        info: Optional[DeviceInfo],
        device: Transport,
    ) -> list[StatusItem]:
        return []

    def media(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> dict[str, Any]:
        raise UnsupportedCommand(self.name, "media")

    def cutter(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> int:
        raise UnsupportedCommand(self.name, "cutter")

    def print_job(
        self,
        g: GlobalOptions,
        args: argparse.Namespace,
        info: Optional[DeviceInfo],
    ) -> int:
        raise UnsupportedCommand(self.name, "print")

    def feed_cmd(self, g, args, info) -> int:
        raise UnsupportedCommand(self.name, "feed")

    def raw_cmd(self, g, args, info) -> int:
        raise UnsupportedCommand(self.name, "raw")


_REGISTRY: dict[str, Callable[[], ModelPlugin]] = {}


def register(cls: type[ModelPlugin]) -> type[ModelPlugin]:
    inst_name = getattr(cls, "name", None)
    if not inst_name:
        raise TypeError(f"{cls!r} missing name")
    _REGISTRY[inst_name] = cls
    return cls


def list_models() -> list[str]:
    return sorted(_REGISTRY)


def get_plugin(name: str) -> ModelPlugin:
    key = name.lower()
    if key not in _REGISTRY:
        known = ", ".join(list_models()) or "(none)"
        raise KeyError(f"unknown printer model {name!r}; known: {known}")
    return _REGISTRY[key]()


def iter_plugins() -> list[ModelPlugin]:
    return [factory() for factory in _REGISTRY.values()]


def usb_status_items(info: DeviceInfo) -> list[StatusItem]:
    return [
        StatusItem("lp_path", info.lp_path, "usb"),
        StatusItem("vid_pid", info.vid_pid, "usb"),
        StatusItem("manufacturer", info.manufacturer, "usb"),
        StatusItem("product", info.product, "usb"),
        StatusItem("serial", info.serial, "usb"),
        StatusItem("ieee1284_id", info.ieee1284_id, "usb"),
    ]


def _offline_model_plugin(g: GlobalOptions) -> Optional[ModelPlugin]:
    """Last-used / sole registered model when no matching USB device is present."""
    from . import cache

    if g.model:
        return get_plugin(g.model)
    last = cache.load_last_model()
    if last:
        try:
            return get_plugin(last)
        except KeyError:
            pass
    models = list_models()
    if len(models) == 1:
        return get_plugin(models[0])
    return None


def pick_device_and_model(
    g: GlobalOptions,
    *,
    offline_ok: bool = False,
) -> tuple[Optional[DeviceInfo], ModelPlugin]:
    """Resolve --model (or auto-detect) and the best matching USB device.

    When *offline_ok* is true (``print --preview``), unmatched / missing USB
    falls back to ``--model``, recents.json, or the sole registered plugin —
    with ``info=None`` so geometry comes from cache/CLI.
    """
    from . import cache

    # Network target alone is enough — no USB required.
    if g.host or g.uri or endpoint_from_env():
        plugin = get_plugin(g.model) if g.model else get_plugin("lpbccfn")
        devices = discover_devices(vid=g.vid, pid=g.pid)
        if g.device:
            devices = [d for d in devices if d.lp_path == g.device] or devices
        info = devices[0] if devices else None
        cache.save_recent(
            model=plugin.name,
            serial=(info.serial if info else "") or "",
        )
        return info, plugin

    devices = discover_devices(vid=g.vid, pid=g.pid)
    if g.device:
        devices = [d for d in devices if d.lp_path == g.device] or devices

    if g.model:
        plugin = get_plugin(g.model)
        scored = sorted(
            ((plugin.match_score(d), d) for d in devices),
            key=lambda x: x[0],
            reverse=True,
        )
        info = scored[0][1] if scored and scored[0][0] > 0 else (
            devices[0] if devices else None
        )
        if offline_ok and info is not None and plugin.match_score(info) <= 0:
            info = None
        cache.save_recent(
            model=plugin.name,
            serial=(info.serial if info else "") or "",
        )
        return info, plugin

    best: tuple[float, Optional[ModelPlugin], Optional[DeviceInfo]] = (
        0.0,
        None,
        None,
    )
    for d in devices:
        for plugin in iter_plugins():
            score = plugin.match_score(d)
            if score > best[0]:
                best = (score, plugin, d)

    if best[1] is None:
        if offline_ok:
            plugin = _offline_model_plugin(g)
            if plugin is not None:
                latest = cache.load_latest_recent()
                serial = ""
                if latest and latest.get("model") == plugin.name:
                    serial = latest.get("serial") or ""
                cache.save_recent(model=plugin.name, serial=serial)
                return None, plugin
        if not devices:
            raise LookupError(
                "no USB printer under /dev/usb/lp* and no --host/--uri "
                "(or ACLAS_HOST). Plug in USB, pass --host IP, or: aclas discover"
                + (" (or use a prior media cache for --preview)" if offline_ok else "")
            )
        raise LookupError(
            "USB printer found but no model plugin matched: "
            f"{devices[0].vid_pid} {devices[0].product!r}. "
            f"Known models: {', '.join(list_models())}. "
            "Pass --model explicitly"
            + (" (or rely on recents for --preview)" if offline_ok else "")
            + "."
        )
    cache.save_recent(
        model=best[1].name,
        serial=(best[2].serial if best[2] else "") or "",
    )
    return best[2], best[1]


def build_status_report(
    g: GlobalOptions,
    info: Optional[DeviceInfo],
    plugin: ModelPlugin,
) -> StatusReport:
    report = StatusReport(device=info, model=plugin.name)
    if info:
        report.items.extend(usb_status_items(info))
    else:
        report.warnings.append("no USB device info available")

    # Annotate network target in the report when used.
    if g.uri or g.host or endpoint_from_env():
        try:
            if g.uri:
                ep = parse_uri(g.uri)
            elif g.host:
                from .net import NetEndpoint

                ep = NetEndpoint(host=g.host, port=g.port or 9100, source="cli")
            else:
                ep = endpoint_from_env()
            if ep:
                report.items.append(
                    StatusItem("uri", ep.uri, "net", note=ep.source or "lan")
                )
                report.items.append(StatusItem("host", ep.host, "net"))
                report.items.append(StatusItem("port", ep.port, "net"))
        except ValueError as e:
            report.warnings.append(f"network URI: {e}")

    device = plugin.open_device(g, info)
    try:
        contributed = plugin.contribute_status(g, info, device)
        report.items.extend(contributed)
    except OSError as e:
        report.warnings.append(f"status I/O error: {e}")
    return report
