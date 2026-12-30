"""Self-Update Detector & Atomic Upgrader for AI Primer Agent.

Automatically checks https://github.com/downsway-uk/AI-Primer-Agent for newer versions
(supporting both GitHub Releases and main-branch AI_Primer_Agent.exe updates with
zero-API-quota fallback), downloads and verifies integrity (PE MZ header + exact size
+ Git blob SHA-1 / SHA-256), and performs a safe atomic swap + relaunch while
preserving all user Projects, Data\\hub.db, Data\\vault.dpapi, LocalLLM, and Software.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from tkinter import scrolledtext, ttk
from typing import Callable

import hub_paths as _hp

APP_VERSION = "2.1.0"
GITHUB_OWNER = "downsway-uk"
GITHUB_REPO = "AI-Primer-Agent"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"
GITHUB_RELEASES_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_WEB = f"{GITHUB_REPO_URL}/releases/latest"
GITHUB_EXE_CONTENTS_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/AI_Primer_Agent.exe?ref=main"
GITHUB_EXE_COMMITS_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/commits?path=AI_Primer_Agent.exe&sha=main&per_page=1"
GITHUB_MAIN_RAW_EXE = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/main/AI_Primer_Agent.exe"
GITHUB_MAIN_RAW_UPDATER = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/main/bin/hub_updater.py"
GITHUB_MAIN_ATOM_URL = f"{GITHUB_REPO_URL}/commits/main.atom"

_UA = f"AI-Primer-Agent/{APP_VERSION} (+{GITHUB_REPO_URL})"
MIN_VALID_EXE_BYTES = 2 * 1024 * 1024
UPDATE_CHECK_COOLDOWN_SEC = 6 * 3600
IS_WINDOWS = sys.platform == "win32"


def parse_version(ver_str: str) -> tuple[int, ...]:
    """Parse a version string like 'v2.1.0' or '2.1.0.0' into a normalized integer tuple."""
    nums = [int(x) for x in re.findall(r"\d+", str(ver_str or ""))]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_ver: str, local_ver: str) -> bool:
    """Return True iff remote_ver is strictly newer than local_ver."""
    r = parse_version(remote_ver)
    l = parse_version(local_ver)
    n = max(len(r), len(l))
    r_pad = r + (0,) * (n - len(r))
    l_pad = l + (0,) * (n - len(l))
    return r_pad > l_pad


def parse_iso_utc(ts_str: str) -> float:
    """Parse an ISO-8601 UTC timestamp (e.g. '2026-12-25T10:52:31Z') to POSIX seconds."""
    s = str(ts_str or "").strip()
    if not s:
        return 0.0
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return _dt.datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def compute_git_blob_sha1(file_path: str | Path) -> str:
    """Compute the exact Git blob SHA-1 hash matching GitHub Contents API 'sha'."""
    p = Path(file_path)
    if not p.is_file():
        return ""
    size = p.stat().st_size
    h = hashlib.sha1()
    h.update(f"blob {size}\0".encode("ascii"))
    with p.open("rb") as fh:
        while True:
            chunk = fh.read(262144)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def compute_file_sha256(file_path: str | Path) -> str:
    """Compute streaming SHA-256 hex digest of a local file."""
    p = Path(file_path)
    if not p.is_file():
        return ""
    h = hashlib.sha256()
    with p.open("rb") as fh:
        while True:
            chunk = fh.read(262144)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def resolve_target_exe_path(app_root: Path | None = None) -> Path:
    """Return the installed AI_Primer_Agent.exe path (sys.executable when frozen, else <install_root>\\AI_Primer_Agent.exe)."""
    if _hp.is_frozen():
        return Path(sys.executable).resolve()
    root = Path(app_root).resolve() if app_root is not None else _hp.get_install_root()
    return root / "AI_Primer_Agent.exe"


def _find_curl_exe() -> str:
    if IS_WINDOWS:
        cand = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
        if cand.is_file():
            return str(cand)
    return shutil.which("curl.exe") or shutil.which("curl") or ""


def _http_get_text(url: str, *, timeout: float = 10.0) -> tuple[int, str, str]:
    """AV-safe HTTP/HTTPS GET returning (status_code, body_text, final_url)."""
    curl = _find_curl_exe()
    if curl:
        cmd = [
            curl, "-sSL", "--max-time", str(max(2, int(round(timeout)))),
            "-H", f"User-Agent: {_UA}",
            "-H", "Accept: application/vnd.github+json, text/plain, */*",
            "-w", "\n__HTTP_META__:%{http_code}|%{url_effective}",
        ]
        if IS_WINDOWS and url.lower().startswith("https://"):
            cmd.append("--ssl-no-revoke")
        cmd.append(url)
        try:
            res = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout + 4.0, env=_hp.clean_subprocess_env(),
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0),
            )
            raw = res.stdout or ""
            marker = "\n__HTTP_META__:"
            if marker in raw:
                body, meta = raw.rsplit(marker, 1)
                parts = meta.strip().split("|", 1)
                code = int(parts[0]) if parts and parts[0].isdigit() else 0
                eff_u = parts[1].strip() if len(parts) > 1 else url
                return code, body, eff_u
            if res.returncode == 0:
                return 200, raw, url
        except Exception:
            pass
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/vnd.github+json, */*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(getattr(resp, "status", 200)), resp.read().decode("utf-8", errors="replace"), str(resp.geturl() or url)
    except urllib.error.HTTPError as he:
        try:
            body = he.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return int(he.code or 0), body, url
    except Exception as ex:
        return 0, str(ex), url


def _extract_version_from_source(py_text: str) -> str:
    m = re.search(r'(?m)^\s*APP_VERSION\s*=\s*["\']([^"\']+)["\']', py_text or "")
    return m.group(1).strip() if m else ""


def _parse_github_atom_latest(atom_xml: str) -> dict:
    """Zero-API-quota parser for GitHub commits/main.atom returning latest commit sha, date, title, link."""
    if not atom_xml or "<entry>" not in atom_xml:
        return {}
    entry = atom_xml.split("<entry>", 1)[1].split("</entry>", 1)[0]
    m_id = re.search(r"Commit/([0-9a-fA-F]{7,40})", entry)
    m_upd = re.search(r"<updated>([^<]+)</updated>", entry)
    m_title = re.search(r"<title>([^<]+)</title>", entry)
    m_link = re.search(r'<link[^>]+href="([^"]+)"', entry)
    return {
        "sha": (m_id.group(1).lower() if m_id else ""),
        "date": (m_upd.group(1).strip() if m_upd else ""),
        "title": (m_title.group(1).strip() if m_title else ""),
        "url": (m_link.group(1).strip() if m_link else GITHUB_REPO_URL),
    }


def verify_downloaded_exe(
    file_path: str | Path,
    *,
    expected_size: int = 0,
    expected_git_sha: str = "",
    expected_sha256: str = "",
    min_bytes: int = MIN_VALID_EXE_BYTES,
) -> tuple[bool, str]:
    """Validate downloaded AI_Primer_Agent.exe integrity before swapping into place."""
    p = Path(file_path)
    if not p.is_file():
        return False, "Downloaded file is missing."
    sz = p.stat().st_size
    if sz < max(64, int(min_bytes)):
        return False, f"Downloaded file is too small ({sz} bytes); download may have failed or returned an error page."
    try:
        with p.open("rb") as fh:
            magic = fh.read(2)
    except OSError as ex:
        return False, f"Could not read downloaded file: {ex}"
    if magic != b"MZ":
        return False, "Downloaded file is not a valid Windows executable (missing MZ header)."
    if int(expected_size or 0) > 0 and sz != int(expected_size):
        return False, f"Size mismatch: expected {expected_size:,} bytes, got {sz:,} bytes."
    clean_git = str(expected_git_sha or "").strip().lower()
    if len(clean_git) == 40 and all(c in "0123456789abcdef" for c in clean_git):
        actual_git = compute_git_blob_sha1(p)
        if actual_git != clean_git:
            return False, f"Git SHA-1 verification failed (expected {clean_git[:10]}, got {actual_git[:10]})."
    clean_256 = str(expected_sha256 or "").strip().lower()
    if clean_256.startswith("sha256:"):
        clean_256 = clean_256.split(":", 1)[1].strip()
    if len(clean_256) == 64 and all(c in "0123456789abcdef" for c in clean_256):
        actual_256 = compute_file_sha256(p)
        if actual_256 != clean_256:
            return False, f"SHA-256 checksum verification failed (expected {clean_256[:12]}, got {actual_256[:12]})."
    return True, f"Verified executable ({sz / 1048576:.2f} MB)"


def download_update_exe(
    download_url: str,
    dest_path: str | Path,
    *,
    expected_size: int = 0,
    expected_git_sha: str = "",
    expected_sha256: str = "",
    min_bytes: int = MIN_VALID_EXE_BYTES,
    progress_cb: Callable[[int, int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 240.0,
) -> tuple[bool, str]:
    """Download AI_Primer_Agent.exe via AV-safe curl.exe (with urllib fallback) and verify integrity."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        try:
            dest.unlink()
        except OSError:
            pass

    curl = _find_curl_exe()
    downloaded_ok = False
    last_err = ""

    if curl:
        cmd = [
            curl, "-sSL", "-f", "--max-time", str(max(15, int(round(timeout)))),
            "-H", f"User-Agent: {_UA}",
            "-o", str(dest),
        ]
        if IS_WINDOWS and download_url.lower().startswith("https://"):
            cmd.append("--ssl-no-revoke")
        cmd.append(download_url)
        proc = None
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                env=_hp.clean_subprocess_env(),
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0),
            )
            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    return False, "Download cancelled by user."
                if time.monotonic() > deadline:
                    proc.terminate()
                    return False, "Download timed out."
                cur_sz = dest.stat().st_size if dest.is_file() else 0
                if progress_cb:
                    pct = int(min(99, round((cur_sz / expected_size) * 100))) if expected_size > 0 else 0
                    progress_cb(pct, cur_sz, expected_size)
                time.sleep(0.15)
            rc = proc.returncode
            err_b = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
            if rc == 0 and dest.is_file():
                downloaded_ok = True
            else:
                last_err = err_b or f"curl exited with code {rc}"
        except Exception as ex:
            last_err = str(ex)
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass

    if not downloaded_ok:
        try:
            req = urllib.request.Request(download_url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=min(60.0, timeout)) as resp:
                tot = int(resp.headers.get("Content-Length") or expected_size or 0)
                done = 0
                with dest.open("wb") as fh:
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            return False, "Download cancelled by user."
                        chunk = resp.read(262144)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        if progress_cb:
                            pct = int(min(99, round((done / tot) * 100))) if tot > 0 else 0
                            progress_cb(pct, done, tot)
            downloaded_ok = dest.is_file()
        except Exception as ex:
            last_err = str(ex)

    if not downloaded_ok:
        try:
            if dest.is_file():
                dest.unlink()
        except OSError:
            pass
        return False, f"Download failed: {last_err or 'unknown error'}"

    ok_v, msg_v = verify_downloaded_exe(
        dest,
        expected_size=expected_size,
        expected_git_sha=expected_git_sha,
        expected_sha256=expected_sha256,
        min_bytes=min_bytes,
    )
    if not ok_v:
        try:
            dest.unlink()
        except OSError:
            pass
        return False, msg_v
    if progress_cb:
        final_sz = dest.stat().st_size
        progress_cb(100, final_sz, expected_size or final_sz)
    return True, msg_v


