#!/usr/bin/env python3
"""Idempotent patcher for Vids2API, Flow2API, and Flow2API-Token-Updater.

Fixes all known out-of-the-box issues on Windows, macOS, and Chrome Manifest V3:
1. Vids2API extension manifest.json + background.js:
   - 'This function must be called during a user gesture' (MV3 permissions.contains)
   - Chromium Issue #189 missing SID/HSID/APISID/SIDCC without http://google.com/*
   - Active tab editor URL + authuser detection for multi-account browsers
2. Vids2API src/services/vids/client.py:
   - Google Vids new 'parts[].commands' format -> flatten into 'chunk'
   - Safe try/except around parse_model_chunk / parse_document_session in bootstrap()
   - Allow *.usercontent.google.com media CDN hosts in _download_media & download_video
3. Vids2API src/services/vids/video_input.py:
   - Raise MAX_VIDEO_BYTES from 50 MiB to 200 MiB for extended 1080p clips
4. Flow2API-Token-Updater manifest.json + popup.js + background.js:
   - Explicit http/https google.com + 127.0.0.1/localhost host_permissions
   - MV3 permissions.contains check before permissions.request
   - 20-minute auto-push default (faster than server's 30-min refresh cycle) + 5-min retry
5. Flow2API src/services/flow_{frontend,client,current}.py (PR #215):
   - Accept & download signed lh3.googleusercontent.com/asb/... links from ogiZ0b (=s0)
6. Flow2API src/services/flow_client.py (captcha auto-fallback):
   - Auto-fallback from primary mode (flow2api_team/personal/browser) to configured
     third-party solver (e.g. yescaptcha) with 180s unhealthy cooldown + >=500 check
7. Optional (--auto-sync-flow / --auto-sync-vids / --auto-sync-all):
   - Provisions local_defaults.json (chmod 600 / icacls) and patches background.js
     to prefill connection tokens automatically when loaded in Chrome.
"""

from __future__ import annotations

import argparse
import ast
import http.cookiejar
import json
import os
import platform
import stat
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

COOKIE_JAR = http.cookiejar.CookieJar()
LOCAL_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPCookieProcessor(COOKIE_JAR),
)


def protect_file(path: Path) -> None:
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


def patch_vids_manifest(vids_dir: Path) -> str:
    p = vids_dir / "extension" / "manifest.json"
    if not p.exists():
        return f"FAILED (missing {p})"
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    desired = [
        "http://google.com/*",
        "http://*.google.com/*",
        "https://google.com/*",
        "https://*.google.com/*",
        "http://127.0.0.1/*",
        "http://localhost/*",
    ]
    cur = data.get("host_permissions", [])
    if all(item in cur for item in desired):
        return "ALREADY_APPLIED"
    merged = list(dict.fromkeys([*desired, *cur]))
    data["host_permissions"] = merged
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    json.loads(p.read_text(encoding="utf-8"))
    return "APPLIED"


def patch_vids_background(vids_dir: Path) -> str:
    p = vids_dir / "extension" / "background.js"
    if not p.exists():
        return f"FAILED (missing {p})"
    src = p.read_text(encoding="utf-8-sig")
    marker = "/* avk-vids-bg-patched */"
    if marker in src:
        return "ALREADY_APPLIED"

    old_collect = """async function collectCookies() {
  const rows = await chrome.cookies.getAll({ url: "https://docs.google.com" });
  const jar = {};
  for (const row of rows) {
    jar[row.name] = true;
  }
  const missing = REQUIRED_COOKIES.filter((name) => !jar[name]);
  if (missing.length) {
    throw new Error(chrome.i18n.getMessage("errNotSignedIn", [missing.join(", ")]));
  }
  return rows.map((row) => ({
    name: row.name,
    value: row.value,
    domain: row.domain,
    path: row.path,
    secure: row.secure,
    httpOnly: row.httpOnly,
    sameSite: row.sameSite === "no_restriction" ? "none" : row.sameSite,
    expirationDate: row.expirationDate,
  }));
}"""

    new_collect = """/* avk-vids-bg-patched */
async function collectCookies() {
  const [docsRows, googleRows] = await Promise.all([
    chrome.cookies.getAll({ url: "https://docs.google.com" }),
    chrome.cookies.getAll({ domain: "google.com" }),
  ]);
  const dedup = new Map();
  for (const row of [...docsRows, ...googleRows]) {
    const key = `${row.name}|${row.domain}|${row.path}`;
    if (!dedup.has(key)) {
      dedup.set(key, row);
    }
  }
  const rows = Array.from(dedup.values());
  const jar = {};
  for (const row of rows) {
    jar[row.name] = true;
  }
  const missing = REQUIRED_COOKIES.filter((name) => !jar[name]);
  if (missing.length) {
    throw new Error(chrome.i18n.getMessage("errNotSignedIn", [missing.join(", ")]));
  }
  return rows.map((row) => ({
    name: row.name,
    value: row.value,
    domain: row.domain,
    path: row.path,
    secure: row.secure,
    httpOnly: row.httpOnly,
    hostOnly: row.hostOnly,
    sameSite: row.sameSite === "no_restriction" ? "none" : row.sameSite,
    expirationDate: row.expirationDate,
  }));
}

async function findEditorFromActiveTab() {
  try {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    for (const tab of tabs) {
      if (!tab.url) continue;
      const address = new URL(tab.url);
      if (address.hostname === "docs.google.com" && EDITOR_PATH_RE.test(address.pathname)) {
        const uMatch = address.pathname.match(/^\\/videos\\/u\\/(\\d+)\\//);
        const authuser = address.searchParams.get("authuser") || (uMatch ? uMatch[1] : "0");
        return `${address.origin}${address.pathname}?authuser=${authuser}`;
      }
    }
  } catch (_err) {
    // Ignore tab inspection errors and fall back to Vids home.
  }
  return null;
}"""

    old_perm = """async function ensureServerPermission(serverUrl) {
  const origin = new URL(serverUrl).origin + "/*";
  const granted = await chrome.permissions.request({ origins: [origin] });
  if (!granted) {
    throw new Error(chrome.i18n.getMessage("errPermission"));
  }
}"""

    new_perm = """async function ensureServerPermission(serverUrl) {
  const origin = new URL(serverUrl).origin + "/*";
  const alreadyGranted = await chrome.permissions.contains({ origins: [origin] });
  if (alreadyGranted) {
    return;
  }
  const granted = await chrome.permissions.request({ origins: [origin] });
  if (!granted) {
    throw new Error(chrome.i18n.getMessage("errPermission"));
  }
}"""

    old_push_editor = """  let editorUrl = await findEditorFromHome();
  if (!editorUrl) {
    editorUrl = await createBlankDocument();
  }"""

    new_push_editor = """  let editorUrl = await findEditorFromActiveTab();
  if (!editorUrl) {
    editorUrl = await findEditorFromHome();
  }
  if (!editorUrl) {
    editorUrl = await createBlankDocument();
  }"""

    for anchor_name, anchor in (
        ("collectCookies", old_collect),
        ("ensureServerPermission", old_perm),
        ("pushAccount.editorUrl", old_push_editor),
    ):
        if anchor not in src:
            return f"FAILED (anchor '{anchor_name}' not found in {p})"

    src = src.replace(old_collect, new_collect, 1)
    src = src.replace(old_perm, new_perm, 1)
    src = src.replace(old_push_editor, new_push_editor, 1)
    p.write_text(src, encoding="utf-8")
    return "APPLIED"


