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
4. Flow2API-Token-Updater manifest.json + popup.js:
   - Explicit http/https google.com + 127.0.0.1/localhost host_permissions
   - MV3 permissions.contains check before permissions.request
5. Optional (--auto-sync-flow):
   - Provisions local_defaults.json (chmod 600 / icacls) and patches background.js
     to prefill connection_token / apiUrl automatically when loaded in Chrome.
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

    return "APPLIED" if changed else "ALREADY_APPLIED"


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
        "refreshInterval": 60,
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
            refreshInterval: cur.refreshInterval || defaults.refreshInterval || 60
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
    updater_dir = base_dir / "Flow2API-Token-Updater"

    results = [
        ("1. vids2api/extension/manifest.json", patch_vids_manifest(vids_dir)),
        ("2. vids2api/extension/background.js", patch_vids_background(vids_dir)),
        ("3. vids2api/src/services/vids/client.py", patch_vids_client(vids_dir)),
        ("4. vids2api/src/services/vids/video_input.py", patch_vids_video_input(vids_dir)),
        ("5. Flow2API-Token-Updater", patch_flow_updater(updater_dir)),
    ]

    if args.auto_sync_flow or args.auto_sync_all:
        results.append(
            ("6. Flow2API-Token-Updater auto-sync", configure_flow_autosync(base_dir, args.email, args.connection_token))
        )
    if args.auto_sync_vids or args.auto_sync_all:
        results.append(
            ("7. Vids2API extension auto-sync", configure_vids_autosync(base_dir, args.vids_push_token, args.vids_remark))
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