def check_for_app_update(
    *,
    app_root: Path | None = None,
    current_version: str = APP_VERSION,
    target_exe: Path | None = None,
    timeout: float = 8.0,
    releases_api_url: str = GITHUB_RELEASES_API,
    exe_contents_api_url: str = GITHUB_EXE_CONTENTS_API,
    exe_commits_api_url: str = GITHUB_EXE_COMMITS_API,
    raw_updater_url: str = GITHUB_MAIN_RAW_UPDATER,
    atom_url: str = GITHUB_MAIN_ATOM_URL,
    raw_exe_url: str = GITHUB_MAIN_RAW_EXE,
) -> dict:
    """Check GitHub Releases and main-branch AI_Primer_Agent.exe for a newer build (zero-quota safe)."""
    now_iso = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    exe_p = Path(target_exe) if target_exe is not None else resolve_target_exe_path(app_root)
    local_sha = compute_git_blob_sha1(exe_p) if exe_p.is_file() else ""
    local_mtime = exe_p.stat().st_mtime if exe_p.is_file() else 0.0

    base = {
        "ok": True,
        "update_available": False,
        "source": "none",
        "current_version": str(current_version or APP_VERSION),
        "latest_version": str(current_version or APP_VERSION),
        "update_id": "",
        "download_url": "",
        "release_url": GITHUB_REPO_URL,
        "published_at": "",
        "summary": "AI Primer Agent is up to date.",
        "notes": "",
        "expected_size": 0,
        "expected_git_sha": "",
        "expected_sha256": "",
        "checked_at": now_iso,
        "error": "",
    }

    # 1. Preferred channel: GitHub Releases (if a Release with AI_Primer_Agent.exe exists)
    if releases_api_url:
        code, body, _u = _http_get_text(releases_api_url, timeout=timeout)
        if code == 200 and body.strip().startswith("{"):
            try:
                rel = json.loads(body)
                tag = str(rel.get("tag_name") or rel.get("name") or "").strip()
                assets = rel.get("assets") or []
                exe_asset = next(
                    (a for a in assets if str(a.get("name") or "").strip().lower() == "ai_primer_agent.exe"),
                    None,
                )
                if tag and exe_asset and exe_asset.get("browser_download_url"):
                    pub = str(rel.get("published_at") or "").strip()
                    dl_u = str(exe_asset["browser_download_url"]).strip()
                    exp_sz = int(exe_asset.get("size") or 0)
                    exp_256 = str(exe_asset.get("digest") or "").strip()
                    rel_url = str(rel.get("html_url") or GITHUB_RELEASES_WEB).strip()
                    rel_name = str(rel.get("name") or tag).strip()
                    rel_body = str(rel.get("body") or "").strip()
                    newer = is_newer_version(tag, current_version)
                    if (not newer) and parse_version(tag) == parse_version(current_version):
                        pub_ts = parse_iso_utc(pub)
                        if exp_sz > 0 and exe_p.is_file() and exe_p.stat().st_size != exp_sz and pub_ts > local_mtime + 60:
                            newer = True
                    return {
                        **base,
                        "update_available": bool(newer),
                        "source": "release",
                        "latest_version": tag.lstrip("vV") if tag else current_version,
                        "update_id": f"release:{tag}:{exp_sz}",
                        "download_url": dl_u,
                        "release_url": rel_url,
                        "published_at": pub,
                        "summary": (rel_name if newer else f"Up to date ({tag})"),
                        "notes": rel_body[:2000],
                        "expected_size": exp_sz,
                        "expected_sha256": exp_256,
                    }
            except Exception:
                pass

    # 2. Primary branch channel: main branch AI_Primer_Agent.exe (exact Git blob SHA-1 + commit timestamp + raw version)
    remote_git_sha = ""
    remote_size = 0
    dl_url = raw_exe_url
    commit_sha = ""
    commit_date = ""
    commit_msg = ""
    commit_url = GITHUB_REPO_URL
    remote_ver = ""
    any_http_ok = False
    last_err = ""

    if exe_contents_api_url:
        c_code, c_body, _u = _http_get_text(exe_contents_api_url, timeout=timeout)
        if c_code == 200 and c_body.strip().startswith("{"):
            any_http_ok = True
            try:
                cdoc = json.loads(c_body)
                remote_git_sha = str(cdoc.get("sha") or "").strip().lower()
                remote_size = int(cdoc.get("size") or 0)
                if cdoc.get("download_url"):
                    dl_url = str(cdoc["download_url"]).strip()
            except Exception as ex:
                last_err = str(ex)
        elif c_code not in (0, 403, 404, 429):
            last_err = f"GitHub API HTTP {c_code}"

    if exe_commits_api_url:
        cm_code, cm_body, _u = _http_get_text(exe_commits_api_url, timeout=timeout)
        if cm_code == 200 and cm_body.strip().startswith("["):
            any_http_ok = True
            try:
                arr = json.loads(cm_body)
                if arr and isinstance(arr[0], dict):
                    top = arr[0]
                    commit_sha = str(top.get("sha") or "").strip().lower()
                    cinfo = top.get("commit") or {}
                    commit_date = str((cinfo.get("committer") or cinfo.get("author") or {}).get("date") or "").strip()
                    commit_msg = str(cinfo.get("message") or "").strip()
                    commit_url = str(top.get("html_url") or GITHUB_REPO_URL).strip()
            except Exception:
                pass

    if raw_updater_url:
        r_code, r_body, _u = _http_get_text(raw_updater_url, timeout=timeout)
        if r_code == 200:
            any_http_ok = True
            remote_ver = _extract_version_from_source(r_body)

    if (not commit_date) and atom_url:
        a_code, a_body, _u = _http_get_text(atom_url, timeout=timeout)
        if a_code == 200 and "<entry>" in a_body:
            any_http_ok = True
            atom_info = _parse_github_atom_latest(a_body)
            commit_sha = commit_sha or atom_info.get("sha", "")
            commit_date = commit_date or atom_info.get("date", "")
            commit_msg = commit_msg or atom_info.get("title", "")
            commit_url = atom_info.get("url") or commit_url

    if not any_http_ok:
        return {
            **base,
            "ok": False,
            "summary": "Could not reach GitHub to check for updates.",
            "error": last_err or "Network unreachable or GitHub API unavailable.",
        }

    eff_remote_ver = remote_ver or current_version
    ver_newer = bool(remote_ver) and is_newer_version(remote_ver, current_version)
    commit_ts = parse_iso_utc(commit_date)
    same_blob = bool(local_sha and remote_git_sha and local_sha == remote_git_sha)

    if same_blob and not ver_newer:
        update_avail = False
    elif ver_newer:
        update_avail = True
    elif remote_git_sha and local_sha and remote_git_sha != local_sha:
        update_avail = bool(commit_ts > (local_mtime + 60.0)) if (commit_ts > 0 and local_mtime > 0) else False
    elif (not local_sha) and remote_git_sha and commit_ts > 0:
        update_avail = ver_newer
    else:
        update_avail = False

    short_sha = (commit_sha or remote_git_sha)[:7]
    latest_lbl = f"v{eff_remote_ver}" + (f" ({short_sha})" if short_sha and not ver_newer else "")
    headline = (commit_msg.splitlines()[0].strip() if commit_msg else "Latest build on GitHub main")
    uid = f"main:{remote_git_sha or commit_sha or eff_remote_ver}"
    return {
        **base,
        "update_available": bool(update_avail),
        "source": "main",
        "latest_version": latest_lbl.lstrip("v"),
        "update_id": uid,
        "download_url": dl_url,
        "release_url": commit_url or GITHUB_REPO_URL,
        "published_at": commit_date,
        "summary": (headline if update_avail else f"Up to date (v{current_version})"),
        "notes": commit_msg[:2000],
        "expected_size": remote_size,
        "expected_git_sha": remote_git_sha,
    }