def patch_vids_client(vids_dir: Path) -> str:
    p = vids_dir / "src" / "services" / "vids" / "client.py"
    if not p.exists():
        return f"FAILED (missing {p})"
    src = p.read_text(encoding="utf-8-sig")

    changed = False

    # 1. parts -> chunk flattening inside parse_model_chunk()
    if "# avk-parts-to-chunk" not in src:
        anchor_parts = (
            "    except ValueError:\n"
            "        raise ValueError(\"Vids document initialization is not JSON\") from None\n"
            "    if (\n"
            "        not isinstance(model, dict)"
        )
        repl_parts = (
            "    except ValueError:\n"
            "        raise ValueError(\"Vids document initialization is not JSON\") from None\n"
            "    # avk-parts-to-chunk: flatten Google Vids parts[].commands into chunk\n"
            "    if (\n"
            "        isinstance(model, dict)\n"
            "        and not isinstance(model.get(\"chunk\"), list)\n"
            "        and isinstance(model.get(\"parts\"), list)\n"
            "    ):\n"
            "        _commands = []\n"
            "        for _part in model[\"parts\"]:\n"
            "            if isinstance(_part, dict) and isinstance(_part.get(\"commands\"), list):\n"
            "                _commands.extend(_part[\"commands\"])\n"
            "        model[\"chunk\"] = _commands\n"
            "    if (\n"
            "        not isinstance(model, dict)"
        )
        if anchor_parts not in src:
            return f"FAILED (anchor 'parse_model_chunk' not found in {p})"
        src = src.replace(anchor_parts, repl_parts, 1)
        changed = True

    # 2. Safe try/except around parse_model_chunk / parse_document_session in bootstrap()
    if "# avk-bootstrap-safe-chunk" not in src:
        anchor_boot = (
            "        flags = parse_flags(response.text)\n"
            "        model_chunk = (\n"
            "            parse_model_chunk(response.text) if MODEL_CHUNK_PATTERN.search(response.text) else None\n"
            "        )\n"
            "        document_session_id = (\n"
            "            parse_document_session(response.text, model_chunk[\"revision\"])\n"
            "            if model_chunk is not None and DOCUMENT_SESSION_PATTERN.search(response.text)\n"
            "            else None\n"
            "        )"
        )
        repl_boot = (
            "        flags = parse_flags(response.text)\n"
            "        # avk-bootstrap-safe-chunk: newer Vids docs only need model_chunk for /v1/images/edits\n"
            "        try:\n"
            "            model_chunk = (\n"
            "                parse_model_chunk(response.text) if MODEL_CHUNK_PATTERN.search(response.text) else None\n"
            "            )\n"
            "            document_session_id = (\n"
            "                parse_document_session(response.text, model_chunk[\"revision\"])\n"
            "                if model_chunk is not None and DOCUMENT_SESSION_PATTERN.search(response.text)\n"
            "                else None\n"
            "            )\n"
            "        except ValueError:\n"
            "            model_chunk = None\n"
            "            document_session_id = None"
        )
        if anchor_boot not in src:
            return f"FAILED (anchor 'bootstrap' not found in {p})"
        src = src.replace(anchor_boot, repl_boot, 1)
        changed = True

    # 3. Allow *.usercontent.google.com in _download_media() and download_video()
    if "# avk-media-host" not in src:
        old_dl_media = (
            '                    host.endswith(".googleusercontent.com")\n'
            '                    or (\n'
            '                        host == "docs.google.com"'
        )
        new_dl_media = (
            '                    host.endswith(".googleusercontent.com")\n'
            '                    or host.endswith(".usercontent.google.com")  # avk-media-host\n'
            '                    or (\n'
            '                        host == "docs.google.com"'
        )
        old_dl_video = (
            '                host == "contribution-rt.usercontent.google.com"\n'
            '                or host.endswith(".googleusercontent.com")\n'
            '            )\n'
            '        ):\n'
            '            raise ValueError("Unexpected Vids media URL")'
        )
        new_dl_video = (
            '                host == "contribution-rt.usercontent.google.com"\n'
            '                or host.endswith(".googleusercontent.com")\n'
            '                or host.endswith(".usercontent.google.com")\n'
            '            )\n'
            '        ):\n'
            '            raise ValueError("Unexpected Vids media URL")'
        )
        if old_dl_media not in src:
            return f"FAILED (anchor '_download_media' not found in {p})"
        if old_dl_video not in src:
            return f"FAILED (anchor 'download_video' not found in {p})"
        src = src.replace(old_dl_media, new_dl_media, 1)
        src = src.replace(old_dl_video, new_dl_video, 1)
        changed = True

    if not changed:
        return "ALREADY_APPLIED"

    ast.parse(src)
    p.write_text(src, encoding="utf-8")
    return "APPLIED"


