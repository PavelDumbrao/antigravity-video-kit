#!/usr/bin/env python3
"""Environment diagnostics for antigravity-video-kit (Windows, macOS, Linux).

Checks OS, Python version (3.12 recommended on Windows/macOS), Git, ffmpeg,
local ports availability, and reachability of flow.google.com / vids.google.com.
Never modifies files or installs anything.
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any


def check_cmd(name: str, args: list[str] | None = None) -> dict[str, Any]:
    path = shutil.which(name)
    if not path:
        return {"found": False, "path": None, "version": None}
    version = None
    if args:
        try:
            out = subprocess.check_output(
                [path, *args], stderr=subprocess.STDOUT, timeout=10
            )
            version = out.decode("utf-8", "replace").strip().splitlines()[0][:120]
        except Exception:
            version = "installed"
    return {"found": True, "path": path, "version": version}


def is_port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((host, port)) != 0


def check_url(url: str, timeout: int = 12) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": "Mozilla/5.0 (compatible; preflight-check/1.0)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {
                "reachable": True,
                "status": resp.status,
                "final_url": resp.geturl(),
                "error": None,
            }
    except urllib.error.HTTPError as exc:
        # Redirects or auth-wall (302/401/403) still prove the host is reachable;
        # Google geo-blocks typically return 403/451 or redirect to unsupported page.
        final_url = exc.geturl() if hasattr(exc, "geturl") else url
        return {
            "reachable": exc.code in (200, 301, 302, 303, 307, 308, 401),
            "status": exc.code,
            "final_url": final_url,
            "error": f"HTTP {exc.code}",
        }
    except Exception as exc:
        return {
            "reachable": False,
            "status": None,
            "final_url": None,
            "error": str(exc)[:180],
        }


def collect_report(flow_port: int, vids_port: int, skip_network: bool) -> dict[str, Any]:
    py_ver = sys.version_info
    py_str = f"{py_ver.major}.{py_ver.minor}.{py_ver.micro}"
    os_name = platform.system()

    python_note = "OK"
    if py_ver < (3, 10):
        python_note = "Требуется Python 3.10+ (лучше Python 3.12)"
    elif (py_ver.major, py_ver.minor) != (3, 12):
        python_note = (
            f"Работает, но на {os_name} рекомендуем Python 3.12 "
            "(готовые бинарные пакеты без компилятора C++)"
        )

    git_info = check_cmd("git", ["--version"])
    ffmpeg_info = check_cmd("ffmpeg", ["-version"])
    docker_info = check_cmd("docker", ["--version"])

    ports = {
        str(flow_port): {"service": "flow2api", "free": is_port_free(flow_port)},
        str(vids_port): {"service": "vids2api", "free": is_port_free(vids_port)},
    }

    network: dict[str, Any] = {}
    if not skip_network:
        network["flow.google.com"] = check_url("https://flow.google.com")
        network["vids.google.com"] = check_url("https://vids.google.com")

    ready = (
        py_ver >= (3, 10)
        and git_info["found"]
        and all(p["free"] for p in ports.values())
    )

    return {
        "os": os_name,
        "os_release": platform.release(),
        "arch": platform.machine(),
        "python": {
            "version": py_str,
            "executable": sys.executable,
            "supported": py_ver >= (3, 10),
            "is_3_12": (py_ver.major, py_ver.minor) == (3, 12),
            "note": python_note,
        },
        "tools": {
            "git": git_info,
            "ffmpeg": ffmpeg_info,
            "docker": docker_info,
        },
        "ports": ports,
        "network": network,
        "ready_for_setup": ready,
    }


def print_human(report: dict[str, Any]) -> None:
    print("=== Проверка системы (antigravity-video-kit) ===")
    print(f"ОС: {report['os']} {report['os_release']} ({report['arch']})")
    py = report["python"]
    py_mark = "OK" if py["supported"] else "ERR"
    print(f"Python: [{py_mark}] {py['version']} ({py['executable']})")
    if py["note"] != "OK":
        print(f"  -> {py['note']}")

    for name, info in report["tools"].items():
        mark = "OK" if info["found"] else ("WARN" if name != "git" else "ERR")
        detail = info["version"] if info["found"] else "не найден"
        if not info["found"] and name == "ffmpeg":
            detail = "не найден (для самой настройки не нужен, пригодится потом для склейки видео)"
        if not info["found"] and name == "docker":
            detail = "не найден (для локального запуска на Windows/macOS через .venv он не нужен)"
        print(f"{name}: [{mark}] {detail}")

    print("\nПорты на 127.0.0.1:")
    for port, pinfo in report["ports"].items():
        mark = "OK (свободен)" if pinfo["free"] else "ЗАНЯТ (нужен другой порт или остановить сервис)"
        print(f"  :{port} ({pinfo['service']}) -> {mark}")

    if report["network"]:
        print("\nДоступность сервисов Google (через текущий VPN/прокси):")
        for host, ninfo in report["network"].items():
            if ninfo["reachable"]:
                print(f"  https://{host} -> OK (HTTP {ninfo['status']})")
            else:
                print(
                    f"  https://{host} -> НЕДОСТУПЕН ({ninfo['error']}). "
                    "Проверьте, включён ли зарубежный VPN/прокси."
                )

    print(
        "\nИтог:",
        "система готова к setup_services.py"
        if report["ready_for_setup"]
        else "есть пункты, которые нужно поправить до установки (см. выше).",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Preflight check for antigravity-video-kit")
    parser.add_argument("--flow-port", type=int, default=8000)
    parser.add_argument("--vids-port", type=int, default=8687)
    parser.add_argument("--skip-network", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()

    report = collect_report(args.flow_port, args.vids_port, args.skip_network)
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human(report)
    return 0 if report["ready_for_setup"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
