"""GitHub Repository Management, Pre-Push Secret/Size Auditing & GitHub Desktop Sync for AI Primer Agent.

Pure stdlib wrapper around portable/system Git, portable GitHub CLI (Software\\GitHubCLI\\bin\\gh.exe),
and GitHub Desktop. Enables managing AI Primer Agent and any other user project cleanly via GitHub.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import hub_paths as _hp

IS_WINDOWS = sys.platform == "win32"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_FORBIDDEN_FILENAMES = {
    "vault.dpapi",
    "secrets.json",
    "sessions.db",
    "hub.db",
    ".env",
    ".env.local",
    ".env.production",
    "id_rsa",
    "id_ed25519",
    "id_ed25519_ops",
    "gemini_ide_tools.txt",
    "inventory.md",
}
_FORBIDDEN_SUFFIXES = (".dpapi", ".pem", ".key", ".pfx", ".p12", ".kdbx", ".gguf", ".gguf.part", ".bak")
_TEXT_SCAN_SUFFIXES = {
    ".py", ".ps1", ".bat", ".cmd", ".sh", ".md", ".txt", ".json", ".toml", ".yml", ".yaml",
    ".ini", ".conf", ".cfg", ".js", ".cjs", ".mjs", ".ts", ".php", ".html", ".css", ".sql", ".xml",
}
_SECRET_RE = re.compile(
    r"(?:"
    r"sk-[A-Za-z0-9_-]{20,}"
    r"|AIza[0-9A-Za-z_-]{25,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{22,}"
    r"|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r"|(?i:\bBearer\s+[A-Za-z0-9._-]{20,})"
    r")"
)
_SYNTHETIC_MARKER_RE = re.compile(
    r"(?i)(?:test|dummy|fake|mock|example|sample|placeholder|changeme|redacted|your[_-]?api[_-]?key|supersecret|hiddenpassword|xxxxx|000000|sk-live-secret1234|tok_super_secret_1234)"
)

_ALLOWED_ROOT_EXES = frozenset({
    "ai_primer_agent.exe",
})

SYNC_EXCLUDE_TOP_DIRS = {
    ".git", ".cline", ".vscode", "archive", "backups", "cline", "data", "history",
    "localllm", "logs", "node_modules", "releases", "software", "__pycache__",
}
SYNC_EXCLUDE_ANY_DIRS = {
    ".git", "__pycache__", "node_modules", "__archive", "archive", "logs", "history", "backups", "tmp", "cline_session",
}
SYNC_EXCLUDE_SUFFIXES = (
    ".exe", ".msi", ".7z", ".zip", ".lnk", ".dpapi", ".db", ".db-wal", ".db-shm",
    ".bak", ".pyc", ".pyo", ".log", ".gguf", ".gguf.part", ".pem", ".key", ".pfx",
)
SYNC_EXCLUDE_FILENAMES = {
    ".suite_root.txt", ".portable_install", "hub.db", "vault.dpapi",
    "secrets.json", "sessions.db", "gemini_ide_tools.txt", "inventory.md",
}

DEFAULT_GITIGNORE = """# AI Primer Agent — Runtime, Secrets & Large Binaries (NEVER commit to GitHub)
Data/
Software/
Cline/
LocalLLM/
Logs/
History/
**/cline_session/
Backups/
Archive/
Releases/
.cline/
.suite_root.txt
.portable_install

# Compiled executables & installers (except the single portable root AI_Primer_Agent.exe)
*.exe
!AI_Primer_Agent.exe
*.msi
*.7z
*.zip
*.gguf
*.gguf.part

# Secrets, credentials & local databases
*.dpapi
*.db
*.db-wal
*.db-shm
*.bak
*.pem
*.key
*.pfx
*.p12
.env
.env.*
secrets.json
sessions.db
SysAdmin/inventory.md
Scripts/Gemini_IDE_Tools.txt
Enhancements *.txt
Issues*.*
issues*.*