def patch_vids_video_input(vids_dir: Path) -> str:
    p = vids_dir / "src" / "services" / "vids" / "video_input.py"
    if not p.exists():
        return f"FAILED (missing {p})"
    src = p.read_text(encoding="utf-8-sig")
    if "MAX_VIDEO_BYTES = 200 * 1024**2" in src:
        return "ALREADY_APPLIED"
    old = 'MAX_VIDEO_BYTES = 50 * 1024**2\nMAX_ENCODED_VIDEO = 4 * ((MAX_VIDEO_BYTES + 2) // 3)\nINVALID_VIDEO = "A valid MP4 up to 50 MiB with a 3–60 second video track is required"'
    new = 'MAX_VIDEO_BYTES = 200 * 1024**2\nMAX_ENCODED_VIDEO = 4 * ((MAX_VIDEO_BYTES + 2) // 3)\nINVALID_VIDEO = "A valid MP4 up to 200 MiB with a 3–60 second video track is required"'
    if old not in src:
        return f"FAILED (anchor 'MAX_VIDEO_BYTES' not found in {p})"
    src = src.replace(old, new, 1)
    ast.parse(src)
    p.write_text(src, encoding="utf-8")
    return "APPLIED"


def patch_flow_updater(updater_dir: Path) -> str:
    manifest_path = updater_dir / "manifest.json"
    popup_path = updater_dir / "popup.js"
    if not manifest_path.exists() or not popup_path.exists():
        return f"FAILED (missing manifest.json or popup.js in {updater_dir})"

    changed = False
    m_data = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    desired = [
        "http://google.com/*",
        "http://*.google.com/*",
        "https://google.com/*",
        "https://*.google.com/*",
        "http://127.0.0.1/*",
        "http://localhost/*",
    ]
    cur = m_data.get("host_permissions", [])
    if not all(item in cur for item in desired):
        m_data["host_permissions"] = list(dict.fromkeys([*desired, *cur]))
        manifest_path.write_text(
            json.dumps(m_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        json.loads(manifest_path.read_text(encoding="utf-8"))
        changed = True

    popup_src = popup_path.read_text(encoding="utf-8-sig")
    if "/* avk-perm-contains */" not in popup_src:
        old_req = (
            "async function requestApiPermission(apiUrl) {\n"
            "    const url = new URL(apiUrl);\n"
            "    const originPattern = `${url.protocol}//${url.hostname}/*`;\n"
            "    const granted = await chrome.permissions.request({ origins: [originPattern] });"
        )
        new_req = (
            "async function requestApiPermission(apiUrl) {\n"
            "    /* avk-perm-contains */\n"
            "    const url = new URL(apiUrl);\n"
            "    const originPattern = `${url.protocol}//${url.hostname}/*`;\n"
            "    if (await chrome.permissions.contains({ origins: [originPattern] })) {\n"
            "        return;\n"
            "    }\n"
            "    const granted = await chrome.permissions.request({ origins: [originPattern] });"
        )
        if old_req not in popup_src:
            return f"FAILED (anchor 'requestApiPermission' not found in {popup_path})"
        popup_src = popup_src.replace(old_req, new_req, 1)
        popup_path.write_text(popup_src, encoding="utf-8")
        changed = True

    bg_path = updater_dir / "background.js"
    if bg_path.exists():
        bg_src = bg_path.read_text(encoding="utf-8-sig")
        if "/* avk-updater-20m */" not in bg_src:
            bg_changed = False
            if "const DEFAULT_REFRESH_INTERVAL = 60;" in bg_src:
                bg_src = bg_src.replace(
                    "const DEFAULT_REFRESH_INTERVAL = 60;",
                    "/* avk-updater-20m */\nconst DEFAULT_REFRESH_INTERVAL = 20;\nconst RETRY_ALARM_NAME = 'tokenRefreshRetry';",
                    1,
                )
                bg_changed = True
            old_alarm = """    chrome.alarms.create(ALARM_NAME, {
        delayInMinutes: intervalMinutes,
        periodInMinutes: intervalMinutes
    });"""
            new_alarm = """    await chrome.alarms.clear(RETRY_ALARM_NAME);
    chrome.alarms.create(ALARM_NAME, {
        delayInMinutes: 1,
        periodInMinutes: intervalMinutes
    });"""
            if old_alarm in bg_src:
                bg_src = bg_src.replace(old_alarm, new_alarm, 1)
                bg_changed = True
            old_on_alarm = """chrome.alarms.onAlarm.addListener(async (alarm) => {
    if (alarm.name === ALARM_NAME) {"""
            new_on_alarm = """chrome.alarms.onAlarm.addListener(async (alarm) => {
    if (alarm.name === ALARM_NAME || alarm.name === RETRY_ALARM_NAME) {"""
            if old_on_alarm in bg_src:
                bg_src = bg_src.replace(old_on_alarm, new_on_alarm, 1)
                old_fail = """        } else {
            chrome.notifications.create({"""
                new_fail = """        } else {
            if (alarm.name === ALARM_NAME) {
                chrome.alarms.create(RETRY_ALARM_NAME, { delayInMinutes: 5 });
            }
            chrome.notifications.create({"""
                bg_src = bg_src.replace(old_fail, new_fail, 1)
                bg_changed = True
            if bg_changed:
                bg_path.write_text(bg_src, encoding="utf-8")
                changed = True

    return "APPLIED" if changed else "ALREADY_APPLIED"


def patch_flow_signed_lh3(flow_dir: Path) -> str:
    """Apply PR #215 fix for signed lh3.googleusercontent.com links returned by ogiZ0b."""
    fe_path = flow_dir / "src" / "services" / "flow_frontend.py"
    fc_path = flow_dir / "src" / "services" / "flow_client.py"
    cur_path = flow_dir / "src" / "services" / "flow_current.py"
    for p in (fe_path, fc_path, cur_path):
        if not p.exists():
            return f"FAILED (missing {p})"

    fe_src = fe_path.read_text(encoding="utf-8-sig")
    fc_src = fc_path.read_text(encoding="utf-8-sig")
    cur_src = cur_path.read_text(encoding="utf-8-sig")

    if "FLOW_SIGNED_IMAGE_URL_PREFIX" in fe_src and "_inline_signed_frontend_images" in fc_src:
        return "ALREADY_APPLIED"

    changed = False
    if "FLOW_SIGNED_IMAGE_URL_PREFIX" not in fe_src:
        if "import base64\n" not in fe_src:
            if "import json\n" not in fe_src:
                return f"FAILED (import anchor missing in {fe_path})"
            fe_src = fe_src.replace("import json\n", "import base64\nimport json\n", 1)

        cls_anchor = "class FlowFrontendMixin:"
        if cls_anchor not in fe_src:
            return f"FAILED (class anchor missing in {fe_path})"
        fe_src = fe_src.replace(
            cls_anchor,
            'FLOW_SIGNED_IMAGE_URL_PREFIX = "https://lh3.googleusercontent.com/"\n'
            '_LH3_SIZE_SUFFIX_RE = re.compile(r"=[a-z][^/=]*$", re.IGNORECASE)\n\n\n'
            + cls_anchor,
            1,
        )

        old_find = (
            "        if isinstance(value, str):\n"
            "            marker = f\"/{media_kind}/\"\n"
            '            return value if value.startswith("https://") and marker in value else ""'
        )
        new_find = (
            "        if isinstance(value, str):\n"
            "            marker = f\"/{media_kind}/\"\n"
            '            if value.startswith("https://") and marker in value:\n'
            "                return value\n"
            '            if media_kind == "image" and value.startswith(FLOW_SIGNED_IMAGE_URL_PREFIX):\n'
            "                return value\n"
            '            return ""'
        )
        if old_find not in fe_src:
            return f"FAILED (_find_flow_content_url anchor missing in {fe_path})"
        fe_src = fe_src.replace(old_find, new_find, 1)

        old_uuid = (
            "        elif isinstance(value, dict):\n"
            "            for item in value.values():\n"
            "                url = cls._find_flow_content_url(item, media_kind)\n"
            "                if url:\n"
            "                    return url\n"
            '        return ""\n\n'
            "    @staticmethod\n"
            "    def _is_uuid(value: Any) -> bool:"
        )
        helper_methods = '''        elif isinstance(value, dict):
            for item in value.values():
                url = cls._find_flow_content_url(item, media_kind)
                if url:
                    return url
        return ""

    async def _inline_signed_frontend_images(
        self,
        result: Dict[str, Any],
        google_cookies: Optional[str] = None,
        token_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Download signed lh3 image links (=s0) with the account session cookies."""
        media_list = result.get("media") if isinstance(result, dict) else None
        targets = []
        for media in media_list if isinstance(media_list, list) else []:
            image = media.get("image") if isinstance(media, dict) else None
            generated = image.get("generatedImage") if isinstance(image, dict) else None
            if not isinstance(generated, dict):
                continue
            url = str(generated.get("fifeUrl") or "")
            if url.startswith(FLOW_SIGNED_IMAGE_URL_PREFIX) and "/image/" not in url:
                targets.append((generated, url))
        if not targets:
            return result

        cookie_storage = await self._resolve_flow_frontend_cookie_storage(
            google_cookies=google_cookies, token_id=token_id
        )
        cookie_storage = self.get_updated_flow_cookies(cookie_storage) or cookie_storage
        if not cookie_storage:
            return result

        async with AsyncSession(impersonate="chrome") as session:
            for generated, url in targets:
                try:
                    content, content_type = await self._fetch_signed_flow_image(
                        session, url, cookie_storage
                    )
                except Exception as error:
                    debug_logger.log_warning(
                        f"[IMAGE] Failed to download signed Flow image: {error}"
                    )
                    continue
                generated["fifeUrl"] = (
                    f"data:{content_type};base64,"
                    + base64.b64encode(content).decode("ascii")
                )
        return result

    @staticmethod
    async def _fetch_signed_flow_image(
        session: AsyncSession, url: str, cookie_storage: str
    ) -> tuple[bytes, str]:
        def headers_for(target: str) -> Dict[str, str]:
            headers = {
                "Accept": "image/avif,image/webp,image/png,image/*,*/*;q=0.8",
                "Referer": "https://labs.google/",
            }
            cookie_header = serialize_cookie_header_for_url(cookie_storage, target)
            if cookie_header:
                headers["Cookie"] = cookie_header
            return headers

        current = url
        response = None
        for _ in range(6):
            response = await session.get(
                current, headers=headers_for(current), allow_redirects=False, timeout=90
            )
            location = response.headers.get("location")
            if response.status_code in (301, 302, 303, 307, 308) and location:
                current = urljoin(current, location)
                continue
            break
        if response is None or response.status_code != 200 or not response.content:
            raise RuntimeError(
                f"HTTP {getattr(response, 'status_code', None)} for signed image link"
            )

        best = response
        full_size_url = _LH3_SIZE_SUFFIX_RE.sub("", current) + "=s0"
        if full_size_url != current:
            full = await session.get(
                full_size_url, headers=headers_for(full_size_url), timeout=90
            )
            if full.status_code == 200 and len(full.content or b"") > len(best.content):
                best = full
        content_type = (
            (best.headers.get("content-type") or "image/png").split(";")[0].strip()
        )
        return best.content, content_type

    @staticmethod
    def _is_uuid(value: Any) -> bool:'''
        if old_uuid not in fe_src:
            return f"FAILED (_is_uuid anchor missing in {fe_path})"
        fe_src = fe_src.replace(old_uuid, helper_methods, 1)
        ast.parse(fe_src)
        fe_path.write_text(fe_src, encoding="utf-8")
        changed = True

    if "_inline_signed_frontend_images" not in fc_src:
        old_fc = (
            "                    result = self._normalize_frontend_image_generation_response(\n"
            "                        frontend_payload\n"
            "                    )"
        )
        new_fc = old_fc + (
            "\n                    result = await self._inline_signed_frontend_images(\n"
            "                        result, google_cookies=frontend_cookie_storage\n"
            "                    )"
        )
        if old_fc not in fc_src:
            return f"FAILED (image normalize anchor missing in {fc_path})"
        fc_src = fc_src.replace(old_fc, new_fc, 1)
        ast.parse(fc_src)
        fc_path.write_text(fc_src, encoding="utf-8")
        changed = True

    if "_inline_signed_frontend_images" not in cur_src:
        old_cur = "                result = self._normalize_frontend_image_generation_response(payload)"
        new_cur = old_cur + (
            "\n                result = await self._inline_signed_frontend_images(\n"
            "                    result, google_cookies=google_cookies, token_id=token_id\n"
            "                )"
        )
        if old_cur not in cur_src:
            return f"FAILED (image normalize anchor missing in {cur_path})"
        cur_src = cur_src.replace(old_cur, new_cur, 1)
        ast.parse(cur_src)
        cur_path.write_text(cur_src, encoding="utf-8")
        changed = True

    return "APPLIED" if changed else "ALREADY_APPLIED"


def patch_flow_captcha_fallback(flow_dir: Path) -> str:
    """Add automatic YesCaptcha/third-party fallback and 180s team cooldown to FlowClient."""
    fc_path = flow_dir / "src" / "services" / "flow_client.py"
    if not fc_path.exists():
        return f"FAILED (missing {fc_path})"
    src = fc_path.read_text(encoding="utf-8-sig")
    if "_resolve_recaptcha_method_candidates" in src:
        return "ALREADY_APPLIED"

    replacements = [
        (
            "        self._remote_browser_prefill_last_sent: Dict[str, float] = {}",
            "        self._remote_browser_prefill_last_sent: Dict[str, float] = {}\n"
            "        self._flow2api_team_cooldown_until: float = 0.0",
            "flow_client:init",
        ),
        (
            '''    def _resolve_third_party_captcha_method(self) -> Optional[str]:
        """返回第一个已配置密钥的第三方打码方式（yescaptcha 优先）。

        SPrCad 等 batchexecute RPC 只接受第三方打码 token；
        browser/personal harvest 出的 token 会被 UNUSUAL_ACTIVITY 拒绝。
        """
        if config.captcha_method == FLOW2API_TEAM_CAPTCHA_METHOD:
            # 内置团队打码始终可用（地址/密钥写死），优先作为第三方 token 来源。
            return FLOW2API_TEAM_CAPTCHA_METHOD
        for method, attr in (
            ("yescaptcha", "yescaptcha_api_key"),
            ("capmonster", "capmonster_api_key"),
            ("ezcaptcha", "ezcaptcha_api_key"),
            ("capsolver", "capsolver_api_key"),
            ("captcharun", "captcharun_api_key"),
            ("twocaptcha", "twocaptcha_api_key"),
        ):
            if str(getattr(config, attr, "") or "").strip():
                return method
        return None''',
            '''    _THIRD_PARTY_CAPTCHA_KEY_ATTRS = (
        ("yescaptcha", "yescaptcha_api_key"),
        ("capmonster", "capmonster_api_key"),
        ("ezcaptcha", "ezcaptcha_api_key"),
        ("capsolver", "capsolver_api_key"),
        ("captcharun", "captcharun_api_key"),
        ("twocaptcha", "twocaptcha_api_key"),
    )

    def _is_flow2api_team_cooling_down(self) -> bool:
        return time.monotonic() < float(
            getattr(self, "_flow2api_team_cooldown_until", 0.0) or 0.0
        )

    def _mark_flow2api_team_unhealthy(self, cooldown_seconds: float = 180.0) -> None:
        self._flow2api_team_cooldown_until = time.monotonic() + max(10.0, cooldown_seconds)

    def _configured_third_party_captcha_methods(self) -> List[str]:
        return [
            method
            for method, attr in self._THIRD_PARTY_CAPTCHA_KEY_ATTRS
            if str(getattr(config, attr, "") or "").strip()
        ]

    def _resolve_recaptcha_method_candidates(
        self, primary_method: Optional[str] = None
    ) -> List[str]:
        """Build ordered reCAPTCHA method list with automatic fallback (YesCaptcha priority)."""
        primary = str(primary_method or getattr(config, "captcha_method", "") or "").strip()
        configured = self._configured_third_party_captcha_methods()
        candidates: List[str] = []
        if primary:
            candidates.append(primary)
        for method in configured:
            if method not in candidates:
                candidates.append(method)
        if FLOW2API_TEAM_CAPTCHA_METHOD not in candidates:
            candidates.append(FLOW2API_TEAM_CAPTCHA_METHOD)
        if (
            self._is_flow2api_team_cooling_down()
            and FLOW2API_TEAM_CAPTCHA_METHOD in candidates
            and len(candidates) > 1
        ):
            candidates = [m for m in candidates if m != FLOW2API_TEAM_CAPTCHA_METHOD]
        return candidates

    def _resolve_third_party_captcha_method(self) -> Optional[str]:
        """返回第一个已配置密钥的第三方打码方式（yescaptcha 优先）。

        SPrCad 等 batchexecute RPC 只接受第三方打码 token；
        browser/personal harvest 出的 token 会被 UNUSUAL_ACTIVITY 拒绝。
        """
        configured = self._configured_third_party_captcha_methods()
        if config.captcha_method == FLOW2API_TEAM_CAPTCHA_METHOD:
            if self._is_flow2api_team_cooling_down() and configured:
                return configured[0]
            return FLOW2API_TEAM_CAPTCHA_METHOD
        if configured:
            return configured[0]
        return None''',
            "flow_client:resolve_methods",
        ),
        (
            '''        captcha_method = method_override or config.captcha_method
        previous = self._get_captcha_request_context()
        if previous.get("method") == "browser" and previous.get("owner") is asyncio.current_task():
            await self._notify_browser_captcha_request_finished(previous.get("browser_ref"))
        self._set_captcha_request_context({
            "method": captcha_method, "token_id": token_id, "project_id": project_id,
            "owner": asyncio.current_task(),
        })
        debug_logger.log_info(
            f"[reCAPTCHA] 开始获取 token: method={captcha_method}, project_id={project_id}, action={action}"
        )''',
            '''        if method_override:
            candidates = [str(method_override).strip()]
        else:
            candidates = self._resolve_recaptcha_method_candidates()
        primary_method = candidates[0] if candidates else str(config.captcha_method or "").strip()

        for idx, candidate in enumerate(candidates):
            if idx > 0:
                debug_logger.log_warning(
                    f"[reCAPTCHA] {primary_method} 未返回可用 token，自动回退到 {candidate}"
                )
            token, browser_id = await self._get_recaptcha_token_single(
                candidate,
                project_id=project_id,
                action=action,
                token_id=token_id,
                website_url=website_url,
            )
            if token:
                if idx > 0:
                    debug_logger.log_warning(
                        f"[reCAPTCHA] 已通过回退渠道 {candidate} 成功获取 token (主渠道={primary_method})"
                    )
                return token, browser_id
        return None, None

    async def _get_recaptcha_token_single(
        self,
        captcha_method: str,
        *,
        project_id: str,
        action: str = "IMAGE_GENERATION",
        token_id: Optional[int] = None,
        website_url: Optional[str] = None,
    ) -> tuple[Optional[str], Optional[Union[int, str]]]:
        previous = self._get_captcha_request_context()
        if previous.get("method") == "browser" and previous.get("owner") is asyncio.current_task():
            await self._notify_browser_captcha_request_finished(previous.get("browser_ref"))
        self._set_captcha_request_context({
            "method": captcha_method, "token_id": token_id, "project_id": project_id,
            "owner": asyncio.current_task(),
        })
        debug_logger.log_info(
            f"[reCAPTCHA] 开始获取 token: method={captcha_method}, project_id={project_id}, action={action}"
        )''',
            "flow_client:get_recaptcha_wrapper",
        ),
        (
            '''                    debug_logger.log_info(
                        f"[reCAPTCHA {method}] createTask response status: {result.status_code}"
                    )
                    result_json = result.json()''',
            '''                    debug_logger.log_info(
                        f"[reCAPTCHA {method}] createTask response status: {result.status_code}"
                    )
                    if result.status_code >= 500:
                        debug_logger.log_warning(
                            f"[reCAPTCHA {method}] createTask HTTP {result.status_code} ({base_url})"
                        )
                        if method == FLOW2API_TEAM_CAPTCHA_METHOD:
                            self._mark_flow2api_team_unhealthy()
                        return None
                    result_json = result.json()''',
            "flow_client:createTask_5xx",
        ),
        (
            '''        except Exception as e:
            debug_logger.log_error(f"[reCAPTCHA {method}] error: {str(e)}")
            return None''',
            '''        except Exception as e:
            debug_logger.log_error(f"[reCAPTCHA {method}] error: {str(e)}")
            if method == FLOW2API_TEAM_CAPTCHA_METHOD:
                self._mark_flow2api_team_unhealthy()
            return None''',
            "flow_client:exception_cooldown",
        ),
    ]

    for old, new, label in replacements:
        count = src.count(old)
        if count != 1:
            return f"FAILED ({label}: expected 1 match, found {count} in {fc_path})"
        src = src.replace(old, new, 1)

    ast.parse(src)
    fc_path.write_text(src, encoding="utf-8")
    return "APPLIED"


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


def configure_flow_autosync(base_dir: Path, email: str, connection_token: str | None) -> str:
    updater_dir = base_dir / "Flow2API-Token-Updater"
    flow_env = parse_env(base_dir / "flow2api" / ".env")
    flow_url = f"http://{flow_env.get('FLOW2API_HOST', '127.0.0.1')}:{flow_env.get('FLOW2API_PORT', '8000')}"

    tok = connection_token
    if not tok:
        pw = flow_env.get("FLOW2API_ADMIN_PASSWORD", "")
        if not pw:
            return "FAILED (no FLOW2API_ADMIN_PASSWORD and no --connection-token)"
        try:
            login_req = urllib.request.Request(
                f"{flow_url}/api/admin/login",
                data=json.dumps(
                    {
                        "username": flow_env.get("FLOW2API_ADMIN_USERNAME", "admin"),
                        "password": pw,
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with LOCAL_OPENER.open(login_req, timeout=10) as resp:
                admin_tok = json.loads(resp.read().decode("utf-8"))["token"]

            cfg_req = urllib.request.Request(
                f"{flow_url}/api/plugin/config",
                data=json.dumps({}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {admin_tok}",
                },
                method="POST",
            )
            with LOCAL_OPENER.open(cfg_req, timeout=10) as resp:
                tok = json.loads(resp.read().decode("utf-8"))["connection_token"]
        except Exception as exc:
            return f"FAILED (cannot fetch connection_token from {flow_url}: {exc})"

    defaults = {
        "apiUrl": f"{flow_url}/api/plugin/update-token",
        "connectionToken": tok,
        "loginAccount": email.strip().lower(),
        "refreshInterval": 20,
    }
    defaults_path = updater_dir / "local_defaults.json"
    defaults_path.write_text(json.dumps(defaults, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    protect_file(defaults_path)

    bg_path = updater_dir / "background.js"
    bg_src = bg_path.read_text(encoding="utf-8-sig")
    if "/* avk-autosync-defaults */" not in bg_src:
        old_init = """async function initializeExtension() {
    await migrateLegacyConfig();
    await setupAlarm();
    await restoreSyncBadge();
}"""
        new_init = """/* avk-autosync-defaults */
async function loadLocalDefaultsIfNeeded() {
    try {
        const cur = await getConfig();
        if (cur.apiUrl && cur.connectionToken) {
            return false;
        }
        const resp = await fetch(chrome.runtime.getURL('local_defaults.json'));
        if (!resp.ok) {
            return false;
        }
        const defaults = await resp.json();
        if (!defaults || !defaults.apiUrl || !defaults.connectionToken) {
            return false;
        }
        const merged = {
            apiUrl: cur.apiUrl || defaults.apiUrl,
            connectionToken: cur.connectionToken || defaults.connectionToken,
            loginAccount: cur.loginAccount || defaults.loginAccount || '',
            refreshInterval: cur.refreshInterval || defaults.refreshInterval || 20
        };
        if (merged.loginAccount) {
            await saveConfig(merged);
            return true;
        }
        await Promise.all([
            chrome.storage.sync.set({
                apiUrl: merged.apiUrl,
                refreshInterval: merged.refreshInterval
            }),
            chrome.storage.local.set({
                connectionToken: merged.connectionToken
            })
        ]);
        return false;
    } catch (_err) {
        return false;
    }
}

async function initializeExtension() {
    await migrateLegacyConfig();
    const shouldSyncNow = await loadLocalDefaultsIfNeeded();
    await setupAlarm();
    await restoreSyncBadge();
    if (shouldSyncNow) {
        runTokenSync().catch((err) => Logger.error('Auto-sync failed', { error: err.message }));
    }
}"""
        if old_init not in bg_src:
            return f"FAILED (anchor 'initializeExtension' not found in {bg_path})"
        bg_src = bg_src.replace(old_init, new_init, 1)
        bg_path.write_text(bg_src, encoding="utf-8")

    return "APPLIED (local_defaults.json created + protected)"


def configure_vids_autosync(
    base_dir: Path, push_token: str | None, remark: str
) -> str:
    vids_dir = base_dir / "vids2api"
    ext_dir = vids_dir / "extension"
    bg_path = ext_dir / "background.js"
    if not bg_path.exists():
        return f"FAILED (missing {bg_path})"

    vids_env = parse_env(vids_dir / ".env")
    vids_url = f"http://{vids_env.get('VIDS2API_HOST', '127.0.0.1')}:{vids_env.get('VIDS2API_PORT', '8687')}"

    tok = (push_token or "").strip()
    if not tok:
        pw = vids_env.get("VIDS2API_ADMIN_PASSWORD", "")
        if not pw:
            return "FAILED (no VIDS2API_ADMIN_PASSWORD and no --vids-push-token)"
        try:
            login_req = urllib.request.Request(
                f"{vids_url}/api/admin/login",
                data=json.dumps(
                    {
                        "username": vids_env.get("VIDS2API_ADMIN_USERNAME", "admin"),
                        "password": pw,
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with LOCAL_OPENER.open(login_req, timeout=10) as resp:
                resp.read()

            get_req = urllib.request.Request(f"{vids_url}/api/config/extension", method="GET")
            with LOCAL_OPENER.open(get_req, timeout=10) as resp:
                cur_cfg = json.loads(resp.read().decode("utf-8"))

            cur_tok = (cur_cfg.get("push_token") or "").strip()
            cur_enabled = bool(cur_cfg.get("enabled"))
            if not cur_enabled or not cur_tok:
                post_body = {
                    "enabled": True,
                    "regenerate": not bool(cur_tok),
                    "auto_enable_on_update": True,
                }
                if cur_tok:
                    post_body["push_token"] = cur_tok
                set_req = urllib.request.Request(
                    f"{vids_url}/api/config/extension",
                    data=json.dumps(post_body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with LOCAL_OPENER.open(set_req, timeout=10) as resp:
                    cur_cfg = json.loads(resp.read().decode("utf-8"))
                tok = (cur_cfg.get("push_token") or "").strip()
            else:
                tok = cur_tok
            if not tok:
                return "FAILED (Vids2API returned empty push_token)"
        except Exception as exc:
            return f"FAILED (cannot configure Vids2API extension push at {vids_url}: {exc})"

    defaults = {
        "serverUrl": vids_url,
        "pushToken": tok,
        "remark": remark.strip() or "local-auto",
    }
    defaults_path = ext_dir / "local_defaults.json"
    defaults_path.write_text(
        json.dumps(defaults, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    protect_file(defaults_path)

    bg_src = bg_path.read_text(encoding="utf-8-sig")
    if "/* avk-vids-autosync */" not in bg_src:
        old_get_settings = """function getSettings() {
  return chrome.storage.local
    .get({ serverUrl: "", pushToken: "", remark: "" })
    .then((stored) => ({
      serverUrl: (stored.serverUrl || "").trim().replace(/\\/+$/, ""),
      pushToken: (stored.pushToken || "").trim(),
      remark: (stored.remark || "").trim(),
    }));
}"""
        new_get_settings = """/* avk-vids-autosync */
async function getSettings() {
  const stored = await chrome.storage.local.get({ serverUrl: "", pushToken: "", remark: "" });
  let serverUrl = (stored.serverUrl || "").trim().replace(/\\/+$/, "");
  let pushToken = (stored.pushToken || "").trim();
  let remark = (stored.remark || "").trim();
  if (!serverUrl || !pushToken) {
    try {
      const resp = await fetch(chrome.runtime.getURL("local_defaults.json"));
      if (resp.ok) {
        const defaults = await resp.json();
        serverUrl = serverUrl || String(defaults.serverUrl || "").trim().replace(/\\/+$/, "");
        pushToken = pushToken || String(defaults.pushToken || "").trim();
        remark = remark || String(defaults.remark || "").trim();
        if (serverUrl && pushToken) {
          await chrome.storage.local.set({ serverUrl, pushToken, remark });
        }
      }
    } catch (_err) {
      // Optional local_defaults.json not present.
    }
  }
  return { serverUrl, pushToken, remark };
}

chrome.runtime.onInstalled.addListener(() => {
  getSettings()
    .then((s) => {
      if (s.serverUrl && s.pushToken) {
        return pushAccount();
      }
      return null;
    })
    .catch((err) => {
      console.warn("Vids2API auto-sync on install skipped:", err && err.message ? err.message : err);
    });
});"""
        if old_get_settings not in bg_src:
            return f"FAILED (anchor 'getSettings' not found in {bg_path})"
        bg_src = bg_src.replace(old_get_settings, new_get_settings, 1)
        bg_path.write_text(bg_src, encoding="utf-8")

    return "APPLIED (local_defaults.json created + protected)"


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply known fixes to Vids2API and Flow2API")
    parser.add_argument("--base", type=Path, default=Path.home() / "hardcoding-video-stack")
    parser.add_argument(
        "--auto-sync-flow",
        action="store_true",
        help="Write Flow2API-Token-Updater/local_defaults.json for 1-click setup (requires running flow2api or --connection-token)",
    )
    parser.add_argument(
        "--auto-sync-vids",
        action="store_true",
        help="Enable Vids2API extension push and write vids2api/extension/local_defaults.json (requires running vids2api or --vids-push-token)",
    )
    parser.add_argument(
        "--auto-sync-all",
        action="store_true",
        help="Enable both --auto-sync-vids and --auto-sync-flow for zero-password 2-click Chrome setup",
    )
    parser.add_argument("--email", default="", help="Optional Google account email for --auto-sync-flow")
    parser.add_argument("--connection-token", default=None, help="Optional Flow2API connection_token")
    parser.add_argument("--vids-push-token", default=None, help="Optional Vids2API extension push_token")
    parser.add_argument("--vids-remark", default="local-auto", help="Account label for --auto-sync-vids")
    args = parser.parse_args()

    base_dir = args.base.expanduser().resolve()
    vids_dir = base_dir / "vids2api"
    flow_dir = base_dir / "flow2api"
    updater_dir = base_dir / "Flow2API-Token-Updater"

    results = [
        ("1. vids2api/extension/manifest.json", patch_vids_manifest(vids_dir)),
        ("2. vids2api/extension/background.js", patch_vids_background(vids_dir)),
        ("3. vids2api/src/services/vids/client.py", patch_vids_client(vids_dir)),
        ("4. vids2api/src/services/vids/video_input.py", patch_vids_video_input(vids_dir)),
        ("5. Flow2API-Token-Updater", patch_flow_updater(updater_dir)),
        ("6. flow2api signed lh3 images (PR #215)", patch_flow_signed_lh3(flow_dir)),
        ("7. flow2api captcha auto-fallback", patch_flow_captcha_fallback(flow_dir)),
    ]

    if args.auto_sync_flow or args.auto_sync_all:
        results.append(
            ("8. Flow2API-Token-Updater auto-sync", configure_flow_autosync(base_dir, args.email, args.connection_token))
        )
    if args.auto_sync_vids or args.auto_sync_all:
        results.append(
            ("9. Vids2API extension auto-sync", configure_vids_autosync(base_dir, args.vids_push_token, args.vids_remark))
        )

    failed = False
    print("=== Результаты патчей (antigravity-video-kit) ===")
    for label, status in results:
        print(f"  {label}: {status}")
        if status.startswith("FAILED"):
            failed = True

    if failed:
        print("\nЕсть ошибки при патче. Проверьте пути и версию апстрим-репозиториев.", file=sys.stderr)
        return 1

    print("\nВсе патчи применены успешно. Если сервер Vids2API уже был запущен — перезапустите его.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