def build_windows_update_script(
    old_pid: int,
    target_exe: str | Path,
    staged_exe: str | Path,
    staging_dir: str | Path,
    *,
    relaunch: bool = True,
) -> str:
    """Generate a strict ASCII PowerShell 5.1 handoff script that waits for exit, swaps EXE with rollback, and relaunches."""
    tgt = str(Path(target_exe).resolve()).replace("'", "''")
    stg = str(Path(staged_exe).resolve()).replace("'", "''")
    sdir = str(Path(staging_dir).resolve()).replace("'", "''")
    wdir = str(Path(target_exe).resolve().parent).replace("'", "''")
    relaunch_flag = "$true" if relaunch else "$false"
    return (
        "$ErrorActionPreference = 'Stop'\n"
        f"$old_pid = {int(old_pid)}\n"
        f"$target_exe = '{tgt}'\n"
        f"$staged_exe = '{stg}'\n"
        f"$staging_dir = '{sdir}'\n"
        f"$work_dir = '{wdir}'\n"
        "$backup_exe = \"$target_exe.bak\"\n"
        f"$do_relaunch = {relaunch_flag}\n\n"
        "for ($i = 0; $i -lt 75; $i++) {\n"
        "    if (-not (Get-Process -Id $old_pid -ErrorAction SilentlyContinue)) {\n"
        "        break\n"
        "    }\n"
        "    Start-Sleep -Milliseconds 400\n"
        "}\n\n"
        "$swapped = $false\n\n"
        "for ($try_i = 0; $try_i -lt 12; $try_i++) {\n"
        "    try {\n"
        "        if (Test-Path -LiteralPath $target_exe) {\n"
        "            Copy-Item -LiteralPath $target_exe -Destination $backup_exe -Force\n"
        "        }\n\n"
        "        Move-Item -LiteralPath $staged_exe -Destination $target_exe -Force\n"
        "        $swapped = $true\n"
        "        break\n"
        "    } catch {\n"
        "        Start-Sleep -Milliseconds 400\n"
        "    }\n"
        "}\n\n"
        "if (-not $swapped) {\n"
        "    if ((Test-Path -LiteralPath $backup_exe) -and (-not (Test-Path -LiteralPath $target_exe))) {\n"
        "        Copy-Item -LiteralPath $backup_exe -Destination $target_exe -Force -ErrorAction SilentlyContinue\n"
        "    }\n"
        "}\n\n"
        "if ($do_relaunch -and (Test-Path -LiteralPath $target_exe)) {\n"
        "    try {\n"
        "        Start-Process -FilePath $target_exe -ArgumentList '--post-upgrade' -WorkingDirectory $work_dir\n"
        "    } catch {\n"
        "    }\n"
        "}\n\n"
        "Remove-Item -LiteralPath $staging_dir -Recurse -Force -ErrorAction SilentlyContinue\n"
        "Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue\n"
    )