# Python / Node / OS artifacts
__pycache__/
*.py[cod]
node_modules/
.DS_Store
Thumbs.db
desktop.ini
"""

DEFAULT_GITATTRIBUTES = """* text=auto eol=lf
*.ps1 text eol=crlf
*.bat text eol=crlf
*.cmd text eol=crlf
*.sh text eol=lf
*.png binary
*.ico binary
*.pdf binary
*.exe binary
"""


def find_git_exe(app_root: Path | None = None) -> str:
    root = Path(app_root) if app_root else _hp.get_app_root()
    for rel in (r"Software\Git\cmd\git.exe", r"Software\Git\bin\git.exe", r"Git\cmd\git.exe"):
        cand = root / rel
        if cand.is_file():
            return str(cand)
    return shutil.which("git") or ""


def find_gh_exe(app_root: Path | None = None) -> str:
    root = Path(app_root) if app_root else _hp.get_app_root()
    for rel in (r"Software\GitHubCLI\bin\gh.exe", r"GitHubCLI\bin\gh.exe"):
        cand = root / rel
        if cand.is_file():
            return str(cand)
    return shutil.which("gh") or ""


def find_github_desktop_exe() -> str:
    if not IS_WINDOWS:
        return ""
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "GitHubDesktop"
    direct = base / "GitHubDesktop.exe"
    if direct.is_file():
        return str(direct)
    if base.is_dir():
        for cand in sorted(base.glob("app-*/GitHubDesktop.exe"), reverse=True):
            if cand.is_file():
                return str(cand)
    for pf_env in ("ProgramFiles", "ProgramFiles(x86)"):
        pf = os.environ.get(pf_env, "")
        if pf:
            cand = Path(pf) / "GitHub Desktop" / "GitHubDesktop.exe"
            if cand.is_file():
                return str(cand)
    return ""


def _run_tool(cmd: list[str], cwd: Path | None = None, timeout: float = 15.0) -> tuple[int, str, str]:
    try:
        res = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_NO_WIN,
        )
        return int(res.returncode), (res.stdout or "").strip(), (res.stderr or "").strip()
    except Exception as ex:
        return -1, "", str(ex)


def detect_git_and_github_tools(app_root: Path | None = None) -> dict[str, Any]:
    """Detect available portable/system Git, GitHub CLI (gh), and GitHub Desktop."""
    git_exe = find_git_exe(app_root)
    gh_exe = find_gh_exe(app_root)
    ghd_exe = find_github_desktop_exe()
    gh_auth = False
    gh_user = ""
    if gh_exe:
        rc, out, err = _run_tool([gh_exe, "auth", "status"], timeout=6.0)
        if rc == 0:
            gh_auth = True
            m = re.search(r"Logged in to [^\s]+ account\s+([^\s(]+)", out + "\n" + err)
            if m:
                gh_user = m.group(1)
    return {
        "git_path": git_exe,
        "gh_path": gh_exe,
        "github_desktop_path": ghd_exe,
        "gh_authenticated": gh_auth,
        "gh_user": gh_user,
    }


def get_repo_status(repo_dir: str | Path, app_root: Path | None = None) -> dict[str, Any]:
    """Return structured Git status (branch, remote origin URL, modified/untracked counts) for repo_dir."""
    p = Path(repo_dir) if repo_dir else Path()
    if not repo_dir or not p.is_dir():
        return {
            "is_git_repo": False, "branch": "", "remote_url": "",
            "modified_count": 0, "untracked_count": 0, "summary": "Folder not found",
        }
    if not (p / ".git").exists():
        return {
            "is_git_repo": False, "branch": "", "remote_url": "",
            "modified_count": 0, "untracked_count": 0, "summary": "Not a Git repo yet",
        }
    git_exe = find_git_exe(app_root)
    if not git_exe:
        return {
            "is_git_repo": True, "branch": "", "remote_url": "",
            "modified_count": 0, "untracked_count": 0, "summary": "Git executable not found",
        }
    _rc_b, branch, _ = _run_tool([git_exe, "rev-parse", "--abbrev-ref", "HEAD"], cwd=p)
    if not branch or branch == "HEAD":
        _rc_s, sym, _ = _run_tool([git_exe, "symbolic-ref", "--short", "HEAD"], cwd=p)
        branch = sym or "main"
    _rc_r, remote_url, _ = _run_tool([git_exe, "remote", "get-url", "origin"], cwd=p)
    _rc_st, st_out, _ = _run_tool([git_exe, "status", "--porcelain"], cwd=p)
    mod_cnt, unt_cnt = 0, 0
    for line in st_out.splitlines():
        if not line.strip():
            continue
        if line.startswith("??"):
            unt_cnt += 1
        else:
            mod_cnt += 1
    tot = mod_cnt + unt_cnt
    summary = f"Git: {branch} · {'clean' if tot == 0 else f'{tot} pending change(s)'}"
    return {
        "is_git_repo": True,
        "branch": branch,
        "remote_url": remote_url,
        "modified_count": mod_cnt,
        "untracked_count": unt_cnt,
        "summary": summary,
    }


def scan_for_secrets_and_large_files(
    target_dir: str | Path,
    *,
    max_mb: float = 50.0,
) -> dict[str, Any]:
    """Audit a GitHub staging/repo folder for real secrets, forbidden files, or oversized blobs (>max_mb)."""
    root = Path(target_dir)
    if not root.is_dir():
        return {"ok": False, "secret_findings": [], "large_files": [], "files_scanned": 0, "summary": f"Directory not found: {root}"}
    max_bytes = int(max_mb * 1024 * 1024)
    secrets: list[dict[str, Any]] = []
    large: list[dict[str, Any]] = []
    scanned = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if d not in (".git", "node_modules", "__pycache__")
            and not _is_dir_link(Path(dirpath) / d)
        ]
        for fn in filenames:
            fp = Path(dirpath) / fn
            rel = str(fp.relative_to(root)).replace("\\", "/")
            scanned += 1
            low_name = fn.lower()
            try:
                sz = fp.stat().st_size
            except OSError:
                continue
            if sz > max_bytes:
                large.append({"path": rel, "size_mb": round(sz / (1024 * 1024), 2)})
            if low_name in _FORBIDDEN_FILENAMES or low_name.endswith(_FORBIDDEN_SUFFIXES):
                secrets.append({"path": rel, "kind": "forbidden_file", "detail": f"Blocked sensitive/runtime file: {fn}"})
                continue
            if fp.suffix.lower() in _TEXT_SCAN_SUFFIXES and sz <= 2 * 1024 * 1024:
                try:
                    txt = fp.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue
                for m in _SECRET_RE.finditer(txt):
                    val = m.group(0)
                    if not val.startswith("-----BEGIN ") and _SYNTHETIC_MARKER_RE.search(val):
                        continue
                    ln = txt.count("\n", 0, m.start()) + 1
                    kind = "private_key" if val.startswith("-----BEGIN ") else "secret_token"
                    secrets.append({"path": rel, "line": ln, "kind": kind, "detail": f"Possible {kind} at line {ln}"})
                    break

    ok = (len(secrets) == 0) and (len(large) == 0)
    if ok:
        summary = f"Audit PASS: {scanned} files scanned, 0 secrets, 0 files >{int(max_mb)} MB."
    else:
        summary = f"Audit BLOCKED: {len(secrets)} secret/forbidden finding(s), {len(large)} oversized file(s) (>{int(max_mb)} MB)."
    return {
        "ok": ok,
        "secret_findings": secrets,
        "large_files": large,
        "files_scanned": scanned,
        "summary": summary,
    }


def init_or_configure_git_repo(
    repo_dir: str | Path,
    *,
    remote_url: str = "",
    default_branch: str = "main",
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Ensure repo_dir is a valid Git repository with .gitignore, .gitattributes, and optional origin remote."""
    p = Path(repo_dir)
    p.mkdir(parents=True, exist_ok=True)
    gi = p / ".gitignore"
    if not gi.is_file():
        gi.write_text(DEFAULT_GITIGNORE, encoding="utf-8")
    else:
        cur_gi = gi.read_text(encoding="utf-8", errors="ignore")
        if ("Releases/*\n" in cur_gi) or ("!Releases/AI_Primer_Agent.exe" in cur_gi) or ("!Releases/AI_Primer_Agent_Setup.exe" in cur_gi):
            gi.write_text(DEFAULT_GITIGNORE, encoding="utf-8")
    ga = p / ".gitattributes"
    if not ga.is_file():
        ga.write_text(DEFAULT_GITATTRIBUTES, encoding="utf-8")
    else:
        cur_ga = ga.read_text(encoding="utf-8", errors="ignore")
        if "*.exe binary" not in cur_ga:
            ga.write_text(DEFAULT_GITATTRIBUTES, encoding="utf-8")

    git_exe = find_git_exe(app_root)
    if not git_exe:
        return {"ok": False, "summary": "Git executable not found.", "repo_status": get_repo_status(p, app_root)}

    if not (p / ".git").exists():
        rc, _out, err = _run_tool([git_exe, "init", "-b", default_branch], cwd=p)
        if rc != 0:
            rc2, _out2, err2 = _run_tool([git_exe, "init"], cwd=p)
            if rc2 != 0:
                return {"ok": False, "summary": f"git init failed: {err or err2}"}

    clean_remote = (remote_url or "").strip()
    if clean_remote:
        if not clean_remote.endswith(".git") and clean_remote.startswith("https://github.com/"):
            clean_remote = clean_remote.rstrip("/") + ".git"
        rc_g, cur_r, _ = _run_tool([git_exe, "remote", "get-url", "origin"], cwd=p)
        if rc_g == 0 and cur_r:
            if cur_r.rstrip("/") != clean_remote.rstrip("/"):
                _run_tool([git_exe, "remote", "set-url", "origin", clean_remote], cwd=p)
        else:
            _run_tool([git_exe, "remote", "add", "origin", clean_remote], cwd=p)

    st = get_repo_status(p, app_root)
    return {"ok": True, "summary": f"Git repository ready ({st['summary']})", "repo_status": st}


