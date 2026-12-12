#!/usr/bin/env python3
"""Cross-platform installer for Vids2API, Flow2API, and Flow2API-Token-Updater.

Clones all three upstream repos into --base (default ~/hardcoding-video-stack),
creates isolated Python .venv environments (unless --skip-pip), generates
cryptographically strong random admin passwords and API keys BEFORE first run,
binds both services strictly to 127.0.0.1, locks secret file permissions
(chmod 600 on POSIX, icacls on Windows), and creates launcher shortcuts.

Never prints passwords or API keys to stdout/stderr.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
from pathlib import Path

REPOS = {
    "vids2api": "https://github.com/TheSmallHanCat/vids2api.git",
    "flow2api": "https://github.com/TheSmallHanCat/flow2api.git",
    "Flow2API-Token-Updater": "https://github.com/TheSmallHanCat/Flow2API-Token-Updater.git",
}


def run(cmd: list[str], cwd: Path | None = None) -> None:
    subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=True)


def protect_file(path: Path) -> None:
    """Restrict file permissions to current user only (chmod 600 / icacls)."""
    if platform.system() == "Windows":
        username = os.environ.get("USERNAME") or os.getlogin()
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{username}:(R,W)"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    else:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def replace_toml_section_keys(text: str, section: str, updates: dict[str, str | int]) -> str:
    """Update string or integer values strictly inside [section] of a TOML file."""
    lines = text.splitlines(keepends=True)
    in_section = False
    section_re = re.compile(r"^\s*\[([^\]]+)\]\s*(?:#.*)?$")
    out: list[str] = []

    for line in lines:
        m = section_re.match(line)
        if m:
            in_section = m.group(1).strip() == section
            out.append(line)
            continue

        if in_section:
            for key, new_val in updates.items():
                if isinstance(new_val, int) and not isinstance(new_val, bool):
                    km = re.match(
                        rf'^(\s*{re.escape(key)}\s*=\s*)\d+(\s*(?:#.*)?\r?\n?)$',
                        line,
                    )
                    if km:
                        line = f"{km.group(1)}{new_val}{km.group(2)}"
                        break
                else:
                    km = re.match(
                        rf'^(\s*{re.escape(key)}\s*=\s*)"[^"]*"(\s*(?:#.*)?\r?\n?)$',
                        line,
                    )
                    if km:
                        line = f'{km.group(1)}"{new_val}"{km.group(2)}'
                        break
        out.append(line)

    return "".join(out)


def ensure_parent_git_exclude(base_dir: Path) -> None:
    """If base_dir sits inside an existing git repository, add it to .git/info/exclude."""
    resolved = base_dir.resolve()
    for parent in resolved.parents:
        git_dir = parent / ".git"
        if git_dir.is_dir():
            rel = resolved.relative_to(parent).as_posix().rstrip("/") + "/"
            exclude_file = git_dir / "info" / "exclude"
            exclude_file.parent.mkdir(parents=True, exist_ok=True)
            existing = exclude_file.read_text(encoding="utf-8") if exclude_file.exists() else ""
            lines = {ln.strip() for ln in existing.splitlines()}
            if rel not in lines:
                prefix = "" if (not existing or existing.endswith("\n")) else "\n"
                exclude_file.write_text(
                    existing + prefix + f"# Added by antigravity-video-kit\n{rel}\n",
                    encoding="utf-8",
                )
                print(f"[git-exclude] добавлено {rel} в {exclude_file}")
            break


def clone_if_missing(name: str, url: str, target_dir: Path) -> str:
    if (target_dir / ".git").exists():
        return "EXISTS"
    if target_dir.exists() and any(target_dir.iterdir()):
        return "EXISTS"
    run(["git", "clone", url, str(target_dir)])
    return "CLONED"


def setup_venv(repo_dir: Path, python_exe: str, skip_pip: bool) -> Path:
    venv_dir = repo_dir / ".venv"
    venv_python = (
        venv_dir / "Scripts" / "python.exe"
        if platform.system() == "Windows"
        else venv_dir / "bin" / "python"
    )
    if not venv_python.exists():
        run([python_exe, "-m", "venv", str(venv_dir)])
    if not skip_pip:
        req = repo_dir / "requirements.txt"
        if req.exists():
            run([str(venv_python), "-m", "pip", "install", "--upgrade", "pip"])
            run([str(venv_python), "-m", "pip", "install", "-r", str(req)])
    return venv_python


def parse_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def configure_vids2api(vids_dir: Path, port: int, regen: bool) -> dict[str, str]:
    env_file = vids_dir / ".env"
    toml_file = vids_dir / "config" / "setting.toml"
    example_file = vids_dir / "config" / "setting_example.toml"

    existing = parse_env_file(env_file)
    if not regen and existing.get("VIDS2API_API_KEY") and toml_file.exists():
        protect_file(env_file)
        protect_file(toml_file)
        return existing

    pw = secrets.token_urlsafe(24)
    key = "sk-vids-" + secrets.token_urlsafe(32)
    env_content = (
        f"VIDS2API_HOST=127.0.0.1\n"
        f"VIDS2API_PORT={port}\n"
        f"VIDS2API_ADMIN_USERNAME=admin\n"
        f"VIDS2API_ADMIN_PASSWORD={pw}\n"
        f"VIDS2API_API_KEY={key}\n"
    )
    env_file.write_text(env_content, encoding="utf-8")

    raw_toml = example_file.read_text(encoding="utf-8-sig")
    raw_toml = replace_toml_section_keys(raw_toml, "global", {"api_key": key})
    raw_toml = replace_toml_section_keys(raw_toml, "server", {"host": "127.0.0.1", "port": port})
    raw_toml = replace_toml_section_keys(raw_toml, "admin", {"password": pw})
    toml_file.write_text(raw_toml, encoding="utf-8")

    protect_file(env_file)
    protect_file(toml_file)
    return parse_env_file(env_file)


def configure_flow2api(flow_dir: Path, port: int, regen: bool) -> dict[str, str]:
    env_file = flow_dir / ".env"
    toml_file = flow_dir / "config" / "setting.toml"
    example_file = flow_dir / "config" / "setting_example.toml"

    existing = parse_env_file(env_file)
    if not regen and existing.get("FLOW2API_API_KEY") and toml_file.exists():
        protect_file(env_file)
        protect_file(toml_file)
        return existing

    pw = secrets.token_urlsafe(24)
    key = "sk-flow-" + secrets.token_urlsafe(32)
    env_content = (
        f"FLOW2API_HOST=127.0.0.1\n"
        f"FLOW2API_PORT={port}\n"
        f"FLOW2API_ADMIN_USERNAME=admin\n"
        f"FLOW2API_ADMIN_PASSWORD={pw}\n"
        f"FLOW2API_API_KEY={key}\n"
    )
    env_file.write_text(env_content, encoding="utf-8")

    raw_toml = example_file.read_text(encoding="utf-8-sig")
    raw_toml = replace_toml_section_keys(raw_toml, "global", {"api_key": key, "admin_password": pw})
    raw_toml = replace_toml_section_keys(raw_toml, "server", {"host": "127.0.0.1", "port": port})
    toml_file.write_text(raw_toml, encoding="utf-8")

    protect_file(env_file)
    protect_file(toml_file)
    return parse_env_file(env_file)


def write_kit_env(kit_env_path: Path, vids_cfg: dict[str, str], flow_cfg: dict[str, str]) -> None:
    kit_env_path.parent.mkdir(parents=True, exist_ok=True)
    content = (
        f"VIDS2API_URL=http://{vids_cfg.get('VIDS2API_HOST', '127.0.0.1')}:{vids_cfg.get('VIDS2API_PORT', '8687')}\n"
        f"VIDS2API_API_KEY={vids_cfg['VIDS2API_API_KEY']}\n\n"
        f"FLOW2API_URL=http://{flow_cfg.get('FLOW2API_HOST', '127.0.0.1')}:{flow_cfg.get('FLOW2API_PORT', '8000')}\n"
        f"FLOW2API_API_KEY={flow_cfg['FLOW2API_API_KEY']}\n"
    )
    kit_env_path.write_text(content, encoding="utf-8")
    protect_file(kit_env_path)


def create_launchers(base_dir: Path) -> list[Path]:
    created: list[Path] = []
    if platform.system() == "Windows":
        vids_bat = base_dir / "start-vids2api.bat"
        vids_bat.write_text(
            '@echo off\r\nchcp 65001 >nul\r\ncd /d "%~dp0vids2api"\r\n'
            '".venv\\Scripts\\python.exe" main.py\r\npause\r\n',
            encoding="utf-8",
        )
        flow_bat = base_dir / "start-flow2api.bat"
        flow_bat.write_text(
            '@echo off\r\nchcp 65001 >nul\r\ncd /d "%~dp0flow2api"\r\n'
            '".venv\\Scripts\\python.exe" main.py\r\npause\r\n',
            encoding="utf-8",
        )
        created.extend([vids_bat, flow_bat])
    else:
        for name in ("vids2api", "flow2api"):
            cmd_file = base_dir / f"start-{name}.command"
            cmd_file.write_text(
                f'#!/usr/bin/env bash\nset -euo pipefail\ncd "$(dirname "$0")/{name}"\n'
                'exec ".venv/bin/python" main.py\n',
                encoding="utf-8",
            )
            os.chmod(cmd_file, 0o755)
            created.append(cmd_file)

        start_all = base_dir / "start-all.sh"
        start_all.write_text(
            '#!/usr/bin/env bash\nset -euo pipefail\n'
            'BASE="$(cd "$(dirname "$0")" && pwd)"\n'
            'mkdir -p "$BASE/logs"\n'
            'for svc in vids2api flow2api; do\n'
            '  pidf="$BASE/logs/$svc.pid"\n'
            '  if [ -f "$pidf" ] && kill -0 "$(cat "$pidf")" 2>/dev/null; then\n'
            '    echo "$svc already running (PID $(cat "$pidf"))"\n'
            '  else\n'
            '    (cd "$BASE/$svc" && nohup ".venv/bin/python" main.py > "$BASE/logs/$svc.log" 2>&1 & echo $! > "$pidf")\n'
            '    echo "started $svc (PID $(cat "$pidf"))"\n'
            '  fi\n'
            'done\n',
            encoding="utf-8",
        )
        os.chmod(start_all, 0o755)

        stop_all = base_dir / "stop-all.sh"
        stop_all.write_text(
            '#!/usr/bin/env bash\nset -euo pipefail\n'
            'BASE="$(cd "$(dirname "$0")" && pwd)"\n'
            'for svc in vids2api flow2api; do\n'
            '  pidf="$BASE/logs/$svc.pid"\n'
            '  if [ -f "$pidf" ]; then\n'
            '    pid="$(cat "$pidf")"\n'
            '    if kill -0 "$pid" 2>/dev/null; then\n'
            '      kill "$pid" && echo "stopped $svc (PID $pid)"\n'
            '    fi\n'
            '    rm -f "$pidf"\n'
            '  fi\n'
            'done\n',
            encoding="utf-8",
        )
        os.chmod(stop_all, 0o755)
        created.extend([start_all, stop_all])

    return created


def main() -> int:
    parser = argparse.ArgumentParser(description="Install and securely configure Vids2API + Flow2API")
    parser.add_argument(
        "--base",
        type=Path,
        default=Path.home() / "hardcoding-video-stack",
        help="Target workspace folder (avoid spaces and Cyrillic; default ~/hardcoding-video-stack)",
    )
    parser.add_argument("--vids-port", type=int, default=8687)
    parser.add_argument("--flow-port", type=int, default=8000)
    parser.add_argument("--python", default=sys.executable, help="Python executable for creating .venv")
    parser.add_argument("--skip-pip", action="store_true", help="Skip pip install (dry-run / quick config test)")
    parser.add_argument("--regen-secrets", action="store_true", help="Regenerate .env and setting.toml secrets")
    parser.add_argument("--kit-env", type=Path, default=None, help="Optional .env path for video_cli.py")
    args = parser.parse_args()

    if not shutil.which("git"):
        print("Ошибка: git не найден в PATH.", file=sys.stderr)
        return 2

    base_dir = args.base.expanduser().resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    ensure_parent_git_exclude(base_dir)

    print(f"Рабочая папка: {base_dir}")
    for name, url in REPOS.items():
        status = clone_if_missing(name, url, base_dir / name)
        print(f"[repo] {name}: {status}")

    for svc in ("vids2api", "flow2api"):
        venv_py = setup_venv(base_dir / svc, args.python, args.skip_pip)
        print(f"[venv] {svc}: {venv_py} ({'pip skipped' if args.skip_pip else 'deps installed'})")

    vids_cfg = configure_vids2api(base_dir / "vids2api", args.vids_port, args.regen_secrets)
    flow_cfg = configure_flow2api(base_dir / "flow2api", args.flow_port, args.regen_secrets)
    print(f"[config] vids2api -> 127.0.0.1:{args.vids_port} (секреты закрыты)")
    print(f"[config] flow2api -> 127.0.0.1:{args.flow_port} (секреты закрыты)")

    if args.kit_env:
        write_kit_env(args.kit_env.expanduser().resolve(), vids_cfg, flow_cfg)
        print(f"[kit-env] записано в {args.kit_env} (права закрыты)")

    launchers = create_launchers(base_dir)
    for ln in launchers:
        print(f"[launcher] {ln.name}")

    print("\nГотово! Следующий шаг: запустить apply_patches.py для исправления известных ошибок Chrome/Vids.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