def apply_downloaded_upgrade(
    staged_exe: str | Path,
    target_exe: str | Path,
    *,
    is_frozen: bool | None = None,
    relaunch: bool = True,
) -> tuple[bool, str, bool]:
    """Apply a verified staged AI_Primer_Agent.exe.

    Returns (ok, message, requires_app_exit).
    - When frozen: launches detached PowerShell swap+relaunch script and returns requires_app_exit=True.
    - When running from Python source: replaces target_exe directly in-place and returns requires_app_exit=False.
    """
    stg = Path(staged_exe).resolve()
    tgt = Path(target_exe).resolve()
    frozen = _hp.is_frozen() if is_frozen is None else bool(is_frozen)
    if not stg.is_file():
        return False, "Staged update executable not found.", False

    if not frozen:
        bak = tgt.with_suffix(".exe.bak")
        try:
            if tgt.is_file():
                shutil.copy2(tgt, bak)
            shutil.move(str(stg), str(tgt))
            shutil.rmtree(stg.parent, ignore_errors=True)
            return True, f"Updated {tgt.name} in place (backup saved to {bak.name}).", False
        except Exception as ex:
            if bak.is_file() and not tgt.is_file():
                try:
                    shutil.copy2(bak, tgt)
                except Exception:
                    pass
            return False, f"Could not replace {tgt.name}: {ex}", False

    if not IS_WINDOWS:
        return False, "In-place .exe self-upgrade is supported on Windows.", False

    script_path = Path(tempfile.gettempdir()) / f"ai_primer_agent_upgrade_{os.getpid()}_{int(time.time())}.ps1"
    script_txt = build_windows_update_script(os.getpid(), tgt, stg, stg.parent, relaunch=relaunch)
    script_path.write_text(script_txt, encoding="ascii")
    ps_exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    ps_bin = str(ps_exe) if ps_exe.is_file() else "powershell.exe"
    try:
        with _hp.isolated_child_dll_dir():
            subprocess.Popen(
                [ps_bin, "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script_path)],
                cwd=str(tgt.parent),
                env=_hp.clean_subprocess_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0),
            )
        return True, "Applying upgrade and restarting AI Primer Agent...", True
    except Exception as ex:
        try:
            script_path.unlink()
        except OSError:
            pass
        return False, f"Could not launch upgrade helper: {ex}", False