def _is_dir_link(p: Path) -> bool:
    try:
        if p.is_symlink():
            return True
    except OSError:
        pass
    is_junc = getattr(os.path, "isjunction", None)
    if callable(is_junc):
        try:
            if is_junc(str(p)):
                return True
        except OSError:
            pass
    if IS_WINDOWS:
        try:
            return bool(getattr(os.lstat(str(p)), "st_file_attributes", 0) & 0x0400)
        except OSError:
            return False
    return False


def _should_copy_to_github(rel_parts: tuple[str, ...], filename: str) -> bool:
    if not rel_parts:
        return False
    low_parts = [p.lower() for p in rel_parts]
    low_fn = filename.lower()
    if low_parts[0] in SYNC_EXCLUDE_TOP_DIRS:
        return False
    if any(p in SYNC_EXCLUDE_ANY_DIRS for p in low_parts[:-1]):
        return False
    if len(low_parts) == 1 and low_fn in _ALLOWED_ROOT_EXES:
        return True
    if low_fn in SYNC_EXCLUDE_FILENAMES or low_fn.endswith(SYNC_EXCLUDE_SUFFIXES):
        return False
    if low_fn.startswith("enhancements ") and low_fn.endswith(".txt"):
        return False
    if low_fn.startswith("issues") and "." in low_fn:
        return False
    if low_fn.endswith(".project_link.json"):
        return False
    if low_fn.startswith("ai_agent_assistant"):
        return False
    if low_parts[0] == "projects" and len(low_parts) >= 2:
        if low_parts[1] != "ai primer agent":
            return False
    return True


