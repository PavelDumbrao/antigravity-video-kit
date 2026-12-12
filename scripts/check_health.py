#!/usr/bin/env python3
"""Health and quota checker for local Vids2API and Flow2API.

Strictly disables system/VPN proxy for 127.0.0.1 requests (prevents HTTP 400
with Clash Verge on Windows/macOS). Never prints passwords or API keys.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

COOKIE_JAR = http.cookiejar.CookieJar()
LOCAL_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPCookieProcessor(COOKIE_JAR),
)


def parse_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def mask_email(email: str) -> str:
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        return f"{local[0]}*@{domain}"
    return f"{local[:2]}***{local[-1]}@{domain}"


def http_json(url: str, method: str = "GET", body: dict | None = None, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with LOCAL_OPENER.open(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"detail": raw[:200]}


def admin_login(base_url: str, username: str, password: str) -> dict[str, str] | None:
    """Authenticate via cookie jar (Vids2API) or bearer token (Flow2API)."""
    code, data = http_json(
        f"{base_url}/api/admin/login",
        method="POST",
        body={"username": username, "password": password},
    )
    if code != 200:
        return None
    if isinstance(data, dict):
        tok = data.get("token") or data.get("access_token")
        if tok:
            return {"Authorization": f"Bearer {tok}"}
    return {}


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Vids2API and Flow2API health and quotas")
    parser.add_argument("--base", type=Path, default=Path.home() / "hardcoding-video-stack")
    parser.add_argument("--vids-url", default=None)
    parser.add_argument("--flow-url", default=None)
    parser.add_argument("--quotas", action="store_true", help="Login to admin API and show connected accounts/quotas")
    parser.add_argument("--mask-email", action="store_true", help="Mask email addresses in output")
    args = parser.parse_args()

    base_dir = args.base.expanduser().resolve()
    vids_env = parse_env(base_dir / "vids2api" / ".env")
    flow_env = parse_env(base_dir / "flow2api" / ".env")

    vids_url = (
        args.vids_url
        or f"http://{vids_env.get('VIDS2API_HOST', '127.0.0.1')}:{vids_env.get('VIDS2API_PORT', '8687')}"
    ).rstrip("/")
    flow_url = (
        args.flow_url
        or f"http://{flow_env.get('FLOW2API_HOST', '127.0.0.1')}:{flow_env.get('FLOW2API_PORT', '8000')}"
    ).rstrip("/")

    all_ok = True

    print(f"=== Vids2API ({vids_url}) ===")
    try:
        code, data = http_json(f"{vids_url}/health")
        if code == 200:
            print("health: OK ->", json.dumps(data, ensure_ascii=False))
        else:
            print(f"health: ERR HTTP {code} -> {data}")
            all_ok = False
    except Exception as exc:
        print(f"health: НЕ ЗАПУЩЕН ({exc})")
        all_ok = False

    if args.quotas and vids_env.get("VIDS2API_ADMIN_PASSWORD"):
        try:
            hdrs = admin_login(
                vids_url,
                vids_env.get("VIDS2API_ADMIN_USERNAME", "admin"),
                vids_env["VIDS2API_ADMIN_PASSWORD"],
            )
            if hdrs is not None:
                c2, accs = http_json(
                    f"{vids_url}/api/accounts",
                    headers=hdrs,
                )
                if c2 == 200:
                    items = accs if isinstance(accs, list) else accs.get("accounts", [])
                    print(f"аккаунтов Vids2API: {len(items)}")
                    for a in items:
                        em = a.get("email") or a.get("remark") or f"id={a.get('id')}"
                        if args.mask_email and "@" in str(em):
                            em = mask_email(str(em))
                        print(
                            f"  - {em} | status={a.get('status')} | "
                            f"video={a.get('quota_video_available')}/{a.get('quota_video_limit')} | "
                            f"image={a.get('quota_image_available')}/{a.get('quota_image_limit')}"
                        )
        except Exception as exc:
            print(f"quotas: ошибка запроса ({exc})")

    print(f"\n=== Flow2API ({flow_url}) ===")
    try:
        code, data = http_json(f"{flow_url}/health")
        if code == 200:
            print("health: OK ->", json.dumps(data, ensure_ascii=False))
        else:
            print(f"health: ERR HTTP {code} -> {data}")
            all_ok = False
    except Exception as exc:
        print(f"health: НЕ ЗАПУЩЕН ({exc})")
        all_ok = False

    if args.quotas and flow_env.get("FLOW2API_ADMIN_PASSWORD"):
        try:
            hdrs = admin_login(
                flow_url,
                flow_env.get("FLOW2API_ADMIN_USERNAME", "admin"),
                flow_env["FLOW2API_ADMIN_PASSWORD"],
            )
            if hdrs is not None:
                c2, toks = http_json(
                    f"{flow_url}/api/tokens",
                    headers=hdrs,
                )
                if c2 == 200:
                    items = toks if isinstance(toks, list) else toks.get("tokens", [])
                    print(f"аккаунтов Flow2API: {len(items)}")
                    for t in items:
                        em = t.get("email") or f"id={t.get('id')}"
                        if args.mask_email and "@" in str(em):
                            em = mask_email(str(em))
                        tier = t.get("paygate_tier") or t.get("user_paygate_tier") or "-"
                        print(
                            f"  - {em} | active={t.get('is_active')} | "
                            f"credits={t.get('credits')} | tier={tier} | ban={t.get('ban_reason')}"
                        )
        except Exception as exc:
            print(f"quotas: ошибка запроса ({exc})")

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
