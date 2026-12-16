#!/usr/bin/env python3
"""Unified cross-platform CLI client for Vids2API and Flow2API (stdlib Python only).

Automatically disables system/VPN proxy for 127.0.0.1 / localhost so local calls
never hit HTTP 400 Bad Request under Clash Verge or other proxy tools.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import mimetypes
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
RETRYABLE_NET_ERRORS = (
    urllib.error.URLError,
    ssl.SSLError,
    http.client.RemoteDisconnected,
    http.client.IncompleteRead,
    http.client.HTTPException,
    ConnectionResetError,
    TimeoutError,
    OSError,
)


def load_env(env_path: Path | None) -> None:
    candidates = []
    if env_path:
        candidates.append(env_path)
    else:
        here = Path(__file__).resolve().parent.parent
        candidates.extend([Path.cwd() / ".env", here / ".env"])
    for path in candidates:
        if path.exists():
            for raw in path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            break


def raw_b64(path: str) -> str:
    """Return plain base64 without data:... prefix (required by Vids2API)."""
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def data_uri(path: str, default_mime: str = "image/png") -> str:
    """Return data:<mime>;base64,... URI (required by Flow2API)."""
    mt = mimetypes.guess_type(path)[0] or default_mime
    return f"data:{mt};base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")


_DATA_URI_RE = re.compile(r"^data:([^;]+);base64,(.+)$", re.DOTALL)


def is_local_url(url: str) -> bool:
    return any(host in url for host in ("127.0.0.1", "localhost", "[::1]"))


def open_url(req: urllib.request.Request, timeout: int = 180):
    if is_local_url(req.full_url):
        return LOCAL_OPENER.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def download_bytes(url: str, headers: dict[str, str] | None = None, attempts: int = 4, timeout: int = 180) -> bytes:
    if url.startswith("data:"):
        m = _DATA_URI_RE.match(url.strip())
        if not m:
            raise RuntimeError("Invalid data URI returned by server")
        return base64.b64decode(m.group(2).strip(), validate=True)
    last_err: Exception | None = None
    for i in range(max(1, attempts)):
        try:
            hdrs = {"Connection": "close"}
            if headers:
                hdrs.update(headers)
            req = urllib.request.Request(url, headers=hdrs)
            with open_url(req, timeout=timeout) as resp:
                return resp.read()
        except RETRYABLE_NET_ERRORS as exc:
            last_err = exc
            if i < attempts - 1:
                time.sleep(2 * (2**i))
    curl_exe = "curl.exe" if os.name == "nt" else "curl"
    cmd = [curl_exe, "-fsSL", "--retry", "2", "--max-time", str(timeout)]
    if is_local_url(url):
        cmd.extend(["--noproxy", "127.0.0.1,localhost"])
    if headers:
        for k, v in headers.items():
            cmd.extend(["-H", f"{k}: {v}"])
    cmd.append(url)
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode == 0 and res.stdout:
        return res.stdout
    raise RuntimeError(f"Download failed ({last_err}; curl_rc={res.returncode})")


def json_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: int = 300,
) -> tuple[int, Any]:
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with open_url(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"detail": raw[:600]}


def cmd_status(args: argparse.Namespace) -> int:
    vids_url = os.environ.get("VIDS2API_URL", "http://127.0.0.1:8687").rstrip("/")
    flow_url = os.environ.get("FLOW2API_URL", "http://127.0.0.1:8000").rstrip("/")
    for name, url in (("Vids2API", vids_url), ("Flow2API", flow_url)):
        try:
            code, data = json_request(f"{url}/health", timeout=10)
            print(f"{name} ({url}): HTTP {code} -> {json.dumps(data, ensure_ascii=False)}")
        except Exception as exc:
            print(f"{name} ({url}): OFFLINE ({exc})")
    return 0


def _vids_headers(need_idempotency: bool = True) -> tuple[str, dict[str, str]]:
    url = os.environ.get("VIDS2API_URL", "http://127.0.0.1:8687").rstrip("/")
    key = os.environ.get("VIDS2API_API_KEY", "").strip()
    if not key:
        raise RuntimeError("VIDS2API_API_KEY не задан (проверьте .env)")
    hdrs = {"Authorization": f"Bearer {key}"}
    if need_idempotency:
        hdrs["Idempotency-Key"] = str(uuid.uuid4())
    return url, hdrs


def _save_out(out_path: str, data: bytes) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return out


def cmd_vids_image(args: argparse.Namespace) -> int:
    base, hdrs = _vids_headers(need_idempotency=True)
    code, resp = json_request(
        f"{base}/v1/images/generations",
        method="POST",
        headers=hdrs,
        payload={"model": "vids-image", "prompt": args.prompt, "n": 1},
        timeout=300,
    )
    if code not in (200, 201):
        print(f"Ошибка Vids2API ({code}): {resp}", file=sys.stderr)
        return 1
    item = (resp.get("data") or [{}])[0]
    if item.get("b64_json"):
        raw = base64.b64decode(item["b64_json"])
    elif item.get("url"):
        c_url = item["url"] if item["url"].startswith("http") else f"{base}{item['url']}"
        raw = download_bytes(c_url, headers={"Authorization": hdrs["Authorization"]})
    else:
        print(f"Неожиданный ответ Vids2API: {resp}", file=sys.stderr)
        return 1
    out = _save_out(args.out, raw)
    print(f"OK -> {out} ({len(raw)} bytes)")
    return 0


def cmd_vids_video(args: argparse.Namespace) -> int:
    base, hdrs = _vids_headers(need_idempotency=True)
    body: dict[str, Any] = {
        "model": "vids-video",
        "mode": args.mode,
        "prompt": args.prompt,
        "seconds": args.seconds,
        "size": args.size,
        "shot_mode": args.shot_mode,
    }
    if args.source_id:
        body["source_id"] = args.source_id
    if args.image:
        if len(args.image) == 1 and args.mode == "animate":
            body["image_base64"] = raw_b64(args.image[0])
        else:
            body["images_base64"] = [raw_b64(p) for p in args.image]
    if args.video:
        body["video_base64"] = raw_b64(args.video)

    code, resp = json_request(
        f"{base}/v1/videos",
        method="POST",
        headers=hdrs,
        payload=body,
        timeout=600,
    )
    if code not in (200, 201, 202):
        print(f"Ошибка Vids2API ({code}): {resp}", file=sys.stderr)
        return 1

    gen_id = resp.get("id")
    status = resp.get("status", "")
    deadline = time.time() + args.timeout
    while status not in ("completed", "succeeded", "failed", "error") and gen_id:
        if time.time() > deadline:
            print(f"Таймаут ожидания Vids2API (id={gen_id}, status={status})", file=sys.stderr)
            return 1
        time.sleep(3)
        _, resp = json_request(
            f"{base}/v1/videos/{gen_id}",
            headers={"Authorization": hdrs["Authorization"]},
            timeout=60,
        )
        status = resp.get("status", "")

    if status in ("failed", "error"):
        print(f"Генерация Vids2API завершилась ошибкой: {resp}", file=sys.stderr)
        return 1

    content_url = resp.get("content_url") or (f"/v1/videos/{gen_id}/content" if gen_id else "")
    if not content_url:
        print(f"Нет content_url в ответе: {resp}", file=sys.stderr)
        return 1
    full_url = content_url if content_url.startswith("http") else f"{base}{content_url}"
    raw = download_bytes(full_url, headers={"Authorization": hdrs["Authorization"]}, timeout=300)
    out = _save_out(args.out, raw)
    print(f"OK -> {out} ({len(raw)} bytes)")
    if gen_id:
        print(f"SOURCE_ID {gen_id}")
    return 0


def cmd_vids_speech(args: argparse.Namespace) -> int:
    base, hdrs = _vids_headers(need_idempotency=True)
    req = urllib.request.Request(
        f"{base}/v1/audio/speech",
        data=json.dumps(
            {"model": "vids-speech", "input": args.text, "voice": args.voice}
        ).encode("utf-8"),
        headers={**hdrs, "Content-Type": "application/json"},
        method="POST",
    )
    with open_url(req, timeout=300) as resp:
        ctype = resp.headers.get("Content-Type", "")
        raw = resp.read()
        if "json" in ctype:
            info = json.loads(raw.decode("utf-8", "replace"))
            gid = info.get("id")
            deadline = time.time() + 180
            while time.time() < deadline:
                _, st = json_request(
                    f"{base}/v1/vids/generations/{gid}",
                    headers={"Authorization": hdrs["Authorization"]},
                )
                if st.get("status") == "completed":
                    raw = download_bytes(
                        f"{base}/v1/vids/generations/{gid}/content",
                        headers={"Authorization": hdrs["Authorization"]},
                    )
                    break
                if st.get("status") in ("failed", "error"):
                    print(f"Ошибка Vids TTS: {st}", file=sys.stderr)
                    return 1
                time.sleep(2)
    out = _save_out(args.out, raw)
    print(f"OK -> {out} ({len(raw)} bytes)")
    return 0


def _flow_call(
    model: str,
    prompt: str,
    images: list[str],
    extend_id: str,
    timeout: int,
    *,
    upsample_id: str = "",
    video_path: str = "",
) -> tuple[str, str]:
    base = os.environ.get("FLOW2API_URL", "http://127.0.0.1:8000").rstrip("/")
    key = os.environ.get("FLOW2API_API_KEY", "").strip()
    if not key:
        raise RuntimeError("FLOW2API_API_KEY не задан (проверьте .env)")

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if video_path:
        content.append({"type": "video_url", "video_url": {"url": data_uri(video_path, default_mime="video/mp4")}})
    for img in images:
        content.append({"type": "image_url", "image_url": {"url": data_uri(img)}})
    if extend_id:
        content.append({"type": "image_url", "image_url": {"url": f"extend://{extend_id}"}})
    if upsample_id:
        content.append({"type": "image_url", "image_url": {"url": f"upsample://{upsample_id}"}})
    use_list = bool(images or extend_id or upsample_id or video_path)
    body = json.dumps(
        {
            "model": model,
            "stream": True,
            "messages": [{"role": "user", "content": content if use_list else prompt}],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        f"{base}/v1/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    chunks: list[str] = []
    with open_url(req, timeout=timeout) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                obj = json.loads(payload)
                delta = obj["choices"][0].get("delta", {})
                if delta.get("content"):
                    chunks.append(delta["content"])
                elif delta.get("reasoning_content"):
                    pass
            except Exception:
                pass
    full = "".join(chunks)

    m_vid = re.search(r"<video[^>]+src=['\"]([^'\"]+)['\"]", full)
    m_img = re.search(r"!\[[^\]]*\]\(([^)]+)\)", full)
    m_url = re.search(r"((?:https?://|data:(?:image|video|audio)/[A-Za-z0-9.+_-]+;base64,)[^\s'\"<>)]+)", full)
    media_url = ""
    if m_vid:
        media_url = m_vid.group(1)
    elif m_img:
        media_url = m_img.group(1)
    elif m_url:
        media_url = m_url.group(1)
    media_url = media_url.strip(" \t\r\n'\"<>")
    if not media_url:
        raise RuntimeError(f"Flow2API не вернул ссылку на медиа. Ответ: {full[:500]}")

    m_id = re.search(r"(?:media_id|MEDIA_ID|video_media_id)\s*[:=]\s*([A-Za-z0-9_:-]+)", full)
    return media_url, (m_id.group(1) if m_id else "")


def cmd_flow_image(args: argparse.Namespace) -> int:
    media_url, _ = _flow_call(args.model, args.prompt, args.image or [], "", args.timeout)
    raw = download_bytes(media_url, timeout=180)
    out = _save_out(args.out, raw)
    print(f"OK -> {out} ({len(raw)} bytes)")
    return 0


def cmd_flow_video(args: argparse.Namespace) -> int:
    media_url, media_id = _flow_call(
        args.model,
        args.prompt,
        args.image or [],
        args.extend or "",
        args.timeout,
        upsample_id=args.upsample or "",
        video_path=args.video or "",
    )
    raw = download_bytes(media_url, timeout=300)
    out = _save_out(args.out, raw)
    print(f"OK -> {out} ({len(raw)} bytes)")
    if media_id:
        print(f"MEDIA_ID {media_id}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Unified CLI for Vids2API & Flow2API")
    p.add_argument("--env", type=Path, default=None, help="Path to .env file")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Check /health on both services").set_defaults(func=cmd_status)

    vi = sub.add_parser("vids-image", help="Generate image via Vids2API")
    vi.add_argument("--prompt", required=True)
    vi.add_argument("--out", required=True)
    vi.set_defaults(func=cmd_vids_image)

    vv = sub.add_parser("vids-video", help="Generate/animate/extend/upscale video via Vids2API")
    vv.add_argument("--mode", default="text", choices=["text", "animate", "ingredients", "edit", "extend", "upscale"])
    vv.add_argument("--prompt", required=True)
    vv.add_argument("--seconds", type=int, default=4)
    vv.add_argument("--size", default="1920x1080", choices=["1280x720", "720x1280", "1920x1080", "1080x1920"])
    vv.add_argument("--shot-mode", default="auto", choices=["auto", "long_take", "montage"])
    vv.add_argument("--image", action="append", default=[], help="Reference image path (repeatable)")
    vv.add_argument("--video", default="", help="Optional input MP4 path")
    vv.add_argument("--source-id", default="", help="Previous Vids generation ID for extend/upscale/edit")
    vv.add_argument("--timeout", type=int, default=600)
    vv.add_argument("--out", required=True)
    vv.set_defaults(func=cmd_vids_video)

    vs = sub.add_parser("vids-speech", help="Generate WAV speech via Vids2API")
    vs.add_argument("--text", required=True)
    vs.add_argument("--voice", default="Fenrir")
    vs.add_argument("--out", required=True)
    vs.set_defaults(func=cmd_vids_speech)

    fi = sub.add_parser("flow-image", help="Generate image via Flow2API (Nano Banana 3 / 2.1)")
    fi.add_argument("--model", default="gemini-nano-banana-3-landscape-2k")
    fi.add_argument("--prompt", required=True)
    fi.add_argument("--image", action="append", default=[])
    fi.add_argument("--timeout", type=int, default=300)
    fi.add_argument("--out", required=True)
    fi.set_defaults(func=cmd_flow_image)

    fv = sub.add_parser("flow-video", help="Generate, edit (V2V), extend, or upscale video via Flow2API (Omni / Veo)")
    fv.add_argument("--model", default="omni-1.2-flash-3s-landscape")
    fv.add_argument("--prompt", required=True)
    fv.add_argument("--image", action="append", default=[])
    fv.add_argument("--video", default="", help="Optional input MP4 path for V2V edit (requires PR #214 / video_url support)")
    fv.add_argument("--extend", default="", help="MEDIA_ID from previous Flow generation")
    fv.add_argument("--upsample", default="", help="MEDIA_ID from previous Flow clip for 1080p/4K upscale")
    fv.add_argument("--timeout", type=int, default=900)
    fv.add_argument("--out", required=True)
    fv.set_defaults(func=cmd_flow_video)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    load_env(args.env)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