def sync_workspace_to_github_folder(
    source_dir: str | Path,
    github_dir: str | Path,
    *,
    remote_url: str = "",
    app_root: Path | None = None,
    require_existing_dest: bool = False,
) -> dict[str, Any]:
    """Mirror clean public-safe source, skills, templates, scripts & docs into github_dir while preserving .git/."""
    src = Path(source_dir).resolve()
    dst = Path(github_dir).resolve()
    if not src.is_dir():
        return {"ok": False, "summary": f"Source folder not found: {src}"}
    if require_existing_dest and not dst.is_dir():
        return {"ok": False, "summary": f"GitHub Folder does not exist: {dst}"}
    if src == dst:
        return {"ok": False, "summary": "Source and GitHub folders are identical — use git directly."}

    init_res = init_or_configure_git_repo(dst, remote_url=remote_url, app_root=app_root)
    desired_rels: set[str] = {".gitignore", ".gitattributes"}
    copied = 0
    for dirpath, dirnames, filenames in os.walk(src):
        cur_p = Path(dirpath)
        rel_dir = () if cur_p == src else cur_p.relative_to(src).parts
        if rel_dir and rel_dir[0].lower() in SYNC_EXCLUDE_TOP_DIRS:
            dirnames[:] = []
            continue
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in SYNC_EXCLUDE_ANY_DIRS
            and (not (not rel_dir and d.lower() in SYNC_EXCLUDE_TOP_DIRS))
            and (not _is_dir_link(cur_p / d))
        ]
        for fn in filenames:
            rel_parts = rel_dir + (fn,)
            if not _should_copy_to_github(rel_parts, fn):
                continue
            src_f = cur_p / fn
            dst_f = dst.joinpath(*rel_parts)
            rel_key = "/".join(rel_parts)
            desired_rels.add(rel_key)
            dst_f.parent.mkdir(parents=True, exist_ok=True)
            need_copy = (not dst_f.exists())
            if not need_copy:
                try:
                    s_st, d_st = src_f.stat(), dst_f.stat()
                    if s_st.st_size != d_st.st_size or int(s_st.st_mtime) > int(d_st.st_mtime):
                        need_copy = True
                except OSError:
                    need_copy = True
            if need_copy:
                shutil.copy2(src_f, dst_f)
                copied += 1

    dst_resolved = dst.resolve()
    removed = 0
    empty_dirs: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(dst, topdown=True, followlinks=False):
        cur_p = Path(dirpath)
        rel_dir = () if cur_p == dst else cur_p.relative_to(dst).parts
        if rel_dir and rel_dir[0].lower() == ".git":
            dirnames[:] = []
            continue
        # CRITICAL: Never traverse into NTFS junctions or symlinks inside dst; remove stray links safely without touching targets
        safe_dirs: list[str] = []
        for d in dirnames:
            if not rel_dir and d.lower() == ".git":
                continue
            cand_d = cur_p / d
            if _is_dir_link(cand_d):
                try:
                    os.rmdir(str(cand_d)) if (IS_WINDOWS and not cand_d.is_symlink()) else cand_d.unlink()
                except OSError:
                    pass
                continue
            try:
                if not cand_d.resolve().is_relative_to(dst_resolved):
                    continue
            except OSError:
                continue
            safe_dirs.append(d)
        dirnames[:] = safe_dirs
        try:
            if not cur_p.resolve().is_relative_to(dst_resolved):
                dirnames[:] = []
                continue
        except OSError:
            dirnames[:] = []
            continue
        for fn in filenames:
            rel_key = "/".join(rel_dir + (fn,))
            if rel_key not in desired_rels:
                fp = cur_p / fn
                try:
                    if fp.parent.resolve().is_relative_to(dst_resolved):
                        fp.unlink()
                        removed += 1
                except OSError:
                    pass
        if rel_dir:
            empty_dirs.append(cur_p)

    for cand_empty in sorted(empty_dirs, key=lambda p: len(p.parts), reverse=True):
        try:
            if cand_empty.is_dir() and (not _is_dir_link(cand_empty)) and cand_empty.resolve().is_relative_to(dst_resolved):
                if not any(cand_empty.iterdir()):
                    cand_empty.rmdir()
        except OSError:
            pass

    audit = scan_for_secrets_and_large_files(dst)
    repo_status = get_repo_status(dst, app_root)
    ok = bool(init_res.get("ok", True)) and bool(audit["ok"])
    summary = (
        f"Synced {copied} file(s) ({removed} pruned) to {dst.name}. "
        f"{audit['summary']} ({repo_status['summary']})"
    )
    return {
        "ok": ok,
        "copied_files": copied,
        "removed_files": removed,
        "audit": audit,
        "repo_status": repo_status,
        "summary": summary,
    }


def open_in_github_desktop(repo_dir: str | Path) -> tuple[bool, str]:
    """Open repo_dir in GitHub Desktop (falling back to File Explorer if not installed)."""
    p = Path(repo_dir)
    if not p.is_dir():
        return False, f"GitHub folder does not exist yet: {p}"
    ghd = find_github_desktop_exe()
    if ghd:
        try:
            subprocess.Popen([ghd, str(p)], close_fds=True)
            return True, f"Opened {p} in GitHub Desktop."
        except Exception as ex:
            return False, f"Failed to launch GitHub Desktop: {ex}"
    if IS_WINDOWS:
        try:
            os.startfile(str(p))  # type: ignore[attr-defined]
            return True, f"GitHub Desktop not found — opened {p} in Explorer."
        except Exception as ex:
            return False, str(ex)
    return False, "GitHub Desktop not found."

