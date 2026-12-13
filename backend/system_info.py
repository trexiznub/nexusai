"""
Mac system information using only built-in macOS tools (no extra packages):
disk (shutil), memory (sysctl + vm_stat), battery (pmset), OS (sw_vers).
Results are cached briefly so the dashboard never spawns processes in a loop.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import socket
import subprocess
import time

_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, ttl: float, producer):
    hit = _cache.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < ttl:
        return hit[1]
    value = producer()
    _cache[key] = (now, value)
    return value


def _run(args: list[str]) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def disk() -> dict:
    usage = shutil.disk_usage(os.path.expanduser("~"))
    return {
        "total": usage.total,
        "free": usage.free,
        "used": usage.used,
        "percent_used": round(usage.used / usage.total * 100, 1) if usage.total else None,
    }


def memory() -> dict:
    if platform.system() != "Darwin":
        return {"available": False}
    total = int((_run(["sysctl", "-n", "hw.memsize"]).strip() or 0))
    vm = _run(["vm_stat"])
    page_size_match = re.search(r"page size of (\d+) bytes", vm)
    page = int(page_size_match.group(1)) if page_size_match else 16384

    def pages(label: str) -> int:
        match = re.search(rf"{label}:\s+(\d+)", vm)
        return int(match.group(1)) if match else 0

    # Activity Monitor's "Memory Used" ≈ app (anonymous) + wired + compressed.
    app = pages("Anonymous pages") - pages("Pages purgeable")
    wired = pages("Pages wired down")
    compressed = pages("Pages occupied by compressor")
    used = max(0, (app + wired + compressed) * page)
    pressure = _run(["memory_pressure", "-Q"])
    free_pct = re.search(r"free percentage:\s*(\d+)%", pressure)
    return {
        "available": True,
        "total": total,
        "used": used,
        "percent_used": round(used / total * 100, 1) if total else None,
        "system_free_percent": int(free_pct.group(1)) if free_pct else None,
    }


def battery() -> dict:
    if platform.system() != "Darwin":
        return {"present": False}
    out = _run(["pmset", "-g", "batt"])
    match = re.search(r"(\d+)%;\s*([^;]+);\s*([^\n]*)", out)
    if not match:
        return {"present": False}
    remaining = re.search(r"(\d+:\d+) remaining", match.group(3))
    return {
        "present": True,
        "percent": int(match.group(1)),
        "state": match.group(2).strip(),          # charging / discharging / charged
        "source": "AC" if "AC Power" in out else "Battery",
        "time_remaining": remaining.group(1) if remaining else None,
    }


def os_info() -> dict:
    version = _run(["sw_vers", "-productVersion"]).strip() if platform.system() == "Darwin" else ""
    chip = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip() if platform.system() == "Darwin" else ""
    return {
        "system": platform.system(),
        "macos_version": version,
        "chip": chip or platform.processor(),
        "cpu_count": os.cpu_count(),
        "hostname": socket.gethostname(),
    }


def snapshot() -> dict:
    return {
        "disk": _cached("disk", 30, disk),
        "memory": _cached("memory", 5, memory),
        "battery": _cached("battery", 20, battery),
        "os": _cached("os", 3600, os_info),
    }


def suggestions(info: dict) -> list[str]:
    """Plain, factual performance suggestions derived from the snapshot."""
    tips = []
    d = info.get("disk") or {}
    m = info.get("memory") or {}
    b = info.get("battery") or {}
    if d.get("free") is not None and d["free"] < 20 * 1024**3:
        tips.append("Less than 20 GB free on your disk. Clearing Downloads and old models (`ollama rm`) will help macOS swap and cache efficiently.")
    if m.get("system_free_percent") is not None and m["system_free_percent"] < 20:
        tips.append("Memory pressure is high. Switch to a smaller model in Settings or close heavy browser tabs.")
    if b.get("present") and b.get("source") == "Battery" and (b.get("percent") or 100) < 25:
        tips.append("Battery is low. The Fast model mode generates fewer tokens and uses less energy per reply.")
    return tips


def network_reachable(timeout: float = 0.6) -> bool:
    """
    Reachability probe for the ONLINE/OFFLINE indicator only. Opens (and
    immediately closes) a TCP connection to a public DNS resolver; no data
    is sent. Disable it in Settings to make NEXUS fully silent on the network.
    """
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            with socket.create_connection((host, 53), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def network_status(enabled: bool) -> str:
    if not enabled:
        return "unknown"
    return "online" if _cached("network", 20, network_reachable) else "offline"