def run_post_upgrade_refresh(app_root: Path | None = None, db_path: Path | None = None) -> dict:
    """Non-destructively refresh bundled Templates, Skills, SysAdmin & helper scripts after self-upgrade."""
    root = Path(app_root).resolve() if app_root is not None else _hp.get_install_root()
    notes: list[str] = []
    try:
        import hub_setup_ui as hsu
        hsu.stage_core_suite_files(root, lambda m: notes.append(str(m)))
        lnk_u = _hp.ensure_app_launch_shortcut(root)
        if lnk_u is not None:
            notes.append(f"Refreshed copyable shortcut: {lnk_u.name}")
    except Exception as ex:
        notes.append(f"Refresh note: {ex}")
    try:
        import hub_db as hdb
        hdb.set_kv("app_update_skipped_id", "", db_path=db_path)
        hdb.set_kv("app_update_last_upgraded_version", APP_VERSION, db_path=db_path)
    except Exception:
        pass
    bak = root / "AI_Primer_Agent.exe.bak"
    if bak.is_file():
        try:
            bak.unlink()
        except OSError:
            pass
    return {"ok": True, "version": APP_VERSION, "notes": notes}


class AppUpdateDialog(tk.Toplevel):
    """Centered modal dialog displaying available GitHub update details with live blue download progress."""

    def __init__(
        self,
        parent: tk.Misc,
        update_info: dict,
        *,
        app_root: Path | None = None,
        on_skip: Callable[[str], None] | None = None,
        on_trigger_exit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._info = dict(update_info or {})
        self._app_root = Path(app_root).resolve() if app_root is not None else _hp.get_app_root()
        self._on_skip = on_skip
        self._on_trigger_exit = on_trigger_exit
        self._cancel_ev = threading.Event()
        self._q: queue.Queue[tuple[str, object]] = queue.Queue()
        self._busy = False
        self._poll_job: str | None = None

        self.title("AI Primer Agent — Software Update")
        self.configure(bg="#f2f2f2")
        self.transient(parent)
        self.grab_set()
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)

        try:
            import hub_setup_ui as _hsu
            pb_style = _hsu._configure_blue_progressbar_style(self)
        except Exception:
            pb_style = "Horizontal.TProgressbar"

        hdr = tk.Frame(self, bg="#e6e6e6", bd=1, relief="groove", padx=12, pady=8)
        hdr.pack(fill="x", padx=10, pady=(10, 6))
        avail = bool(self._info.get("update_available"))
        tk.Label(
            hdr,
            text=("Update Available for AI Primer Agent" if avail else "AI Primer Agent Is Up to Date"),
            bg="#e6e6e6", fg=("#1d4ed8" if avail else "#1e7a46"),
            font=("Segoe UI", 11, "bold"), anchor="w",
        ).pack(fill="x")
        cur_v = str(self._info.get("current_version") or APP_VERSION)
        lat_v = str(self._info.get("latest_version") or cur_v)
        pub_s = str(self._info.get("published_at") or "").replace("T", " ").rstrip("Z")
        sub_txt = f"Installed: v{cur_v}   |   GitHub Latest: v{lat_v}" + (f"   ({pub_s} UTC)" if pub_s else "")
        tk.Label(hdr, text=sub_txt, bg="#e6e6e6", fg="#1f2937", font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(2, 0))

        body = tk.Frame(self, bg="#f2f2f2", padx=10)
        body.pack(fill="both", expand=True)
        tk.Label(
            body, text=f"Source: {GITHUB_REPO_URL}", bg="#f2f2f2", fg="#374151",
            font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", pady=(0, 4))

        notes_box = scrolledtext.ScrolledText(
            body, height=7, width=66, bg="#ffffff", fg="#000000",
            font=("Segoe UI", 9), wrap="word", relief="sunken", bd=1,
        )
        notes_txt = (
            str(self._info.get("notes") or "").strip()
            or str(self._info.get("summary") or "Latest version from GitHub.")
        )
        notes_box.insert("1.0", notes_txt)
        notes_box.configure(state="disabled")
        notes_box.pack(fill="both", expand=True, pady=(0, 6))

        tk.Label(
            body,
            text="Safe Upgrade: Your Projects, Data\\hub.db, Data\\vault.dpapi, LocalLLM models, and Software folder will NOT be touched.",
            bg="#f2f2f2", fg="#1e7a46", font=("Segoe UI", 8, "bold"), anchor="w", wraplength=540, justify="left",
        ).pack(fill="x", pady=(0, 6))

        self.progress = ttk.Progressbar(body, mode="determinate", maximum=100, style=pb_style)
        self.progress.pack(fill="x", pady=(0, 3))
        self.status_var = tk.StringVar(
            value=("Click 'Upgrade & Restart' to download and install the latest version." if avail else "You are already running the latest version.")
        )
        tk.Label(body, textvariable=self.status_var, bg="#f2f2f2", fg="#1f2937", font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(0, 8))

        btns = tk.Frame(self, bg="#f2f2f2")
        btns.pack(fill="x", padx=10, pady=(0, 10))
        self.upgrade_btn = tk.Button(
            btns,
            text=("Upgrade & Restart" if _hp.is_frozen() else "Download Latest EXE"),
            command=self._start_upgrade,
            state=("normal" if avail and self._info.get("download_url") else "disabled"),
            font=("Segoe UI", 9, "bold"), relief="raised", bd=1, cursor=("hand2" if avail else "arrow"),
            bg=("#e6e6e6" if avail else "#f4f4f4"), fg=("#000000" if avail else "#888888"),
            activebackground="#d6d6d6", padx=12, pady=4,
        )
        self.upgrade_btn.pack(side="left", padx=(0, 6))
        tk.Button(
            btns, text="View on GitHub",
            command=lambda: webbrowser.open(str(self._info.get("release_url") or GITHUB_REPO_URL)),
            font=("Segoe UI", 9, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", padx=10, pady=4,
        ).pack(side="left", padx=(0, 6))
        if avail and self._info.get("update_id"):
            tk.Button(
                btns, text="Skip This Update", command=self._skip_update,
                font=("Segoe UI", 9), relief="raised", bd=1, cursor="hand2",
                bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", padx=10, pady=4,
            ).pack(side="left")
        self.cancel_btn = tk.Button(
            btns, text=("Later" if avail else "Close"), command=self._on_cancel,
            font=("Segoe UI", 9, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", padx=12, pady=4,
        )
        self.cancel_btn.pack(side="right")

        self.bind("<Escape>", lambda _e: self._on_cancel())
        try:
            import hub_chat_ui as _hcui
            _hcui.center_window_over(self, parent)
        except Exception:
            self.update_idletasks()
        self._poll_job = self.after(80, self._poll)

    def _skip_update(self) -> None:
        if self._busy:
            return
        uid = str(self._info.get("update_id") or "").strip()
        if uid and callable(self._on_skip):
            self._on_skip(uid)
        self._close_clean()

    def _start_upgrade(self) -> None:
        if self._busy:
            return
        dl_url = str(self._info.get("download_url") or "").strip()
        if not dl_url:
            return
        self._busy = True
        self._cancel_ev.clear()
        self.upgrade_btn.configure(state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
        self.cancel_btn.configure(text="Cancel")
        self.progress.configure(value=2)
        self.status_var.set("Downloading latest AI_Primer_Agent.exe from GitHub...")
        exp_sz = int(self._info.get("expected_size") or 0)
        exp_git = str(self._info.get("expected_git_sha") or "")
        exp_256 = str(self._info.get("expected_sha256") or "")
        tgt_exe = resolve_target_exe_path(self._app_root)

        def _worker() -> None:
            stg_dir = Path(tempfile.mkdtemp(prefix="ai_primer_agent_upd_"))
            stg_exe = stg_dir / "AI_Primer_Agent.exe.new"

            def _prog(pct: int, done_b: int, tot_b: int) -> None:
                self._q.put(("prog", (pct, done_b, tot_b)))

            ok_dl, msg_dl = download_update_exe(
                dl_url, stg_exe,
                expected_size=exp_sz, expected_git_sha=exp_git, expected_sha256=exp_256,
                progress_cb=_prog, cancel_event=self._cancel_ev,
            )
            if not ok_dl:
                shutil.rmtree(stg_dir, ignore_errors=True)
                self._q.put(("done", (False, msg_dl, False)))
                return
            self._q.put(("status", f"{msg_dl} — preparing atomic upgrade..."))
            ok_ap, msg_ap, need_exit = apply_downloaded_upgrade(stg_exe, tgt_exe)
            self._q.put(("done", (ok_ap, msg_ap, need_exit)))

        threading.Thread(target=_worker, daemon=True).start()

    def _poll(self) -> None:
        self._poll_job = None
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, payload = self._q.get_nowait()
                if kind == "prog":
                    pct, done_b, tot_b = payload  # type: ignore[misc]
                    self.progress.configure(value=max(2, int(pct)))
                    mb_d = done_b / 1048576.0
                    if tot_b > 0:
                        self.status_var.set(f"Downloading AI_Primer_Agent.exe... {pct}% ({mb_d:.1f} / {tot_b / 1048576.0:.1f} MB)")
                    else:
                        self.status_var.set(f"Downloading AI_Primer_Agent.exe... {mb_d:.1f} MB")
                elif kind == "status":
                    self.status_var.set(str(payload))
                elif kind == "done":
                    ok, msg, need_exit = payload  # type: ignore[misc]
                    self._busy = False
                    self.status_var.set(str(msg))
                    if ok:
                        self.progress.configure(value=100)
                        if need_exit and callable(self._on_trigger_exit):
                            self._close_clean()
                            self.master.after(120, self._on_trigger_exit)
                            return
                        self.cancel_btn.configure(text="Close")
                    else:
                        self.progress.configure(value=0)
                        self.upgrade_btn.configure(state="normal", bg="#e6e6e6", fg="#000000", relief="raised", cursor="hand2")
                        self.cancel_btn.configure(text="Close")
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._poll_job = self.after(80, self._poll)

    def _on_cancel(self) -> None:
        if self._busy:
            self._cancel_ev.set()
            self.status_var.set("Cancelling download...")
            return
        self._close_clean()

    def _close_clean(self) -> None:
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except Exception:
                pass
            self._poll_job = None
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass
