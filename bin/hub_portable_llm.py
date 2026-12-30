"""Portable-only local LLM server (llama.cpp llama-server) + DuckDuckGo MCP manager.

Strictly self-contained under <Target>\\LocalLLM\\ with zero pip dependencies
required by the Hub itself, zero admin privileges, and zero system-wide installs.
"""

from __future__ import annotations

import concurrent.futures
import ctypes
import http.server
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import hub_paths as _hp

_IDE_ROOT = _hp.get_app_root()
_SYSADMIN_BIN = _hp.get_sysadmin_bin_dir()
if str(_SYSADMIN_BIN) not in sys.path:
    sys.path.insert(0, str(_SYSADMIN_BIN))
import sysadmin_installer as si  # noqa: E402

IS_WINDOWS = platform.system() == "Windows"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
_UA = {"User-Agent": "Ai-Agent-Assistant/2.0"}

PORTABLE_LLM_DIRNAME = "LocalLLM"
DEFAULT_PORT = 11438
DEFAULT_CTX_SIZE = 32768
HEADROOM_FACTOR = 1.20


def _m(
    mid: str, name: str, alias: str, tier: str, params: str,
    size_gb: float, min_ram_gb: float, ctx: int, repo: str, fname: str, notes: str,
) -> dict:
    return {
        "id": mid, "name": name, "alias": alias, "tier": tier, "params": params,
        "size_gb": size_gb, "min_ram_gb": min_ram_gb, "ctx_default": ctx,
        "repo": repo, "filename": fname,
        "url": f"https://huggingface.co/{repo}/resolve/main/{fname}",
        "notes": notes,
    }


# Verified single-file Hugging Face GGUF models suitable for Cline tool-calling (--jinja)
MODEL_CATALOG: list[dict] = [
    _m("qwen2.5-coder-1.5b-q4", "Qwen2.5-Coder 1.5B Instruct (Q4_K_M)", "qwen2.5-coder-1.5b",
       "Ultra-Lite", "1.5B", 1.04, 4.0, 16384, "Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF",
       "qwen2.5-coder-1.5b-instruct-q4_k_m.gguf", "Fastest CPU/low-RAM option for quick Q&A and small edits."),
    _m("qwen2.5-coder-3b-q4", "Qwen2.5-Coder 3B Instruct (Q4_K_M)", "qwen2.5-coder-3b",
       "Lite", "3B", 1.96, 6.0, 24576, "Qwen/Qwen2.5-Coder-3B-Instruct-GGUF",
       "qwen2.5-coder-3b-instruct-q4_k_m.gguf", "Compact coding model for 4 GB VRAM or 8 GB RAM laptops."),
    _m("qwen3-4b-q4", "Qwen3 4B (Q4_K_M, Thinking + Tools)", "qwen3-4b",
       "Lite", "4B", 2.33, 6.0, 32768, "unsloth/Qwen3-4B-GGUF",
       "Qwen3-4B-Q4_K_M.gguf", "Strong small reasoning & tool-calling model for 4-6 GB VRAM."),
    _m("qwen2.5-coder-7b-q4", "Qwen2.5-Coder 7B Instruct (Q4_K_M)", "qwen2.5-coder-7b",
       "Recommended", "7B", 4.36, 8.0, 32768, "bartowski/Qwen2.5-Coder-7B-Instruct-GGUF",
       "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf", "Balanced coding & SysAdmin default for 6-8 GB VRAM or 16 GB RAM."),
    _m("qwen3-8b-q4", "Qwen3 8B (Q4_K_M, Thinking + Tools)", "qwen3-8b",
       "Recommended", "8B", 4.68, 10.0, 32768, "unsloth/Qwen3-8B-GGUF",
       "Qwen3-8B-Q4_K_M.gguf", "Strong Cline agentic tool-calling & DuckDuckGo research for 8 GB VRAM."),
    _m("qwen2.5-coder-14b-q4", "Qwen2.5-Coder 14B Instruct (Q4_K_M)", "qwen2.5-coder-14b",
       "Pro Coding", "14B", 8.37, 16.0, 32768, "Qwen/Qwen2.5-Coder-14B-Instruct-GGUF",
       "qwen2.5-coder-14b-instruct-q4_k_m.gguf", "High-accuracy multi-file coding for 12-16 GB VRAM or 24 GB+ RAM."),
    _m("qwen3-14b-q4", "Qwen3 14B (Q4_K_M, Thinking + Tools)", "qwen3-14b",
       "Pro Coding", "14B", 8.38, 16.0, 32768, "unsloth/Qwen3-14B-GGUF",
       "Qwen3-14B-Q4_K_M.gguf", "Top mid-size reasoning & MCP web-search agent for 12-16 GB VRAM."),
    _m("qwen3-30b-a3b-q4", "Qwen3 30B-A3B MoE (Q4_K_M, Fast 3B Active)", "qwen3-30b-a3b",
       "Workstation", "30B MoE", 17.28, 24.0, 32768, "unsloth/Qwen3-30B-A3B-GGUF",
       "Qwen3-30B-A3B-Q4_K_M.gguf", "Fast Mixture-of-Experts model for 24 GB VRAM or 32 GB+ RAM workstations."),
    _m("qwen2.5-coder-32b-q4", "Qwen2.5-Coder 32B Instruct (Q4_K_M)", "qwen2.5-coder-32b",
       "Workstation", "32B", 18.49, 28.0, 32768, "bartowski/Qwen2.5-Coder-32B-Instruct-GGUF",
       "Qwen2.5-Coder-32B-Instruct-Q4_K_M.gguf", "Flagship local coding model for 24 GB VRAM or 32-64 GB RAM machines."),
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_llm_path_override_file(portable_root: Path) -> Path:
    return Path(portable_root) / "Data" / "local_llm_path.txt"


def _resolve_local_llm_in_root(root: Path) -> Path | None:
    """Check one root directory for Data\\local_llm_path.txt, LocalLLM\\ dir/junction, or LocalLLM*.lnk shortcut."""
    ptr = local_llm_path_override_file(root)
    if ptr.is_file():
        try:
            raw = ptr.read_text(encoding="utf-8", errors="ignore").strip().strip('"').strip("'")
            if raw:
                cand = Path(raw)
                if cand.is_dir():
                    return cand
        except OSError:
            pass
    direct = root / PORTABLE_LLM_DIRNAME
    if direct.is_dir():
        return direct
    if IS_WINDOWS and root.is_dir():
        try:
            lnk_cands = [root / f"{PORTABLE_LLM_DIRNAME}.lnk", root / f"{PORTABLE_LLM_DIRNAME} - Shortcut.lnk"]
            for p_extra in sorted(root.glob("*.lnk"), key=lambda x: x.name.lower()):
                if p_extra.name.lower().startswith("localllm") and p_extra not in lnk_cands:
                    lnk_cands.append(p_extra)
            for lp in lnk_cands:
                if lp.is_file():
                    tgt = _hp.resolve_windows_lnk_target(lp)
                    if tgt is not None and tgt.is_dir():
                        return tgt
        except OSError:
            pass
    return None


def portable_llm_dir(portable_root: Path) -> Path:
    root = Path(portable_root)
    hit = _resolve_local_llm_in_root(root)
    if hit is not None:
        return hit
    try:
        if _hp.is_shortcut_work_root(root):
            hit_inst = _resolve_local_llm_in_root(_hp.get_install_root().resolve())
            if hit_inst is not None:
                return hit_inst
    except Exception:
        pass
    return root / PORTABLE_LLM_DIRNAME


def llama_dir(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "llama"


def ddg_venv_dir(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "ddg_mcp"


def models_dir(portable_root: Path) -> Path:
    base = portable_llm_dir(portable_root)
    sub = base / "models"
    if sub.is_dir():
        return sub
    if base.is_dir() and any(base.glob("*.gguf")):
        return base
    return sub


def manifest_path(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "manifest.json"


def pid_file_path(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "server.pid"


def server_log_path(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "llama-server.log"


def models_preset_path(portable_root: Path) -> Path:
    return portable_llm_dir(portable_root) / "models_preset.ini"


def llama_server_exe(portable_root: Path) -> Path:
    name = "llama-server.exe" if IS_WINDOWS else "llama-server"
    base = llama_dir(portable_root)
    direct = base / name
    if direct.is_file():
        return direct
    root_llm = portable_llm_dir(portable_root)
    flat = root_llm / name
    if flat.is_file():
        return flat
    if base.is_dir():
        for p in base.rglob(name):
            if p.is_file():
                return p
    if root_llm.is_dir():
        for p in root_llm.glob(f"*/{name}"):
            if p.is_file():
                return p
    return direct


def clear_existing_local_llm_dir(portable_root: Path) -> None:
    """Remove any external LocalLLM folder pointer so <portable_root>\\LocalLLM is used."""
    ptr = local_llm_path_override_file(Path(portable_root))
    try:
        if ptr.is_file():
            ptr.unlink()
    except OSError:
        pass


def set_local_llm_dir_override(portable_root: Path, folder: str | Path) -> Path:
    """Persist a custom LocalLLM folder override (clears override if equal to <portable_root>\\LocalLLM)."""
    root = Path(portable_root).resolve()
    target = Path(folder).expanduser().resolve()
    default_dir = (root / PORTABLE_LLM_DIRNAME).resolve()
    ptr = local_llm_path_override_file(root)
    ptr.parent.mkdir(parents=True, exist_ok=True)
    if target == default_dir:
        clear_existing_local_llm_dir(root)
    else:
        ptr.write_text(str(target), encoding="utf-8")
    return target


def inspect_existing_local_llm_dir(folder: str | Path) -> dict:
    """Inspect a user-selected folder to locate an existing LocalLLM (llama-server + .gguf models)."""
    raw = Path(folder).expanduser().resolve() if str(folder or "").strip() else None
    if raw is None or not raw.is_dir():
        return {"ok": False, "detail": "Selected folder does not exist."}

    exe_name = "llama-server.exe" if IS_WINDOWS else "llama-server"

    def _find_exe_in(d: Path) -> Path | None:
        for cand in (d / "llama" / exe_name, d / exe_name):
            if cand.is_file():
                return cand
        for sub in (d / "llama", d):
            if sub.is_dir():
                for p in sub.glob(f"*/{exe_name}"):
                    if p.is_file():
                        return p
        return None

    candidates: list[Path] = [raw]
    if (raw / PORTABLE_LLM_DIRNAME).is_dir():
        candidates.insert(0, raw / PORTABLE_LLM_DIRNAME)
    if raw.name.lower() == "llama" and raw.parent.is_dir():
        candidates.append(raw.parent)

    resolved: Path | None = None
    exe_p: Path | None = None
    for cand in candidates:
        hit = _find_exe_in(cand)
        if hit is not None:
            resolved = cand
            exe_p = hit
            break
    if resolved is None or exe_p is None:
        return {
            "ok": False,
            "detail": f"Could not find {exe_name} inside '{raw}' (expected a LocalLLM folder containing llama\\{exe_name} or {exe_name}).",
        }

    scan_dirs: list[Path] = []
    if (resolved / "models").is_dir():
        scan_dirs.append(resolved / "models")
    scan_dirs.append(resolved)
    by_fname = {m["filename"].lower(): m for m in MODEL_CATALOG}
    seen_paths: set[str] = set()
    models: list[dict] = []
    for mdir in scan_dirs:
        it = mdir.rglob("*.gguf") if mdir.name.lower() == "models" else mdir.glob("*.gguf")
        for p in sorted(it, key=lambda x: str(x).lower()):
            rp = str(p.resolve()).lower()
            if rp in seen_paths or "mmproj" in p.name.lower():
                continue
            m_sh = _SHARD_RE.search(p.stem)
            if m_sh and int(m_sh.group(1)) > 1:
                continue
            seen_paths.add(rp)
            rel_name = str(p.relative_to(mdir)).replace("\\", "/")
            clean_stem = _strip_shard_suffix(p.stem)
            meta = by_fname.get(p.name.lower(), {})
            total_bytes = p.stat().st_size
            if m_sh:
                pref = clean_stem.lower() + "-"
                total_bytes = sum(
                    sib.stat().st_size for sib in p.parent.glob("*.gguf") if sib.name.lower().startswith(pref)
                )
            models.append({
                "filename": rel_name, "path": str(p),
                "size_gb": round(total_bytes / (1024 ** 3), 2),
                "alias": meta.get("alias") or clean_stem, "name": meta.get("name") or clean_stem,
            })

    man_doc: dict = {}
    mp = resolved / "manifest.json"
    if mp.is_file():
        try:
            doc = json.loads(mp.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                man_doc = doc
        except Exception:
            pass
    port = int(man_doc.get("port") or DEFAULT_PORT)
    if port == 8088:
        port = DEFAULT_PORT
    act_model = str(man_doc.get("active_model") or "").strip()
    act_alias = str(man_doc.get("active_alias") or "").strip()
    if models and not act_alias:
        act_model, act_alias = models[0]["filename"], models[0]["alias"]
    elif models and act_model:
        hit_m = next((m for m in models if m["filename"].lower() == act_model.lower() or m["alias"].lower() == act_alias.lower()), None)
        if hit_m is None:
            act_model, act_alias = models[0]["filename"], models[0]["alias"]
    return {
        "ok": True, "resolved_dir": str(resolved), "exe_path": str(exe_p),
        "models": models, "active_model": act_model, "active_alias": act_alias, "port": port,
        "detail": f"Found {exe_p.name} and {len(models)} GGUF model(s) in {resolved}.",
    }

def configure_existing_local_llm_dir(
    portable_root: Path,
    existing_dir: str | Path,
    *,
    preferred_model: str = "",
) -> dict:
    """Point <portable_root> to an existing LocalLLM folder and return ready-to-save LLM 1 slot configuration."""
    info = inspect_existing_local_llm_dir(existing_dir)
    if not info.get("ok"):
        return info
    root = Path(portable_root).resolve()
    resolved = Path(info["resolved_dir"]).resolve()
    default_dir = (root / PORTABLE_LLM_DIRNAME).resolve()
    ptr = local_llm_path_override_file(root)
    ptr.parent.mkdir(parents=True, exist_ok=True)
    if resolved == default_dir:
        clear_existing_local_llm_dir(root)
    else:
        ptr.write_text(str(resolved), encoding="utf-8")

    models = list(info.get("models") or [])
    chosen = None
    pref = (preferred_model or "").strip().lower()
    if pref and models:
        chosen = next(
            (m for m in models if pref in (str(m["alias"]).lower(), str(m["filename"]).lower(), Path(str(m["filename"])).name.lower())),
            None,
        )
    if chosen is None and models:
        chosen = next(
            (m for m in models if m["alias"].lower() == str(info.get("active_alias") or "").lower()),
            models[0],
        )
    act_fname = str((chosen or {}).get("filename") or info.get("active_model") or "")
    act_alias = str((chosen or {}).get("alias") or info.get("active_alias") or (Path(act_fname).stem if act_fname else ""))
    port = int(info.get("port") or DEFAULT_PORT)
    if act_fname:
        try:
            save_manifest(root, {"active_model": act_fname, "active_alias": act_alias, "port": port})
        except Exception:
            pass
    base_url = f"http://127.0.0.1:{port}/v1"
    slot1_cfg = {
        "name": f"LocalLLM (llama-server :{port})",
        "tier": "Local",
        "provider": "openai",
        "base_url": base_url,
        "model": act_alias,
    } if act_alias else None
    return {
        "ok": True,
        "local_llm_dir": str(resolved),
        "exe_path": info["exe_path"],
        "port": port,
        "base_url": base_url,
        "active_model": act_fname,
        "active_alias": act_alias,
        "models": models,
        "slot1_cfg": slot1_cfg,
        "detail": f"Configured existing LocalLLM ({resolved})" + (f" — active model: {act_alias}" if act_alias else " — no .gguf models found yet"),
    }




def ddg_mcp_exe(portable_root: Path) -> Path:
    base = ddg_venv_dir(portable_root)
    return base / ("Scripts/duckduckgo-mcp-server.exe" if IS_WINDOWS else "bin/duckduckgo-mcp-server")


def ddg_venv_python(portable_root: Path) -> Path:
    base = ddg_venv_dir(portable_root)
    return base / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")



def load_manifest(portable_root: Path) -> dict:
    p = manifest_path(portable_root)
    default = {
        "schema_version": 1,
        "llama_tag": "",
        "backend": "vulkan",
        "port": DEFAULT_PORT,
        "ctx_size": DEFAULT_CTX_SIZE,
        "active_model": "",
        "active_alias": "",
        "gpu_device": "",
        "gpu_label": "",
        "ddg_installed": False,
        "updated_at": "",
    }
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                default.update(doc)
        except Exception:
            pass
    # Migrate legacy port 8088 (intercepted by AV Web HTTP scanning) to AV-safe DEFAULT_PORT (11438)
    if int(default.get("port") or 0) == 8088:
        default["port"] = DEFAULT_PORT
    return default


def save_manifest(portable_root: Path, data: dict) -> Path:
    p = manifest_path(portable_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    merged = load_manifest(portable_root)
    merged.update(data)
    merged["updated_at"] = _utc_now()
    p.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return p


def _test_tcp(host: str, port: int, timeout: float = 0.8) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _detect_ram_gb() -> tuple[float, float]:
    """Return (total_ram_gb, avail_ram_gb) using pure stdlib."""
    if IS_WINDOWS:
        try:
            class _MEMSTAT(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            ms = _MEMSTAT()
            ms.dwLength = ctypes.sizeof(_MEMSTAT)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return round(ms.ullTotalPhys / (1024 ** 3), 1), round(ms.ullAvailPhys / (1024 ** 3), 1)
        except Exception:
            pass
    else:
        try:
            meminfo = Path("/proc/meminfo")
            if meminfo.is_file():
                vals: dict[str, int] = {}
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[0].endswith(":"):
                        vals[parts[0][:-1]] = int(parts[1])
                tot = round(vals.get("MemTotal", 0) / (1024 ** 2), 1)
                av = round(vals.get("MemAvailable", vals.get("MemFree", 0)) / (1024 ** 2), 1)
                if tot > 0:
                    return tot, av
        except Exception:
            pass
    return 16.0, 8.0


def _gpu_vendor(name: str) -> str:
    low = (name or "").lower()
    if any(k in low for k in ("nvidia", "quadro", "geforce", "rtx", "gtx", "tesla")):
        return "NVIDIA"
    if any(k in low for k in ("amd", "radeon", "firepro", "rx ")):
        return "AMD"
    if any(k in low for k in ("intel", "arc", "iris", "uhd")):
        return "Intel"
    return "Other"


_LLAMA_DEV_RE = re.compile(
    r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.+?)\s*\((\d+)\s*MiB(?:,\s*(\d+)\s*MiB\s*free)?\)\s*$",
    re.I,
)


def parse_llama_list_devices(output: str) -> list[dict]:
    """Parse `llama-server --list-devices` output into structured GPU entries."""
    out: list[dict] = []
    seen: set[str] = set()
    for line in (output or "").splitlines():
        m = _LLAMA_DEV_RE.match(line)
        if not m:
            continue
        dev_id, name = m.group(1).strip(), m.group(2).strip()
        if not dev_id or dev_id.lower() in seen or "microsoft basic" in name.lower():
            continue
        seen.add(dev_id.lower())
        tot_mib = int(m.group(3))
        free_mib = int(m.group(4)) if m.group(4) else tot_mib
        out.append({
            "device_id": dev_id, "name": name, "vendor": _gpu_vendor(name),
            "vram_total_gb": round(tot_mib / 1024.0, 1),
            "vram_free_gb": round(free_mib / 1024.0, 1),
            "source": "llama-server",
        })
    return out


def _detect_gpus_from_llama_server(portable_root: Path | None) -> list[dict]:
    if not portable_root:
        return []
    exe = llama_server_exe(Path(portable_root))
    if not exe.is_file():
        return []
    try:
        with _hp.isolated_child_dll_dir():
            res = subprocess.run(
                [str(exe), "--list-devices"],
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="ignore",
                cwd=str(exe.parent), env=_hp.clean_subprocess_env(),
                timeout=15, creationflags=_NO_WIN,
            )
        return parse_llama_list_devices((res.stdout or "") + "\n" + (res.stderr or ""))
    except Exception:
        return []


def _detect_gpus_from_dxgi() -> list[dict]:
    """Zero-subprocess Windows DXGI hardware GPU probe (64-bit VRAM + real monitor output check, works in frozen runw.exe & RDP)."""
    if not IS_WINDOWS:
        return []
    out: list[dict] = []
    try:
        import ctypes.wintypes as wt

        class _GUID(ctypes.Structure):
            _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class _LUID(ctypes.Structure):
            _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]

        class _DXGI_DESC1(ctypes.Structure):
            _fields_ = [
                ("Description", wt.WCHAR * 128),
                ("VendorId", wt.UINT), ("DeviceId", wt.UINT), ("SubSysId", wt.UINT), ("Revision", wt.UINT),
                ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t),
                ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", _LUID),
                ("Flags", wt.UINT),
            ]

        iid = _GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
        factory = ctypes.c_void_p()
        if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0 or not factory.value:
            return []
        vtbl = ctypes.cast(ctypes.cast(factory, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        enum_ad1 = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p))(vtbl[12])
        rel_f = ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(vtbl[2])
        by_luid: dict[tuple[int, int], dict] = {}
        try:
            i = 0
            while True:
                ad = ctypes.c_void_p()
                if enum_ad1(factory, i, ctypes.byref(ad)) != 0 or not ad.value:
                    break
                i += 1
                avtbl = ctypes.cast(ctypes.cast(ad, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                enum_out = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p))(avtbl[7])
                get_d1 = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_DXGI_DESC1))(avtbl[10])
                rel_a = ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(avtbl[2])
                try:
                    desc = _DXGI_DESC1()
                    if get_d1(ad, ctypes.byref(desc)) == 0:
                        if int(desc.Flags) & 2:  # DXGI_ADAPTER_FLAG_SOFTWARE
                            continue
                        name = str(desc.Description or "").strip()
                        low = name.lower()
                        if not name or any(s in low for s in ("microsoft basic", "microsoft remote", "virtual")):
                            continue
                        out_p = ctypes.c_void_p()
                        has_disp = (enum_out(ad, 0, ctypes.byref(out_p)) == 0 and bool(out_p.value))
                        if out_p.value:
                            ovtbl = ctypes.cast(ctypes.cast(out_p, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                            ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(ovtbl[2])(out_p)
                        vram_gb = round(int(desc.DedicatedVideoMemory) / (1024 ** 3), 1)
                        luid = (int(desc.AdapterLuid.LowPart), int(desc.AdapterLuid.HighPart))
                        prev = by_luid.get(luid)
                        if prev is not None:
                            prev["has_display"] = bool(prev.get("has_display") or has_disp)
                            if vram_gb > prev["vram_total_gb"]:
                                prev["vram_total_gb"] = vram_gb
                                prev["vram_free_gb"] = vram_gb
                        else:
                            entry = {
                                "name": name, "vendor": _gpu_vendor(name),
                                "vram_total_gb": vram_gb, "vram_free_gb": vram_gb,
                                "has_display": has_disp, "source": "dxgi",
                            }
                            by_luid[luid] = entry
                            out.append(entry)
                finally:
                    rel_a(ad)
        finally:
            rel_f(factory)
    except Exception:
        return []
    return out


def _read_winreg_gpu_vram_map() -> dict[str, int]:
    """Read accurate 64-bit HardwareInformation.qwMemorySize per DriverDesc via winreg (0 subprocesses)."""
    out: dict[str, int] = {}
    if not IS_WINDOWS:
        return out
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            idx = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, idx)
                    idx += 1
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{base}\\{sub}") as sk:
                        desc = str(winreg.QueryValueEx(sk, "DriverDesc")[0] or "").strip()
                        if not desc:
                            continue
                        best_b = 0
                        for vn in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                val = winreg.QueryValueEx(sk, vn)[0]
                                if isinstance(val, (bytes, bytearray)):
                                    val = int.from_bytes(val[:8], "little", signed=False)
                                val_i = int(val)
                                if val_i > best_b:
                                    best_b = val_i
                            except (OSError, ValueError, TypeError):
                                pass
                        if best_b > out.get(desc.lower(), 0):
                            out[desc.lower()] = best_b
                except OSError:
                    pass
    except Exception:
        pass
    return out


def _detect_gpus_from_os() -> list[dict]:
    """Detect all active physical GPUs (NVIDIA, AMD, Intel) with accurate 64-bit VRAM."""
    nv_by_norm: dict[str, dict] = {}
    nv_list: list[dict] = []
    nv = shutil.which("nvidia-smi")
    if nv:
        try:
            with _hp.isolated_child_dll_dir():
                res = subprocess.run(
                    [nv, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True, text=True, encoding="utf-8", errors="ignore",
                    env=_hp.clean_subprocess_env(), timeout=6, creationflags=_NO_WIN,
                )
            if res.returncode == 0 and res.stdout.strip():
                for line in res.stdout.strip().splitlines():
                    parts = [x.strip() for x in line.split(",")]
                    if len(parts) >= 3:
                        item = {
                            "name": parts[0], "vendor": "NVIDIA",
                            "vram_total_gb": round(float(parts[1]) / 1024.0, 1),
                            "vram_free_gb": round(float(parts[2]) / 1024.0, 1),
                            "source": "nvidia-smi",
                        }
                        nv_list.append(item)
                        nv_by_norm[re.sub(r"[^a-z0-9]+", "", parts[0].lower())] = item
        except Exception:
            pass

    gpus: list[dict] = []
    seen_norms: set[str] = set()
    if IS_WINDOWS:
        # 1) Primary zero-subprocess Windows DXGI probe (64-bit VRAM + real monitor output check; immune to runw.exe console handle issues!)
        for dg in _detect_gpus_from_dxgi():
            name = str(dg.get("name") or "").strip()
            norm = re.sub(r"[^a-z0-9]+", "", name.lower())
            if not norm or norm in seen_norms:
                continue
            seen_norms.add(norm)
            nv_match = nv_by_norm.get(norm) or next((v for k, v in nv_by_norm.items() if k and (k in norm or norm in k)), None)
            if nv_match:
                item = dict(nv_match, name=name, has_display=bool(dg.get("has_display")))
            else:
                item = dict(dg)
            gpus.append(item)
        # 2) Fallback PowerShell CIM + winreg only if DXGI returned nothing
        if not gpus:
            reg_vram = _read_winreg_gpu_vram_map()
            try:
                ps_cmd = (
                    "Get-CimInstance Win32_VideoController | Where-Object { $_.Name -and $_.Status -ne 'Error' } | "
                    "ForEach-Object { [PSCustomObject]@{ Name=$_.Name; AdapterRAM=$_.AdapterRAM } } | "
                    "ConvertTo-Json -Compress"
                )
                with _hp.isolated_child_dll_dir():
                    res = subprocess.run(
                        ["powershell.exe", "-NoProfile", "-InputFormat", "None", "-Command", ps_cmd],
                        stdin=subprocess.DEVNULL,
                        capture_output=True, text=True, encoding="utf-8", errors="ignore",
                        env=_hp.clean_subprocess_env(), timeout=12, creationflags=_NO_WIN,
                    )
                if res.returncode == 0 and res.stdout.strip():
                    raw = json.loads(res.stdout.strip())
                    for row in (raw if isinstance(raw, list) else [raw]):
                        name = str((row or {}).get("Name") or "").strip()
                        low = name.lower()
                        if not name or any(s in low for s in ("microsoft basic", "microsoft remote", "virtual")):
                            continue
                        norm = re.sub(r"[^a-z0-9]+", "", low)
                        if norm in seen_norms:
                            continue
                        seen_norms.add(norm)
                        nv_match = nv_by_norm.get(norm) or next((v for k, v in nv_by_norm.items() if k and (k in norm or norm in k)), None)
                        if nv_match:
                            gpus.append(dict(nv_match, name=name))
                            continue
                        qw_ram = int(reg_vram.get(low) or 0)
                        if qw_ram <= 0:
                            qw_ram = next((v for k, v in reg_vram.items() if norm and norm == re.sub(r"[^a-z0-9]+", "", k)), 0)
                        ad_ram = int((row or {}).get("AdapterRAM") or 0)
                        vram_b = qw_ram if qw_ram > 0 else ad_ram
                        vram_gb = round(vram_b / (1024 ** 3), 1) if vram_b > 0 else 0.0
                        gpus.append({
                            "name": name, "vendor": _gpu_vendor(name),
                            "vram_total_gb": vram_gb, "vram_free_gb": vram_gb,
                            "source": "windows-reg" if qw_ram > 0 else "wmi",
                        })
            except Exception:
                pass

    for item in nv_list:
        norm = re.sub(r"[^a-z0-9]+", "", item["name"].lower())
        if not any(norm in s or s in norm for s in seen_norms):
            seen_norms.add(norm)
            gpus.append(dict(item))
    for idx, g in enumerate(gpus):
        g.setdefault("device_id", f"Vulkan{idx}")
    return gpus


def _measure_model_total_bytes(mpath: Path) -> int:
    """Return total byte size of a GGUF model, summing all sibling shards for split models (e.g. -00001-of-00002)."""
    try:
        if not mpath.is_file():
            return 0
        m = _SHARD_RE.search(mpath.stem)
        if m:
            prefix = mpath.stem[: m.start()]
            shards = [p for p in mpath.parent.glob(f"{prefix}-*-of-*.gguf") if p.is_file()]
            if shards:
                return sum(p.stat().st_size for p in shards)
        return mpath.stat().st_size
    except OSError:
        return 0


def pick_best_local_model(portable_root: Path | None = None) -> dict | None:
    """Scan <root>\\LocalLLM\\models for .gguf files and select the best full-VRAM-first fit for the user's hardware."""
    root = Path(portable_root) if portable_root else _IDE_ROOT
    mdir = models_dir(root)
    if not mdir.is_dir():
        return None
    ggufs = sorted(
        [
            p for p in mdir.rglob("*.gguf")
            if p.is_file()
            and "mmproj" not in p.name.lower()
            and not ((m := _SHARD_RE.search(p.stem)) and int(m.group(1)) > 1)
        ],
        key=_measure_model_total_bytes,
    )
    if not ggufs:
        return None
    hw = detect_host_hardware(root)
    vram = float(hw.get("vram_gb") or hw.get("vram_total_gb") or 0.0)
    tot_ram = float(hw.get("ram_total_gb") or 16.0)
    avail_ram = float(hw.get("ram_avail_gb") or 8.0)
    vram_budget = (vram * 0.85) if vram >= 3.5 else 0.0
    ram_budget = max(3.0, min(tot_ram * 0.65, max(avail_ram, tot_ram * 0.50)))
    # Prefer models that fit 100% in GPU VRAM first; if none fit pure VRAM on a >=6 GB GPU, pick the smallest hybrid spillover
    gpu_fitting = [p for p in ggufs if vram_budget > 0 and (_measure_model_total_bytes(p) / (1024 ** 3)) * HEADROOM_FACTOR <= vram_budget]
    any_fitting = [p for p in ggufs if (_measure_model_total_bytes(p) / (1024 ** 3)) * HEADROOM_FACTOR <= max(vram_budget, ram_budget)]
    if gpu_fitting:
        best = gpu_fitting[-1]
    elif any_fitting:
        best = any_fitting[0] if vram >= 6.0 else any_fitting[-1]
    else:
        best = ggufs[0]
    sz = round(_measure_model_total_bytes(best) / (1024 ** 3), 2)
    rel_fn = str(best.relative_to(mdir)).replace("\\", "/")
    fit_note = "full GPU VRAM fit" if best in gpu_fitting else "host memory fit"
    return {
        "model": _strip_shard_suffix(best.stem),
        "filename": rel_fn,
        "path": str(best),
        "size_gb": sz,
        "base_url": f"http://127.0.0.1:{DEFAULT_PORT}/v1",
        "reason": f"Best local GGUF in LocalLLM\\models ({fit_note}, {sz} GB)",
    }


def _gpu_name_norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name or "").lower())


def _detect_display_connected_gpu_norms() -> set[str]:
    """Return normalized names of physical GPUs currently attached to an active display (0 subprocesses)."""
    connected: set[str] = set()
    if IS_WINDOWS:
        try:
            import ctypes.wintypes as wt

            class _DISPLAY_DEVICEW(ctypes.Structure):
                _fields_ = [
                    ("cb", wt.DWORD), ("DeviceName", wt.WCHAR * 32), ("DeviceString", wt.WCHAR * 128),
                    ("StateFlags", wt.DWORD), ("DeviceID", wt.WCHAR * 128), ("DeviceKey", wt.WCHAR * 128),
                ]

            dd = _DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(dd)
            i = 0
            while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
                i += 1
                if not (int(dd.StateFlags) & 0x00000001):  # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
                    continue
                ds = str(dd.DeviceString or "").strip()
                low = ds.lower()
                if not ds or any(s in low for s in ("microsoft remote", "microsoft basic", "virtual")):
                    continue
                connected.add(_gpu_name_norm(ds))
        except Exception:
            pass
    return connected


def _gpu_avail_vram_gb(g: dict) -> float:
    """Return available (free) VRAM in GB, falling back to total VRAM when free is unknown."""
    free = float(g.get("vram_free_gb") or 0.0)
    tot = float(g.get("vram_total_gb") or 0.0)
    return free if free > 0.0 else tot


def pick_default_gpu(gpus: list[dict] | None) -> dict | None:
    """Pick the best default GPU: most available VRAM, preferring a headless GPU (not connected to a display)."""
    items = [g for g in (gpus or []) if isinstance(g, dict)]
    if not items:
        return None
    if len(items) == 1:
        return items[0]
    max_avail = max(_gpu_avail_vram_gb(g) for g in items)
    # Within 15% of highest available VRAM, strongly prefer a GPU not connected to a display.
    band_floor = max_avail * 0.85
    in_band = [g for g in items if _gpu_avail_vram_gb(g) >= band_floor] or items
    return max(
        in_band,
        key=lambda g: (
            0 if bool(g.get("has_display")) else 1,
            _gpu_avail_vram_gb(g),
            float(g.get("vram_total_gb") or 0.0),
        ),
    )


def detect_all_gpus(portable_root: Path | None = None) -> list[dict]:
    """Return all usable GPUs, merging live `llama-server --list-devices` with OS/registry detection so no GPU is missed."""
    llama_gpus = _detect_gpus_from_llama_server(portable_root)
    os_gpus = _detect_gpus_from_os()
    if not llama_gpus:
        merged = [dict(g) for g in os_gpus]
    else:
        merged = [dict(g) for g in llama_gpus]
        seen_norms = [_gpu_name_norm(g.get("name", "")) for g in merged]
        next_vk = len(merged)
        for og in os_gpus:
            on = _gpu_name_norm(og.get("name", ""))
            if not on:
                continue
            if any(on == sn or (len(on) >= 5 and (on in sn or sn in on)) for sn in seen_norms if sn):
                continue
            item = dict(og)
            if not str(item.get("device_id") or "").strip() or any(
                str(m.get("device_id") or "").lower() == str(item.get("device_id") or "").lower() for m in merged
            ):
                item["device_id"] = f"Vulkan{next_vk}"
                next_vk += 1
            merged.append(item)
            seen_norms.append(on)
    disp_norms = _detect_display_connected_gpu_norms()
    for og in os_gpus:
        if og.get("has_display"):
            on = _gpu_name_norm(og.get("name", ""))
            if on:
                disp_norms.add(on)
    for g in merged:
        gn = _gpu_name_norm(g.get("name", ""))
        g["has_display"] = bool(
            g.get("has_display")
            or (gn and any(gn == dn or (len(gn) >= 5 and (gn in dn or dn in gn)) for dn in disp_norms if dn))
        )
    return merged


def _detect_gpu(portable_root: Path | None = None) -> dict:
    """Return the best default GPU summary dict (most available VRAM, preferably headless)."""
    best = pick_default_gpu(detect_all_gpus(portable_root))
    if best:
        return {
            "gpu_name": best["name"], "gpu_vendor": best["vendor"],
            "vram_total_gb": best["vram_total_gb"], "vram_free_gb": best["vram_free_gb"],
            "has_display": bool(best.get("has_display")),
        }
    return {"gpu_name": "None / CPU Only", "gpu_vendor": "CPU", "vram_total_gb": 0.0, "vram_free_gb": 0.0, "has_display": False}


def detect_host_hardware(portable_root: Path | None = None) -> dict:
    """Detect host OS, architecture, RAM, all GPUs/VRAM, and recommended llama.cpp backend."""
    ram_total, ram_avail = _detect_ram_gb()
    gpus = detect_all_gpus(portable_root)
    best = pick_default_gpu(gpus)
    if best:
        gpu = {
            "gpu_name": best["name"], "gpu_vendor": best["vendor"],
            "vram_total_gb": best["vram_total_gb"], "vram_free_gb": best["vram_free_gb"],
        }
    else:
        gpu = {"gpu_name": "None / CPU Only", "gpu_vendor": "CPU", "vram_total_gb": 0.0, "vram_free_gb": 0.0}
    arch_raw = platform.machine().lower()
    arch = "arm64" if ("arm" in arch_raw or "aarch64" in arch_raw) else "x64"
    has_gpu = gpu["gpu_vendor"] in ("NVIDIA", "AMD", "Intel") and gpu["vram_total_gb"] >= 2.0
    rec_backend = "vulkan" if (IS_WINDOWS and (has_gpu or arch == "x64")) else "cpu"
    return {
        "os": platform.system(),
        "arch": arch,
        "ram_total_gb": ram_total,
        "ram_avail_gb": ram_avail,
        "gpu_name": gpu["gpu_name"],
        "gpu_vendor": gpu["gpu_vendor"],
        "vram_total_gb": gpu["vram_total_gb"],
        "vram_free_gb": gpu["vram_free_gb"],
        "gpus": gpus,
        "recommended_backend": rec_backend,
    }


def build_gpu_selector_options(gpus: list[dict]) -> list[dict]:
    """Build selectable GPU options for llama.cpp (individual GPUs, All GPUs when >=2, CPU Only)."""
    opts: list[dict] = []
    multi = len(gpus or []) >= 2
    for g in gpus or []:
        dev_id = str(g.get("device_id") or "").strip()
        name = str(g.get("name") or "GPU").strip()
        tot = float(g.get("vram_total_gb") or 0.0)
        free = float(g.get("vram_free_gb") or tot)
        has_disp = bool(g.get("has_display"))
        free_note = f", {free:.1f} GB free" if (g.get("source") in ("llama-server", "nvidia-smi") and free > 0) else ""
        disp_note = (", Display" if has_disp else ", Dedicated") if multi else ""
        opts.append({
            "id": dev_id,
            "label": f"{dev_id} — {name} ({tot:.1f} GB VRAM{free_note}{disp_note})",
            "gpu_name": name,
            "gpu_vendor": str(g.get("vendor") or _gpu_vendor(name)),
            "vram_total_gb": tot,
            "vram_free_gb": free,
            "has_display": has_disp,
        })
    if multi:
        tot_all = round(sum(float(g.get("vram_total_gb") or 0.0) for g in gpus), 1)
        free_all = round(sum(float(g.get("vram_free_gb") or 0.0) for g in gpus), 1)
        opts.append({
            "id": "all",
            "label": f"All GPUs ({tot_all:.1f} GB combined VRAM — split layers)",
            "gpu_name": "All GPUs (" + " + ".join(str(g.get("name") or "") for g in gpus) + ")",
            "gpu_vendor": "Multi",
            "vram_total_gb": tot_all,
            "vram_free_gb": free_all,
            "has_display": False,
        })
    opts.append({
        "id": "none",
        "label": "CPU Only (No GPU Offload)",
        "gpu_name": "CPU Only",
        "gpu_vendor": "CPU",
        "vram_total_gb": 0.0,
        "vram_free_gb": 0.0,
        "has_display": False,
    })
    return opts


def resolve_selected_gpu(hw: dict, manifest: dict | None = None) -> dict:
    """Resolve the active GPU option from manifest, defaulting to most available VRAM + preferably no display."""
    opts = build_gpu_selector_options(hw.get("gpus") or [])
    saved = str((manifest or {}).get("gpu_device") or "").strip()
    if saved:
        hit = next((o for o in opts if o["id"].lower() == saved.lower()), None)
        if hit:
            return hit
    gpu_opts = [o for o in opts if o["id"] not in ("all", "none")]
    best = pick_default_gpu(gpu_opts)
    return best if best is not None else opts[-1]


def hardware_for_gpu_option(hw: dict, gpu_opt: dict) -> dict:
    """Return a hardware dict scoped to the selected GPU option for live model-fit evaluation."""
    scoped = dict(hw)
    scoped["gpu_name"] = gpu_opt.get("gpu_name") or hw.get("gpu_name") or "CPU Only"
    scoped["gpu_vendor"] = gpu_opt.get("gpu_vendor") or "CPU"
    scoped["vram_total_gb"] = float(gpu_opt.get("vram_total_gb") or 0.0)
    scoped["vram_free_gb"] = float(gpu_opt.get("vram_free_gb") or 0.0)
    return scoped


apply_gpu_selection_to_hw = hardware_for_gpu_option


def build_llama_device_args(gpu_device: str, gpus: list[dict] | None = None) -> list[str]:
    """Build llama-server CLI device offloading flags for the selected GPU choice."""
    sel = (gpu_device or "").strip()
    low = sel.lower()
    if low == "none":
        return ["--device", "none", "-ngl", "0"]
    gpu_list = list(gpus or [])
    if low == "all":
        if len(gpu_list) >= 2:
            ordered = sorted(gpu_list, key=lambda g: float(g.get("vram_total_gb") or 0.0), reverse=True)
            devs = ",".join(str(g["device_id"]) for g in ordered if g.get("device_id"))
            if devs:
                return ["--device", devs, "--split-mode", "layer", "-ngl", "auto"]
        elif len(gpu_list) == 1 and gpu_list[0].get("device_id"):
            return ["--device", str(gpu_list[0]["device_id"]), "-ngl", "auto"]
        return ["-ngl", "auto"]
    if sel:
        return ["--device", sel, "-ngl", "auto"]
    if gpu_list:
        best = max(gpu_list, key=lambda g: float(g.get("vram_total_gb") or 0.0))
        if best.get("device_id"):
            return ["--device", str(best["device_id"]), "-ngl", "auto"]
    return ["-ngl", "auto"]


def set_gpu_device(portable_root: Path, gpu_device: str, gpu_label: str = "") -> dict:
    """Persist the user's selected llama.cpp GPU device in PortableLLM\\manifest.json."""
    save_manifest(portable_root, {"gpu_device": (gpu_device or "").strip(), "gpu_label": (gpu_label or "").strip()})
    return load_manifest(portable_root)


def evaluate_model_fit(model: dict, hw: dict) -> dict:
    """Evaluate how well a GGUF model fits host VRAM and System RAM using the 1.2x headroom rule."""
    size_gb = float(model.get("size_gb") or 0.0)
    req_mem = round(size_gb * HEADROOM_FACTOR + 0.6, 2)
    vram = float(hw.get("vram_total_gb") or 0.0)
    ram = float(hw.get("ram_total_gb") or 0.0)
    min_ram = float(model.get("min_ram_gb") or req_mem)
    usable_ram = max(0.0, ram - 2.5)

    if vram >= req_mem:
        return {"fits": True, "fit_code": "gpu_fast", "fit_label": "GPU Fast", "req_gb": req_mem}
    if vram >= 2.0 and (vram + usable_ram) >= req_mem and ram >= min_ram:
        return {"fits": True, "fit_code": "hybrid", "fit_label": "Hybrid GPU+RAM", "req_gb": req_mem}
    if usable_ram >= req_mem and ram >= min_ram:
        return {"fits": True, "fit_code": "cpu_only", "fit_label": "CPU Only", "req_gb": req_mem}
    return {"fits": False, "fit_code": "too_large", "fit_label": f"Exceeds Memory (needs ~{req_mem:.1f} GB)", "req_gb": req_mem}


def get_model_hf_url(entry: dict | None) -> str:
    """Return the Hugging Face model page URL for a catalog or search entry (or '' if local-only)."""
    if not isinstance(entry, dict):
        return ""
    repo = str(entry.get("repo") or "").strip().strip("/")
    if repo and "/" in repo:
        return f"https://huggingface.co/{urllib.parse.quote(repo, safe='/')}"
    return ""


def get_compatible_models(hw: dict, include_oversized: bool = False) -> list[dict]:
    """Return catalog models annotated with hardware fit badges, optionally filtering oversized models."""
    out: list[dict] = []
    for m in MODEL_CATALOG:
        row = dict(m)
        row.update(evaluate_model_fit(m, hw))
        if include_oversized or row["fits"]:
            out.append(row)
    return out


_HF_QUANT_RE = re.compile(r"(UD-[A-Z0-9_]+|IQ[1-4]_[A-Z0-9]+|Q[2-8]_[A-Z0-9_]+|BF16|F16)", re.I)
_HF_SHARD_RE = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
_HF_SIDECAR_RE = re.compile(r"(?:^mtp[-_.]|[-_.](?:draft|lora|adapter|imatrix)(?:[-_.]|$))", re.I)
_HF_QUANT_PRIORITY = ("Q4_K_M", "UD-Q4_K_M", "UD-Q4_K_XL", "Q5_K_M", "Q6_K", "IQ4_XS", "Q4_K_S", "Q4_0", "Q8_0", "Q3_K_M")
_HF_TRUSTED_ORGS = frozenset({
    "unsloth", "bartowski", "ggml-org", "qwen", "mistralai", "google", "lmstudio-community", "mlx-community",
})
_HF_NOISE_RE = re.compile(
    r"(?i)(?:uncensored|abliterat|heretic|roleplay|nsfw|erotica|whisper|embed|rerank|bge-|tts|kokoro|orpheus|audio|speech|ocr|vision-only|flux|sdxl|diffusion|draft|mtp)"
)


def classify_hardware_tier(hw: dict | None) -> dict:
    """Classify host hardware into a dynamic memory budget for zero-hardcode live model selection."""
    info = hw if isinstance(hw, dict) else {}
    ram = float(info.get("ram_total_gb") or info.get("ram_gb") or 16.0)
    vram = float(info.get("vram_total_gb") or info.get("vram_gb") or 0.0)
    os_name = str(info.get("os") or sys.platform).lower()
    gpu_name = str(info.get("gpu_name") or "").lower()
    is_mac = "darwin" in os_name or "mac" in os_name or "apple" in gpu_name
    is_unified = is_mac or (vram <= 0.0) or any(k in gpu_name for k in ("radeon(tm) graphics", "iris", "uhd graphics", "arc graphics", "apple"))

    if is_unified:
        if ram < 14.0:
            tier, imin, imax, hmax, p_moe = "Compact Laptop", 1.5, 4.2, 5.2, False
        elif ram < 21.0:
            tier, imin, imax, hmax, p_moe = "Entry Unified", 4.5, 8.5, 10.5, False
        elif ram < 29.0:
            tier, imin, imax, hmax, p_moe = "Mid Unified (24 GB)", 8.0, 15.5, 17.5, False
        elif ram < 44.0:
            tier, imin, imax, hmax, p_moe = "32 GB Unified / Modern iGPU", 12.0, 19.5, 22.0, True
        else:
            tier, imin, imax, hmax, p_moe = "High Unified Workstation", 15.0, 40.0, 48.0, True
    else:
        if vram >= 22.0 and (ram >= 44.0 or vram >= 40.0):
            tier, imin, imax, hmax, p_moe = "High VRAM Workstation", 15.0, 40.0, 48.0, True
        elif vram >= 11.0 and ram >= 48.0:
            tier, imin, imax, hmax, p_moe = "Hybrid Sweet Spot Desktop", 14.0, 38.0, 42.0, True
        elif vram >= 7.0 and ram >= 28.0:
            tier, imin, imax, hmax, p_moe = "Hybrid Entry Desktop", 10.0, 20.0, 22.0, True
        elif vram >= 7.0:
            tier, imin, imax, hmax, p_moe = "Small GPU Desktop", 4.0, 8.5, 10.5, False
        else:
            tier, imin, imax, hmax, p_moe = "Compact GPU / Laptop", 1.5, 4.2, 5.5, False

    return {
        "tier": tier,
        "is_unified": is_unified,
        "ram_gb": round(ram, 1),
        "vram_gb": round(vram, 1),
        "ideal_min_gb": imin,
        "ideal_max_gb": imax,
        "hard_max_gb": hmax,
        "prefer_moe": p_moe,
        "summary": f"{tier} ({ram:.0f} GB RAM" + (f" + {vram:.0f} GB VRAM" if (vram > 0 and not is_unified) else "") + f" -> target {imin:.0f}-{imax:.0f} GB models)",
    }


def _is_non_standalone_gguf(rel_path: str, *, allow_shards: bool = False) -> bool:
    """Return True for non-standalone sidecar GGUFs (mmproj, mtp-*, MTP/*, draft, lora; optionally split shards)."""
    norm = (rel_path or "").replace("\\", "/").strip("/")
    fname = Path(norm).name
    low = fname.lower()
    if not low.endswith(".gguf"):
        return True
    if "mmproj" in low:
        return True
    if (not allow_shards) and _HF_SHARD_RE.search(low):
        return True
    if "/mtp/" in f"/{norm.lower()}" or _HF_SIDECAR_RE.search(Path(low).stem):
        return True
    return False


def _extract_quant_tag(filename: str) -> str:
    m = _HF_QUANT_RE.search(filename or "")
    return m.group(1).upper() if m else "GGUF"


def _quant_rank(quant: str) -> int:
    q = (quant or "").upper()
    try:
        return _HF_QUANT_PRIORITY.index(q)
    except ValueError:
        return len(_HF_QUANT_PRIORITY) + 1


def search_huggingface_gguf_repos(
    query: str,
    sort: str = "downloads",
    limit: int = 10,
    timeout: float = 20.0,
) -> list[dict]:
    """Search Hugging Face Hub live for GGUF model repositories (AV-safe)."""
    q = (query or "").strip()
    sort_key = sort if sort in ("downloads", "trendingScore", "lastModified", "likes") else "downloads"
    params = f"filter=gguf&sort={urllib.parse.quote(sort_key)}&direction=-1&limit={max(1, min(30, int(limit)))}"
    if q:
        params = f"search={urllib.parse.quote(q)}&" + params
    url = f"https://huggingface.co/api/models?{params}"
    raw = si.http_get_json(url, headers=_UA, timeout=timeout)
    out: list[dict] = []
    for row in raw or []:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("id") or row.get("modelId") or "").strip()
        if not rid or row.get("gated"):
            continue
        out.append({
            "repo": rid,
            "downloads": int(row.get("downloads") or 0),
            "likes": int(row.get("likes") or 0),
            "trending": float(row.get("trendingScore") or 0.0),
        })
    return out


def list_huggingface_repo_ggufs(
    repo_id: str,
    hw: dict | None = None,
    include_oversized: bool = False,
    downloads: int = 0,
    timeout: float = 20.0,
) -> list[dict]:
    """Inspect a Hugging Face repo's single-file .gguf assets with exact byte sizes and hardware fit."""
    rid = (repo_id or "").strip().strip("/")
    if not rid or "/" not in rid:
        raise ValueError("Repository ID must be in 'owner/repo' format.")
    enc_repo = urllib.parse.quote(rid, safe="/")
    tree = None
    for suffix in ("?recursive=true", ""):
        try:
            tree = si.http_get_json(
                f"https://huggingface.co/api/models/{enc_repo}/tree/main{suffix}",
                headers=_UA,
                timeout=timeout,
            )
            if isinstance(tree, list):
                break
        except Exception:
            continue
    if not isinstance(tree, list):
        return []

    out: list[dict] = []
    seen_fn: set[str] = set()
    shard_groups: dict[str, list[dict]] = {}
    for node in tree:
        if not isinstance(node, dict) or node.get("type") != "file":
            continue
        rel_path = str(node.get("path") or "").strip()
        fname = Path(rel_path).name
        low = fname.lower()
        if _is_non_standalone_gguf(rel_path, allow_shards=True):
            continue
        lfs = node.get("lfs") if isinstance(node.get("lfs"), dict) else {}
        sz_bytes = int(lfs.get("size") or node.get("size") or 0)
        if sz_bytes <= 0:
            continue
        m_sh = _HF_SHARD_RE.search(fname)
        if m_sh:
            idx_s, tot_s = int(m_sh.group(1)), int(m_sh.group(2))
            g_key = f"{Path(rel_path).parent.as_posix().lower()}::{fname[:m_sh.start()].lower()}::{tot_s}"
            shard_groups.setdefault(g_key, []).append({
                "idx": idx_s, "total": tot_s, "rel_path": rel_path, "fname": fname, "size_bytes": sz_bytes,
            })
            continue
        if low in seen_fn:
            continue
        seen_fn.add(low)
        size_gb = round(sz_bytes / (1024 ** 3), 2)
        quant = _extract_quant_tag(fname)
        enc_path = urllib.parse.quote(rel_path, safe="/")
        alias = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(fname).stem).strip("-").lower()[:64]
        dl_txt = f" | {downloads:,} downloads" if downloads > 0 else ""
        entry = {
            "id": f"hf::{rid}::{fname}",
            "name": f"{rid} [{quant}]",
            "alias": alias or Path(fname).stem.lower(),
            "tier": quant,
            "params": quant,
            "size_gb": size_gb,
            "min_ram_gb": round(size_gb * HEADROOM_FACTOR + 1.5, 1),
            "ctx_default": DEFAULT_CTX_SIZE,
            "repo": rid,
            "filename": fname,
            "url": f"https://huggingface.co/{enc_repo}/resolve/main/{enc_path}",
            "notes": f"Hugging Face: {rid} ({fname}, {size_gb:.2f} GB{dl_txt}).",
            "downloads": downloads,
            "source": "huggingface",
        }
        if hw is not None:
            entry.update(evaluate_model_fit(entry, hw))
            if not include_oversized and not entry["fits"]:
                continue
        out.append(entry)

    # Assemble complete multi-shard GGUF sets (e.g. 00001-of-00002 + 00002-of-00002) with true summed size_gb
    for _gk, parts in shard_groups.items():
        parts.sort(key=lambda x: x["idx"])
        tot_expected = int(parts[0]["total"])
        if len(parts) != tot_expected or parts[0]["idx"] != 1:
            continue
        first_fn = parts[0]["fname"]
        total_bytes = sum(int(p["size_bytes"]) for p in parts)
        size_gb = round(total_bytes / (1024 ** 3), 2)
        quant = _extract_quant_tag(first_fn)
        clean_stem = _HF_SHARD_RE.sub("", first_fn)
        alias = re.sub(r"[^A-Za-z0-9._-]+", "-", clean_stem).strip("-").lower()[:64]
        repo_subdir = re.sub(r"[^A-Za-z0-9._-]+", "_", rid.replace("/", "_")).strip("_") or "sharded_model"
        shard_list = [
            {
                "filename": f"{repo_subdir}/{p['fname']}",
                "url": f"https://huggingface.co/{enc_repo}/resolve/main/{urllib.parse.quote(p['rel_path'], safe='/')}",
                "size_bytes": int(p["size_bytes"]),
            }
            for p in parts
        ]
        dl_txt = f" | {downloads:,} downloads" if downloads > 0 else ""
        entry = {
            "id": f"hf::{rid}::{first_fn}",
            "name": f"{rid} [{quant}, {tot_expected} shards]",
            "alias": alias or clean_stem.lower(),
            "tier": quant,
            "params": quant,
            "size_gb": size_gb,
            "min_ram_gb": round(size_gb * HEADROOM_FACTOR + 1.5, 1),
            "ctx_default": DEFAULT_CTX_SIZE,
            "repo": rid,
            "filename": shard_list[0]["filename"],
            "url": shard_list[0]["url"],
            "shard_files": shard_list,
            "notes": f"Hugging Face: {rid} ({tot_expected} shards, {size_gb:.2f} GB total{dl_txt}).",
            "downloads": downloads,
            "source": "huggingface",
        }
        if hw is not None:
            entry.update(evaluate_model_fit(entry, hw))
            if not include_oversized and not entry["fits"]:
                continue
        out.append(entry)

    out.sort(key=lambda e: (_quant_rank(e["tier"]), e["size_gb"], e["filename"].lower()))
    return out


def search_huggingface_gguf_models(
    query: str,
    hw: dict | None = None,
    sort: str = "downloads",
    limit: int = 8,
    include_oversized: bool = False,
    max_quants_per_repo: int = 2,
) -> list[dict]:
    """Search Hugging Face live and return hardware-fit-annotated single-file GGUF entries.

    If `query` is a direct `owner/repo` ID, returns all single-file quantizations in that repo.
    Otherwise searches matching GGUF repos and picks the best-ranked quantizations per repo.
    """
    q = (query or "").strip()
    if "/" in q and " " not in q and len(q.split("/")) == 2:
        return list_huggingface_repo_ggufs(q, hw=hw, include_oversized=include_oversized)

    repos = search_huggingface_gguf_repos(q, sort=sort, limit=limit)
    if not repos:
        return []

    def _fetch_one(rinfo: dict) -> list[dict]:
        try:
            items = list_huggingface_repo_ggufs(
                rinfo["repo"], hw=hw, include_oversized=include_oversized,
                downloads=rinfo["downloads"], timeout=15.0,
            )
            return items[:max(1, int(max_quants_per_repo))]
        except Exception:
            return []

    results: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(repos))) as pool:
        for batch in pool.map(_fetch_one, repos):
            results.extend(batch)
    return results


def _score_live_model_for_tier(entry: dict, tier_info: dict) -> float:
    """Rank a live-discovered Hugging Face GGUF candidate dynamically for the detected hardware tier."""
    sz = float(entry.get("size_gb") or 0.0)
    imin = float(tier_info.get("ideal_min_gb") or 2.0)
    imax = float(tier_info.get("ideal_max_gb") or 10.0)
    hmax = float(tier_info.get("hard_max_gb") or 12.0)
    if sz <= 0.4 or sz > hmax:
        return -1e9

    repo_low = str(entry.get("repo") or "").lower()
    fn_low = str(entry.get("filename") or "").lower()
    quant_up = str(entry.get("tier") or "").upper()
    org = repo_low.split("/", 1)[0] if "/" in repo_low else ""
    if _HF_NOISE_RE.search(repo_low) or _HF_NOISE_RE.search(fn_low):
        return -1e9
    # Avoid ultra-low 1-bit/2-bit/IQ3_XXS quants for auto-recommendations (poor Cline JSON/MCP tool-calling)
    if re.search(r"(?:IQ[12]_|Q2_|IQ3_XXS|IQ3_XS)", quant_up):
        return -1e9

    if imin <= sz <= imax:
        mid = (imin + imax) / 2.0
        span = max(1.0, (imax - imin) / 2.0)
        size_score = 45.0 - 8.0 * abs(sz - mid) / span + (4.0 * (sz - imin) / max(1.0, imax - imin))
    elif sz < imin:
        size_score = max(5.0, 30.0 - 5.0 * (imin - sz))
    else:
        size_score = max(10.0, 32.0 - 8.0 * (sz - imax))

    q_rank = _quant_rank(str(entry.get("tier") or ""))
    quant_score = max(0.0, 12.0 - 2.0 * q_rank)
    trust_score = 12.0 if org in _HF_TRUSTED_ORGS else 0.0
    is_moe = bool(re.search(r"[-_]a\d+b|moe", repo_low))
    moe_score = (8.0 if tier_info.get("prefer_moe") else 2.0) if is_moe else 0.0
    agent_score = 0.0
    if any(k in repo_low for k in ("coder", "devstral", "qwen", "gemma", "deepseek", "llama", "codestral", "mistral")):
        agent_score += 8.0
    if any(k in repo_low for k in ("coder", "devstral", "instruct")):
        agent_score += 4.0

    import math
    dls = max(0, int(entry.get("downloads") or 0))
    pop_score = min(15.0, math.log10(dls + 10) * 2.1)
    trend_score = min(8.0, float(entry.get("trending") or 0.0) * 0.2)
    return round(size_score + quant_score + trust_score + moe_score + agent_score + pop_score + trend_score, 2)


def discover_recommended_models_for_hardware(
    hw: dict | None,
    *,
    limit: int = 8,
    timeout: float = 12.0,
    allow_network: bool = True,
) -> tuple[dict, list[dict], bool]:
    """Live-query Hugging Face Hub (zero hard-coded model list) and rank best GGUF fits for detected hardware."""
    tier_info = classify_hardware_tier(hw)
    if not allow_network:
        fallback = get_compatible_models(hw or {}, include_oversized=False)
        return tier_info, fallback[:limit], False

    raw_repos: dict[str, dict] = {}
    queries = (("", "trendingScore", 24), ("", "downloads", 24), ("coder", "downloads", 12))

    def _q_one(args: tuple[str, str, int]) -> list[dict]:
        q_s, sort_s, lim_s = args
        try:
            return search_huggingface_gguf_repos(q_s, sort=sort_s, limit=lim_s, timeout=timeout)
        except Exception:
            return []

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for batch in pool.map(_q_one, queries):
                for r in batch:
                    rid = str(r.get("repo") or "").strip()
                    if not rid or _HF_NOISE_RE.search(rid):
                        continue
                    org = rid.lower().split("/", 1)[0] if "/" in rid else ""
                    if org not in _HF_TRUSTED_ORGS:
                        continue
                    prev = raw_repos.get(rid)
                    if prev is None or int(r.get("downloads") or 0) > int(prev.get("downloads") or 0):
                        raw_repos[rid] = r
    except Exception:
        raw_repos = {}

    if not raw_repos:
        fallback = get_compatible_models(hw or {}, include_oversized=False)
        return tier_info, fallback[:limit], False

    top_repos = sorted(
        raw_repos.values(),
        key=lambda x: (float(x.get("trending") or 0.0) * 50000 + int(x.get("downloads") or 0)),
        reverse=True,
    )[:18]

    def _inspect(rinfo: dict) -> dict | None:
        try:
            ggufs = list_huggingface_repo_ggufs(
                rinfo["repo"], hw=hw, include_oversized=True,
                downloads=int(rinfo.get("downloads") or 0), timeout=timeout,
            )
            best_e: dict | None = None
            best_sc = -1e9
            for e in ggufs:
                e["trending"] = float(rinfo.get("trending") or 0.0)
                sc = _score_live_model_for_tier(e, tier_info)
                if sc > best_sc:
                    best_sc = sc
                    best_e = e
            if best_e is not None and best_sc > 0:
                best_e["hw_score"] = best_sc
                return best_e
        except Exception:
            return None
        return None

    picked: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, max(1, len(top_repos)))) as pool:
        for res in pool.map(_inspect, top_repos):
            if res is not None:
                picked.append(res)

    picked.sort(key=lambda e: (float(e.get("hw_score") or 0.0), int(e.get("downloads") or 0)), reverse=True)
    picked = picked[:max(1, int(limit))]
    if picked:
        picked[0]["best_match"] = True
        return tier_info, picked, True
    fallback = get_compatible_models(hw or {}, include_oversized=False)
    return tier_info, fallback[:limit], False


def resolve_user_gguf_input(raw_input: str, hw: dict | None = None) -> dict:
    """Resolve a user-supplied local .gguf path, direct .gguf URL, Hugging Face repo URL, or owner/repo ID."""
    s = (raw_input or "").strip().strip('"').strip("'")
    if not s:
        raise ValueError("Enter a .gguf file path, direct download URL, or Hugging Face owner/repo.")
    local_p = Path(s)
    if local_p.is_file() and local_p.suffix.lower() == ".gguf":
        return {
            "source": "local_file",
            "local_path": str(local_p.resolve()),
            "filename": local_p.name,
            "name": _strip_shard_suffix(local_p.stem),
            "alias": _strip_shard_suffix(local_p.stem),
            "size_gb": round(local_p.stat().st_size / (1024 ** 3), 2),
        }
    m_hf_repo = re.match(r"^https?://(?:www\.)?huggingface\.co/([^/\s]+/[^/\s?#]+?)(?:/tree/[^/\s?#]+)?/?$", s, re.I)
    if m_hf_repo or ("/" in s and " " not in s and not s.lower().startswith(("http://", "https://")) and len(s.split("/")) == 2):
        rid = m_hf_repo.group(1) if m_hf_repo else s
        ggufs = list_huggingface_repo_ggufs(rid, hw=hw, include_oversized=True)
        if not ggufs:
            raise ValueError(f"No GGUF model files found in Hugging Face repo '{rid}'.")
        tier_info = classify_hardware_tier(hw)
        fitting = [g for g in ggufs if float(g.get("size_gb") or 0.0) <= float(tier_info["hard_max_gb"])]
        return dict((fitting or ggufs)[0])
    if s.lower().startswith(("http://", "https://")):
        fname = Path(urllib.parse.urlparse(s).path).name or "model.gguf"
        if not fname.lower().endswith(".gguf"):
            fname += ".gguf"
        return {
            "source": "direct_url",
            "filename": fname,
            "url": s,
            "name": _strip_shard_suffix(Path(fname).stem),
            "alias": _strip_shard_suffix(Path(fname).stem),
            "size_gb": 0.0,
        }
    raise ValueError("Input must be an existing .gguf file path, direct .gguf URL, or Hugging Face owner/repo.")


def _asset_pattern(backend: str = "vulkan", os_name: str | None = None, arch: str = "x64") -> re.Pattern[str]:
    sys_name = (os_name or platform.system()).lower()
    bk = (backend or "vulkan").strip().lower()
    if "win" in sys_name:
        variant = "cpu" if bk == "cpu" else "vulkan"
        return re.compile(rf"^llama-b\d+-bin-win-{re.escape(variant)}-{re.escape(arch)}\.zip$", re.I)
    if "darwin" in sys_name or "mac" in sys_name:
        return re.compile(rf"^llama-b\d+-bin-macos-{re.escape(arch)}\.(zip|tar\.gz)$", re.I)
    return re.compile(rf"^llama-b\d+-bin-ubuntu-{re.escape(arch)}\.(zip|tar\.gz)$", re.I)


def resolve_llama_release_asset(
    backend: str = "vulkan",
    releases: list[dict] | None = None,
    os_name: str | None = None,
    arch: str = "x64",
) -> tuple[str, str, str]:
    """Find newest ggml-org/llama.cpp release containing a matching portable binary archive.

    Scans recent releases rather than /releases/latest because version tags like v1.1.0
    may contain only nightly-tag.txt while binaries live on rolling bNNNNN releases.
    """
    if releases is None:
        releases = si.http_get_json(
            "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=12",
            headers=_UA,
            timeout=20,
        )

    pat = _asset_pattern(backend=backend, os_name=os_name, arch=arch)
    fallback_pat = _asset_pattern(backend="cpu", os_name=os_name, arch=arch)

    for rel in releases or []:
        if rel.get("draft"):
            continue
        for a in rel.get("assets") or []:
            name = str(a.get("name") or "")
            url = str(a.get("browser_download_url") or "")
            if url and pat.search(name):
                return str(rel.get("tag_name") or ""), name, url

    if backend != "cpu":
        for rel in releases or []:
            if rel.get("draft"):
                continue
            for a in rel.get("assets") or []:
                name = str(a.get("name") or "")
                url = str(a.get("browser_download_url") or "")
                if url and fallback_pat.search(name):
                    return str(rel.get("tag_name") or ""), name, url

    raise RuntimeError(f"No matching llama.cpp portable binary asset found for {os_name or platform.system()}/{arch}/{backend}.")


def _download_file(
    url: str,
    dest: Path,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: int = 30,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if IS_WINDOWS and si._is_external_https(url) and si._find_system_curl():
        return si._curl_download_file(
            url, dest, headers=_UA, progress_cb=progress_cb,
            cancel_event=cancel_event, timeout=max(1800, int(timeout) * 40),
        )
    part = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers=_UA)
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            with part.open("wb") as fh:
                while True:
                    if cancel_event and cancel_event.is_set():
                        raise RuntimeError("Download cancelled by user.")
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if progress_cb:
                        progress_cb(done, total)
        part.replace(dest)
        return dest
    except Exception:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        if si._is_external_https(url) and si._find_system_curl():
            return si._curl_download_file(
                url, dest, headers=_UA, progress_cb=progress_cb,
                cancel_event=cancel_event, timeout=max(1800, int(timeout) * 40),
            )
        raise


def register_portable_ddg_mcp(portable_root: Path, data_dir: Path | None = None) -> Path:
    """Wire Cline's 'duckduckgo' MCP entry to the portable venv executable.

    Non-destructively preserves the existing 'disabled' flag (default True when newly added)
    so the Console Web Search ON/OFF toggle remains the sole authority for enabling search.
    """
    base = data_dir if data_dir is not None else _hp.get_portable_cline_data_dir(portable_root)
    mcp_path = base / "settings" / "cline_mcp_settings.json"
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict = {}
    if mcp_path.is_file():
        try:
            doc = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {}
    servers = doc.setdefault("mcpServers", {})
    existing = servers.get("duckduckgo") if isinstance(servers.get("duckduckgo"), dict) else {}
    was_disabled = bool(existing.get("disabled", True))

    exe = ddg_mcp_exe(portable_root)
    if exe.is_file():
        cmd = str(exe)
        args: list[str] = []
    else:
        cmd = str(ddg_venv_python(portable_root))
        args = ["-m", "duckduckgo_mcp_server.server"]

    servers["duckduckgo"] = {
        "command": cmd,
        "args": args,
        "disabled": was_disabled,
        "autoApprove": list(existing.get("autoApprove") or ["search", "fetch_content"]),
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _find_python_for_venv(portable_root: Path | None = None) -> str:
    py = _hp.find_portable_python(portable_root, require_venv=True)
    if py:
        return py
    raise RuntimeError(
        "Python with 'venv' support is required to set up Portable DuckDuckGo MCP. "
        "Install portable 'Thonny' on the Software tab first."
    )


class _CurledPyPIRelay:
    """Loopback-only (127.0.0.1) PEP 503 PyPI HTTP relay backed by Windows Schannel curl.exe.

    Allows `pip install` inside a portable venv to fetch packages from PyPI reliably on
    antivirus-protected Windows machines where direct Python TLS hits WinError 10054.
    Strictly restricted to pypi.org/simple/ and files.pythonhosted.org/.
    """

    def __init__(self) -> None:
        self._srv: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def __enter__(self) -> "_CurledPyPIRelay":
        relay = self

        def _fetch_relay_bytes(upstream: str, headers: dict | None = None, timeout: float = 30.0) -> bytes:
            try:
                return si._curl_get_bytes(upstream, headers=headers, timeout=timeout)
            except Exception:
                req = urllib.request.Request(upstream, headers=headers or {"User-Agent": si._BROWSER_UA})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.read()

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                path = (self.path or "").split("?", 1)[0]
                try:
                    if path.startswith("/simple/"):
                        upstream = "https://pypi.org" + path
                        body = _fetch_relay_bytes(upstream, headers={"Accept": "text/html"}, timeout=30.0)
                        rewritten = body.replace(
                            b"https://files.pythonhosted.org/",
                            f"http://127.0.0.1:{relay.port}/files/".encode("ascii"),
                        )
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(rewritten)))
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(rewritten)
                        self.wfile.flush()
                    elif path.startswith("/files/"):
                        upstream = "https://files.pythonhosted.org/" + path[len("/files/"):]
                        body = _fetch_relay_bytes(upstream, timeout=180.0)
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(body)
                        self.wfile.flush()
                    else:
                        self.send_error(404)
                except OSError:
                    return
                except Exception as ex:
                    try:
                        msg = f"Relay fetch failed: {ex}".encode("utf-8", errors="replace")
                        self.send_response(502)
                        self.send_header("Content-Type", "text/plain; charset=utf-8")
                        self.send_header("Content-Length", str(len(msg)))
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(msg)
                    except OSError:
                        return

            def log_message(self, *_args) -> None:
                return

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._srv.server_address[1])
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        if self._srv is not None:
            try:
                self._srv.shutdown()
                self._srv.server_close()
            except Exception:
                pass
            self._srv = None


def _pip_install_via_av_safe_transport(vpy: str, package: str, timeout: int = 240) -> subprocess.CompletedProcess:
    """Run pip install via loopback curl PyPI relay on Windows, with direct pip fallback."""
    if IS_WINDOWS and si._find_system_curl():
        with _CurledPyPIRelay() as relay:
            res = subprocess.run(
                [
                    vpy, "-m", "pip", "install", "--upgrade", "--quiet", "--disable-pip-version-check",
                    "--timeout", "60",
                    "--index-url", f"http://127.0.0.1:{relay.port}/simple",
                    "--trusted-host", "127.0.0.1",
                    package,
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, creationflags=_NO_WIN,
            )
            if res.returncode == 0:
                return res
    return subprocess.run(
        [vpy, "-m", "pip", "install", "--upgrade", "--quiet", "--disable-pip-version-check", "--timeout", "60", package],
        stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=_NO_WIN,
    )



def install_portable_llm_bundle(
    portable_root: Path,
    log: Callable[[str], None],
    backend: str = "auto",
    data_dir: Path | None = None,
) -> dict:
    """Install portable llama-server + isolated DuckDuckGo MCP venv under <Target>\\PortableLLM\\."""
    root = Path(portable_root)
    hw = detect_host_hardware(root)
    eff_backend = hw["recommended_backend"] if backend == "auto" else backend
    if not IS_WINDOWS:
        eff_backend = "cpu"

    gpu_txt = ", ".join(f"{g['name']} ({g['vram_total_gb']} GB)" for g in (hw.get("gpus") or [])) or f"{hw['gpu_name']} ({hw['vram_total_gb']} GB)"
    log(f"  [*] Host hardware: {hw['ram_total_gb']} GB RAM | GPUs: {gpu_txt} -> backend={eff_backend}")
    tag, asset_name, url = resolve_llama_release_asset(backend=eff_backend, arch=hw["arch"])
    log(f"  [*] Downloading llama.cpp {tag} ({asset_name})...")

    pkg_dir = portable_llm_dir(root)
    pkg_dir.mkdir(parents=True, exist_ok=True)
    models_dir(root).mkdir(parents=True, exist_ok=True)
    archive = pkg_dir / asset_name

    last_pct = [-1]

    def _prog(done: int, total: int) -> None:
        if total > 0:
            pct = int(done * 100 / total)
            if pct >= last_pct[0] + 20 or pct == 100:
                last_pct[0] = pct
                log(f"      ... {pct}% ({done / 1048576:.1f} / {total / 1048576:.1f} MB)")

    _download_file(url, archive, progress_cb=_prog)
    stop_portable_llm(root)

    dest_llama = llama_dir(root)
    if dest_llama.exists():
        shutil.rmtree(dest_llama, ignore_errors=True)
    dest_llama.mkdir(parents=True, exist_ok=True)
    if str(archive).lower().endswith((".tar.gz", ".tgz")):
        import tarfile
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(dest_llama)
    else:
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(dest_llama)
    try:
        archive.unlink()
    except OSError:
        pass

    exe = llama_server_exe(root)
    if not exe.is_file():
        target_name = "llama-server.exe" if IS_WINDOWS else "llama-server"
        found_bin = next((p for p in dest_llama.rglob(target_name) if p.is_file()), None)
        if found_bin is not None:
            for item in list(found_bin.parent.iterdir()):
                dst_item = dest_llama / item.name
                if not dst_item.exists():
                    shutil.move(str(item), str(dst_item))
            exe = llama_server_exe(root)
    if not exe.is_file():
        raise RuntimeError(f"llama-server binary not found after extracting {asset_name}.")
    if not IS_WINDOWS:
        try:
            os.chmod(exe, 0o755)
        except OSError:
            pass
    log(f"  [PASS] Extracted portable llama-server ({tag}) -> {exe}")

    venv = ddg_venv_dir(root)
    ddg_ok = False
    try:
        py_host = _find_python_for_venv(root)
        if not ddg_venv_python(root).is_file():
            log(f"  [*] Creating portable Python venv for DuckDuckGo MCP -> {venv}")
            res = subprocess.run(
                [py_host, "-m", "venv", str(venv)],
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120, creationflags=_NO_WIN,
            )
            if res.returncode != 0:
                raise RuntimeError((res.stderr or res.stdout or "venv creation failed").strip()[:220])
        vpy = str(ddg_venv_python(root))
        log("  [*] Installing duckduckgo-mcp-server into portable venv...")
        res2 = _pip_install_via_av_safe_transport(vpy, "duckduckgo-mcp-server", timeout=240)
        if res2.returncode != 0:
            raise RuntimeError((res2.stderr or res2.stdout or "pip install failed").strip()[:240])
        mcp_file = register_portable_ddg_mcp(root, data_dir=data_dir)
        ddg_ok = True
        log(f"  [PASS] Portable DuckDuckGo MCP ready and wired in {mcp_file}")
    except Exception as ex:
        log(f"  [WARN] Portable DuckDuckGo MCP setup warning: {ex}")

    man = save_manifest(root, {"llama_tag": tag, "backend": eff_backend, "ddg_installed": ddg_ok})
    log(f"  [PASS] Portable LLM bundle installed ({man.name}). Click 'Models' to pull a GGUF model.")
    return load_manifest(root)


_SHARD_RE = re.compile(r"-(\d{5})-of-(\d{5})$", re.I)


def _strip_shard_suffix(stem: str) -> str:
    return _SHARD_RE.sub("", stem)


def list_downloaded_models(portable_root: Path) -> list[dict]:
    """List local .gguf files inside <Target>\\LocalLLM\\models\\ (including nested & sharded GGUFs)."""
    mdir = models_dir(portable_root)
    if not mdir.is_dir():
        return []
    by_fname = {m["filename"].lower(): m for m in MODEL_CATALOG}
    out: list[dict] = []
    for p in sorted(mdir.rglob("*.gguf"), key=lambda x: str(x.relative_to(mdir)).lower()):
        if "mmproj" in p.name.lower():
            continue
        m_sh = _SHARD_RE.search(p.stem)
        if m_sh and int(m_sh.group(1)) > 1:
            continue
        rel_name = str(p.relative_to(mdir)).replace("\\", "/")
        clean_stem = _strip_shard_suffix(p.stem)
        meta = by_fname.get(p.name.lower(), {})
        total_bytes = p.stat().st_size
        if m_sh:
            pref = clean_stem.lower() + "-"
            total_bytes = sum(
                sib.stat().st_size
                for sib in p.parent.glob("*.gguf")
                if sib.name.lower().startswith(pref)
            )
        out.append({
            "filename": rel_name,
            "path": str(p),
            "size_gb": round(total_bytes / (1024 ** 3), 2),
            "alias": meta.get("alias") or clean_stem,
            "name": meta.get("name") or clean_stem,
            "ctx_default": int(meta.get("ctx_default") or DEFAULT_CTX_SIZE),
        })
    return out


def download_gguf_model(
    model_entry: dict,
    portable_root: Path,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Stream a single-file or multi-shard GGUF model from Hugging Face into <Target>\\LocalLLM\\models\\."""
    mdir = models_dir(portable_root)
    mdir.mkdir(parents=True, exist_ok=True)
    shards = model_entry.get("shard_files")
    if isinstance(shards, list) and len(shards) > 1:
        total_all = sum(max(0, int(s.get("size_bytes") or 0)) for s in shards)
        done_prev = 0
        first_dest: Path | None = None
        for sh in shards:
            rel_fn = str(sh.get("filename") or "").strip()
            sh_url = str(sh.get("url") or "").strip()
            sh_sz = max(0, int(sh.get("size_bytes") or 0))
            dest_s = mdir / rel_fn
            dest_s.parent.mkdir(parents=True, exist_ok=True)
            if first_dest is None:
                first_dest = dest_s

            def _sh_prog(d_cur: int, t_cur: int, base=done_prev, tot=total_all) -> None:
                if progress_cb:
                    progress_cb(base + d_cur, tot if tot > 0 else (base + t_cur))

            _download_file(sh_url, dest_s, progress_cb=_sh_prog, cancel_event=cancel_event, timeout=45)
            done_prev += dest_s.stat().st_size if dest_s.is_file() else sh_sz
        dest = first_dest or (mdir / str(model_entry["filename"]))
    else:
        dest = mdir / str(model_entry["filename"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        _download_file(str(model_entry["url"]), dest, progress_cb=progress_cb, cancel_event=cancel_event, timeout=45)
    rel_active = str(dest.relative_to(mdir)).replace("\\", "/") if dest.is_relative_to(mdir) else dest.name
    man = load_manifest(portable_root)
    if not man.get("active_model"):
        save_manifest(portable_root, {
            "active_model": rel_active,
            "active_alias": model_entry.get("alias") or _strip_shard_suffix(dest.stem),
            "ctx_size": int(model_entry.get("ctx_default") or DEFAULT_CTX_SIZE),
        })
    return dest


def import_local_gguf_model(src_gguf: str | Path, portable_root: Path) -> Path:
    """Copy a user-selected local .gguf (plus sibling shards if sharded) into <Target>\\LocalLLM\\models\\."""
    src = Path(src_gguf).resolve()
    if not src.is_file() or src.suffix.lower() != ".gguf":
        raise FileNotFoundError(f"Selected file is not a valid .gguf model: {src}")
    mdir = models_dir(portable_root).resolve()
    mdir.mkdir(parents=True, exist_ok=True)
    if src.is_relative_to(mdir):
        return src
    m_sh = _SHARD_RE.search(src.stem)
    if m_sh:
        base_stem = _strip_shard_suffix(src.stem)
        sub = mdir / re.sub(r"[^A-Za-z0-9._-]+", "_", base_stem).strip("_")
        sub.mkdir(parents=True, exist_ok=True)
        pref = base_stem.lower() + "-"
        first_dst: Path | None = None
        for sib in sorted(src.parent.glob("*.gguf"), key=lambda x: x.name.lower()):
            if sib.name.lower().startswith(pref):
                d = sub / sib.name
                if not d.exists() or d.stat().st_size != sib.stat().st_size:
                    shutil.copy2(sib, d)
                if first_dst is None or "-00001-of-" in sib.name.lower():
                    first_dst = d
        return first_dst or (sub / src.name)
    dst = mdir / src.name
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)
    return dst


def set_active_model(portable_root: Path, filename: str, alias: str = "", ctx_size: int | None = None) -> dict:
    p = models_dir(portable_root) / filename
    if not p.is_file():
        raise FileNotFoundError(f"Model file not found: {p}")
    updates: dict = {"active_model": p.name, "active_alias": alias or p.stem}
    if ctx_size:
        updates["ctx_size"] = int(ctx_size)
    save_manifest(portable_root, updates)
    return load_manifest(portable_root)


def delete_downloaded_model(portable_root: Path, filename: str) -> None:
    p = models_dir(portable_root) / filename
    man = load_manifest(portable_root)
    if man.get("active_model") == filename and is_portable_llm_running(portable_root):
        stop_portable_llm(portable_root)
    if p.is_file():
        p.unlink()
    if man.get("active_model") == filename:
        rem = list_downloaded_models(portable_root)
        save_manifest(portable_root, {
            "active_model": rem[0]["filename"] if rem else "",
            "active_alias": rem[0]["alias"] if rem else "",
        })


def _read_pid(portable_root: Path) -> int:
    pf = pid_file_path(portable_root)
    if pf.is_file():
        try:
            return int(pf.read_text(encoding="utf-8").strip())
        except Exception:
            pass
    return 0


def is_portable_llm_running(portable_root: Path, port: int | None = None) -> bool:
    man = load_manifest(portable_root)
    eff_port = int(port or man.get("port") or DEFAULT_PORT)
    return _test_tcp("127.0.0.1", eff_port, timeout=0.45)


def is_portable_llm_ready(portable_root: Path, port: int | None = None, timeout: float = 1.5) -> bool:
    """Return True when llama-server is listening AND responds HTTP 200 on /health or /v1/models."""
    man = load_manifest(portable_root)
    eff_port = int(port or man.get("port") or DEFAULT_PORT)
    if not _test_tcp("127.0.0.1", eff_port, timeout=0.45):
        return False
    for path in ("/health", "/v1/models"):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{eff_port}{path}", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if int(getattr(resp, "status", 200)) == 200:
                    return True
        except Exception:
            continue
    return False


def _win32_find_pids_by_exe(exe_path: Path) -> list[int]:
    """Return running PIDs whose full executable image path matches exe_path (pure Win32 ctypes)."""
    if not IS_WINDOWS:
        return []
    try:
        target_full = os.path.normcase(os.path.normpath(str(exe_path.resolve())))
        target_name = os.path.normcase(exe_path.name)
    except Exception:
        return []
    if not target_name:
        return []
    # Use a dedicated kernel32 handle so argtypes never pollute the process-global ctypes.windll.kernel32 singleton.
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32), ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260),
        ]

    k32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32FirstW.restype = ctypes.c_int
    k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.restype = ctypes.c_int
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    k32.QueryFullProcessImageNameW.restype = ctypes.c_int
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int

    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return []
    hits: list[int] = []
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if os.path.normcase(pe.szExeFile) == target_name:
                pid = int(pe.th32ProcessID)
                h = k32.OpenProcess(0x1000, 0, pid)
                if h:
                    try:
                        buf = ctypes.create_unicode_buffer(1024)
                        size = ctypes.c_uint32(len(buf))
                        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                            if os.path.normcase(os.path.normpath(buf.value)) == target_full:
                                hits.append(pid)
                    finally:
                        k32.CloseHandle(h)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    except Exception:
        pass
    finally:
        k32.CloseHandle(snap)
    return sorted(set(hits))


def _win32_terminate_pid(pid: int, wait_ms: int = 3000) -> bool:
    """Force-terminate a Windows process directly via Win32 TerminateProcess (zero subprocess dependency)."""
    if not IS_WINDOWS or int(pid or 0) <= 0:
        return False
    if not _hp._is_pid_alive(int(pid)):
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.TerminateProcess.restype = ctypes.c_int
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.WaitForSingleObject.restype = ctypes.c_uint32
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int
    h = k32.OpenProcess(0x0001 | 0x00100000, 0, int(pid))
    if not h:
        return not _hp._is_pid_alive(int(pid))
    try:
        k32.TerminateProcess(h, 1)
        k32.WaitForSingleObject(h, int(wait_ms))
    finally:
        k32.CloseHandle(h)
    return not _hp._is_pid_alive(int(pid))


def is_portable_llm_process_alive(portable_root: Path) -> bool:
    """Return True if the PID stored in LocalLLM\\server.pid is still alive."""
    pid = _read_pid(Path(portable_root))
    return bool(pid > 0 and _hp._is_pid_alive(pid))


def find_managed_llama_pids(portable_root: Path, port: int | None = None) -> list[int]:
    """Find running PIDs belonging to this workspace's managed LocalLLM (llama-server.exe)."""
    root = Path(portable_root)
    pids: set[int] = set()
    pid = _read_pid(root)
    if pid > 0 and _hp._is_pid_alive(pid):
        pids.add(pid)
    if IS_WINDOWS:
        exe_pids = _win32_find_pids_by_exe(llama_server_exe(root))
        if exe_pids:
            if port is None or _test_tcp("127.0.0.1", int(port), timeout=0.35):
                pids.update(exe_pids)
            else:
                try:
                    man_port = int(load_manifest(root).get("port") or 0)
                except Exception:
                    man_port = 0
                if man_port and man_port == int(port):
                    pids.update(exe_pids)
    else:
        try:
            res = subprocess.run(
                ["pgrep", "-f", str(llama_server_exe(root))],
                capture_output=True, text=True, timeout=2.0,
            )
            for ln in (res.stdout or "").splitlines():
                if ln.strip().isdigit():
                    pids.add(int(ln.strip()))
        except Exception:
            pass
    return sorted(pids)


def is_managed_portable_llm_running(portable_root: Path, port: int | None = None) -> bool:
    """Return True when this workspace's managed LocalLLM llama-server process is currently running."""
    return bool(find_managed_llama_pids(portable_root, port=port))


_LLAMA_FLAGS_CACHE: dict[str, set[str]] = {}
LOCAL_CTX_TIERS: tuple[int, ...] = (16384, 32768, 65536, 98304, 131072, 196608, 262144)


def _detect_llama_server_flags(exe: Path) -> set[str]:
    """Detect supported memory-optimization flags from `llama-server --help` (cached per binary path)."""
    key = str(exe)
    if key in _LLAMA_FLAGS_CACHE:
        return _LLAMA_FLAGS_CACHE[key]
    supported: set[str] = set()
    ok_probe = False
    try:
        sub_env = _hp.clean_subprocess_env()
        with _hp.isolated_child_dll_dir():
            res = subprocess.run(
                [str(exe), "--help"],
                cwd=str(exe.parent),
                env=sub_env,
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="ignore",
                timeout=15, creationflags=_NO_WIN,
            )
        txt = (res.stdout or "") + "\n" + (res.stderr or "")
        ok_probe = (res.returncode == 0 and len(txt) > 200)
        for flag in ("--flash-attn", "--cache-type-k", "--cache-type-v", "--fit", "--no-reasoning-preserve", "--models-preset", "--load-mode", "--no-mmap"):
            if flag in txt:
                supported.add(flag)
    except Exception:
        pass
    if supported or ok_probe:
        _LLAMA_FLAGS_CACHE[key] = supported
    return supported


def compute_local_ctx_limits(
    hw: dict | None,
    model_size_gb: float = 0.0,
    n_ctx_train: int = 0,
) -> tuple[int, int]:
    """Compute safe (initial_ctx, max_safe_ctx) for managed LocalLLM, keeping startup lean on low-end & hybrid hardware."""
    h = hw or {}
    ram_tot = float(h.get("ram_total_gb") or 16.0)
    vram_tot = float(h.get("vram_total_gb") or h.get("vram_gb") or 0.0)
    msz = max(float(model_size_gb or 0.0), 2.5)
    vram_headroom = (vram_tot - msz) if vram_tot >= 3.5 else -1.0
    total_headroom = (ram_tot + vram_tot) - max(msz, 4.0)
    if vram_headroom >= 8.0:
        # Pure GPU fit with generous VRAM headroom -> fast prefill even at 65k
        init_c, max_c = 65536, 131072
    elif vram_headroom >= 2.5:
        # Pure GPU fit on mid-range VRAM -> stay 100% in VRAM at 32k, expand up to 65k if needed
        init_c, max_c = 32768, 65536
    elif total_headroom >= 32.0:
        # Hybrid CPU+GPU offload with ample RAM -> start lean at 32k for fast prefill, expand up to 131k on demand
        init_c, max_c = 32768, 131072
    elif total_headroom >= 16.0:
        # Hybrid CPU+GPU offload -> start lean at 32k so more layers stay in VRAM and cold prefill is faster
        init_c, max_c = 32768, 98304
    elif total_headroom >= 8.0:
        init_c, max_c = 24576, 49152
    else:
        # Low-end 4-8 GB laptops -> keep initial KV cache compact (16k)
        init_c, max_c = 16384, 32768
    if int(n_ctx_train or 0) > 0:
        cap = max(8192, int(n_ctx_train))
        init_c = min(init_c, cap)
        max_c = min(max_c, cap)
    return int(init_c), int(max(init_c, max_c))


def resolve_effective_load_mode(
    hw: dict | None,
    model_size_gb: float = 0.0,
    user_load_mode: str = "auto",
) -> str:
    """Return 'none' (no-mmap) for hybrid CPU+GPU offload or explicit user override, else 'mmap'."""
    mode = (user_load_mode or "auto").strip().lower()
    if mode in ("none", "no-mmap"):
        return "none"
    if mode == "mmap":
        return "mmap"
    h = hw or {}
    vram_free = float(h.get("vram_free_gb") or h.get("vram_total_gb") or h.get("vram_gb") or 0.0)
    # Only use --load-mode none / --no-mmap when a GPU is present AND the model spills over VRAM onto CPU RAM
    if vram_free >= 2.0 and float(model_size_gb or 0.0) > (vram_free * 0.85):
        return "none"
    return "mmap"


def _parse_ctx_from_args(args: list) -> int:
    for i, tok in enumerate(args or []):
        s = str(tok or "").strip()
        if s in ("--ctx-size", "-c") and i + 1 < len(args):
            try:
                return int(str(args[i + 1]).strip())
            except ValueError:
                pass
        if s.startswith("--ctx-size="):
            try:
                return int(s.split("=", 1)[1].strip())
            except ValueError:
                pass
    return 0


def get_running_model_ctx_meta(port: int, model_id: str = "", timeout: float = 1.5) -> tuple[int, int]:
    """Query running local llama-server for (live_n_ctx, n_ctx_train) across single-model and router-preset modes."""
    live_ctx, train_ctx = 0, 0
    want = (model_id or "").strip().lower()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{int(port)}/v1/models", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8", errors="replace"))
        items = [x for x in (doc.get("data") or []) if isinstance(x, dict)]
        if want:
            items.sort(key=lambda x: 0 if str(x.get("id") or "").strip().lower() == want else 1)
        for item in items:
            meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
            if meta:
                live_ctx = int(meta.get("n_ctx") or live_ctx or 0)
                train_ctx = int(meta.get("n_ctx_train") or train_ctx or 0)
            if live_ctx <= 0 and isinstance(item.get("status"), dict):
                live_ctx = _parse_ctx_from_args(item["status"].get("args") or []) or live_ctx
            if train_ctx <= 0 and item.get("context_length"):
                train_ctx = int(item.get("context_length") or 0)
            if live_ctx > 0:
                break
    except Exception:
        pass
    if live_ctx <= 0:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{int(port)}/props", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            live_ctx = int(((doc.get("default_generation_settings") or {}).get("n_ctx")) or 0)
        except Exception:
            pass
    return live_ctx, train_ctx


def write_models_preset_ini(
    portable_root: Path,
    *,
    active_alias: str = "",
    ctx_size: int = DEFAULT_CTX_SIZE,
    sup_flags: set[str] | None = None,
    gpu_device: str = "",
    gpus: list[dict] | None = None,
    load_mode: str = "mmap",
) -> tuple[Path, list[dict]]:
    """Generate LocalLLM\\models_preset.ini exposing ALL local GGUFs (including nested subfolders & shards) on /v1/models."""
    root = Path(portable_root)
    local_models = list_downloaded_models(root)
    sup = sup_flags or set()
    dev_args = build_llama_device_args(gpu_device, gpus)

    lines = [
        "version = 1",
        "",
        "[*]",
        f"ctx-size = {int(ctx_size or DEFAULT_CTX_SIZE)}",
        "parallel = 1",
        "jinja = true",
    ]
    if "--flash-attn" in sup:
        lines.append("flash-attn = on")
    if "--cache-type-k" in sup and "--cache-type-v" in sup:
        lines.append("cache-type-k = q8_0")
        lines.append("cache-type-v = q8_0")
    if "--fit" in sup:
        lines.append("fit = on")
    if "--no-reasoning-preserve" in sup:
        lines.append("no-reasoning-preserve = true")
    if (load_mode or "").strip().lower() == "none":
        if "--load-mode" in sup:
            lines.append("load-mode = none")
        elif "--no-mmap" in sup:
            lines.append("no-mmap = true")

    i = 0
    while i < len(dev_args):
        flag = dev_args[i]
        val = dev_args[i + 1] if (i + 1 < len(dev_args)) else ""
        if flag == "--device" and val:
            lines.append(f"device = {val}")
            i += 2
        elif flag == "--split-mode" and val:
            lines.append(f"split-mode = {val}")
            i += 2
        elif flag in ("-ngl", "--n-gpu-layers") and val:
            lines.append(f"n-gpu-layers = {val}")
            i += 2
        else:
            i += 1

    # Put active model first so default ordering matches the configured active model
    want = (active_alias or "").strip().lower()
    ordered = sorted(
        local_models,
        key=lambda m: (0 if str(m.get("alias") or "").strip().lower() == want else 1, str(m.get("filename") or "").lower()),
    )
    used_sections: set[str] = set()
    for m in ordered:
        sec = re.sub(r"[\r\n\[\]]+", "_", str(m.get("alias") or Path(str(m.get("filename") or "model")).stem)).strip() or "model"
        base_sec = sec
        n = 2
        while sec.lower() in used_sections:
            sec = f"{base_sec}-{n}"
            n += 1
        used_sections.add(sec.lower())
        lines.extend(["", f"[{sec}]", f"model = {m['path']}"])

    p = models_preset_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p, ordered


def get_last_llama_load_error(portable_root: Path | None = None) -> str:
    """Return the most recent concise model-loading error from LocalLLM\\llama-server.log (or '')."""
    root = Path(portable_root) if portable_root else _IDE_ROOT
    lp = server_log_path(root)
    if not lp.is_file():
        return ""
    try:
        tail = lp.read_text(encoding="utf-8", errors="ignore")[-8192:]
    except OSError:
        return ""
    best = ""
    for line in reversed(tail.splitlines()):
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        if any(k in low for k in (
            "unknown pre-tokenizer", "unknown model architecture", "error loading model",
            "out of memory", "failed to allocate", "not enough memory",
        )):
            best = re.sub(r"^\[\d+\]\s*[\d.]+\s*[EIW]\s*", "", s).strip()[:240]
            if "unknown pre-tokenizer" in low or "unknown model architecture" in low:
                best += " (update LocalLLM llama-server to a newer build)"
            break
    return best


def unload_loaded_llama_models(
    port: int,
    *,
    exclude_model: str = "",
    wait_sec: float = 12.0,
) -> list[str]:
    """Unload all currently loaded/loading models on a localhost llama-server router and wait until freed."""
    origin = f"http://127.0.0.1:{int(port)}"
    excl = (exclude_model or "").strip().lower()

    def _list_states() -> dict[str, str]:
        try:
            req = urllib.request.Request(f"{origin}/v1/models", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            out: dict[str, str] = {}
            for item in (doc.get("data") or []):
                if isinstance(item, dict) and item.get("id"):
                    st = (item.get("status") or {}).get("value") if isinstance(item.get("status"), dict) else ""
                    out[str(item["id"])] = str(st or "").strip().lower()
            return out
        except Exception:
            return {}

    states = _list_states()
    to_unload = [
        mid for mid, st in states.items()
        if st in ("loaded", "loading") and (not excl or mid.lower() != excl)
    ]
    unloaded: list[str] = []
    for mid in to_unload:
        try:
            req = urllib.request.Request(
                f"{origin}/models/unload",
                data=json.dumps({"model": mid}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                if 200 <= int(getattr(resp, "status", 200)) < 300:
                    unloaded.append(mid)
        except Exception:
            continue
    if unloaded:
        dl = time.time() + max(0.5, float(wait_sec))
        while time.time() < dl:
            cur = _list_states()
            if all(cur.get(mid, "unloaded") not in ("loaded", "loading") for mid in unloaded):
                break
            time.sleep(0.25)
    return unloaded


def load_llama_model(
    port: int,
    model_id: str,
    *,
    portable_root: Path | None = None,
    wait_sec: float = 240.0,
) -> tuple[bool, str]:
    """Explicitly load a model on a localhost llama-server router and wait until loaded (or return exact log error)."""
    mid = (model_id or "").strip()
    if not mid:
        return False, "Model ID is blank."
    origin = f"http://127.0.0.1:{int(port)}"
    try:
        req = urllib.request.Request(
            f"{origin}/models/load",
            data=json.dumps({"model": mid}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            if not (200 <= int(getattr(resp, "status", 200)) < 300):
                return False, f"HTTP {resp.status} loading '{mid}'."
    except Exception as ex:
        hint = get_last_llama_load_error(portable_root)
        return False, f"Failed to load '{mid}': {hint or ex}"

    dl = time.time() + max(2.0, float(wait_sec))
    saw_loading = False
    while time.time() < dl:
        try:
            req_s = urllib.request.Request(f"{origin}/v1/models", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req_s, timeout=2.5) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            st_val = ""
            for item in (doc.get("data") or []):
                if isinstance(item, dict) and str(item.get("id") or "").strip().lower() == mid.lower():
                    st_val = str(((item.get("status") or {}).get("value")) or "").strip().lower()
                    break
            if st_val == "loaded":
                return True, f"Loaded '{mid}' on LocalLLM :{port}."
            if st_val == "loading":
                saw_loading = True
            elif saw_loading and st_val in ("unloaded", "failed", "error"):
                hint = get_last_llama_load_error(portable_root)
                return False, f"Model '{mid}' failed to load: {hint or st_val}"
        except Exception:
            pass
        time.sleep(0.5)
    hint = get_last_llama_load_error(portable_root)
    return False, f"Timed out loading '{mid}': {hint or 'still loading'}"


def start_portable_llm(
    portable_root: Path,
    model_filename: str | None = None,
    port: int | None = None,
    ctx_size: int | None = None,
    gpu_device: str | None = None,
    on_spawned: Callable[[], None] | None = None,
) -> str:
    """Start portable llama-server silently bound to 127.0.0.1 with --jinja tool-calling and selected GPU."""
    root = Path(portable_root)
    exe = llama_server_exe(root)
    if not exe.is_file():
        raise RuntimeError("Portable llama-server is not installed yet. Check it and click Install / Update.")

    man = load_manifest(root)
    eff_port = int(port or man.get("port") or DEFAULT_PORT)
    fname = (model_filename or man.get("active_model") or "").strip()
    if not fname:
        local = list_downloaded_models(root)
        if not local:
            raise RuntimeError("No GGUF model downloaded yet. Click 'Models' on the Software tab to pull a model.")
        fname = local[0]["filename"]
        alias = local[0]["alias"]
    else:
        by_fname = {m["filename"].lower(): m for m in MODEL_CATALOG}
        meta = by_fname.get(Path(fname).name.lower(), {})
        clean_stem = _strip_shard_suffix(Path(fname).stem)
        alias = meta.get("alias") or clean_stem
        if Path(fname).name.lower() == Path(str(man.get("active_model") or "")).name.lower() and man.get("active_alias"):
            alias = str(man.get("active_alias"))

    mpath = models_dir(root) / Path(fname)
    if not mpath.is_file():
        # Search nested subfolders if fname was stored as a basename
        hits = [m for m in list_downloaded_models(root) if Path(m["filename"]).name.lower() == Path(fname).name.lower() or m["alias"].lower() == Path(fname).stem.lower()]
        if hits:
            fname = hits[0]["filename"]
            alias = hits[0]["alias"]
            mpath = Path(hits[0]["path"])
    if not mpath.is_file():
        raise RuntimeError(f"Active model file missing: {mpath.name}. Open 'Models' to select or pull a model.")

    if _test_tcp("127.0.0.1", eff_port, timeout=0.5):
        return f"Portable llama-server already running on 127.0.0.1:{eff_port} ({alias})."

    hw = detect_host_hardware(root)
    model_gb = round(_measure_model_total_bytes(mpath) / (1024 ** 3), 2) if mpath.is_file() else 0.0
    hw_init_ctx, _hw_max_ctx = compute_local_ctx_limits(hw, model_size_gb=model_gb)
    ctx_override = int(man.get("ctx_override") or 0)
    if ctx_size is not None and int(ctx_size) > 0:
        eff_ctx = int(ctx_size)
    elif ctx_override > 0:
        eff_ctx = ctx_override
    else:
        # Always boot at the hardware-optimal initial_ctx (respecting low-end 16k; auto-router expands on demand)
        eff_ctx = int(hw_init_ctx)

    gpus = hw.get("gpus") or detect_all_gpus(root)
    eff_gpu = (gpu_device if gpu_device is not None else str(man.get("gpu_device") or "")).strip()
    if not eff_gpu and gpus:
        best = pick_default_gpu(gpus) or gpus[0]
        eff_gpu = str(best.get("device_id") or "")
    dev_args = build_llama_device_args(eff_gpu, gpus)
    user_lm = str(man.get("load_mode") or "auto").strip().lower()
    eff_load_mode = resolve_effective_load_mode(hw, model_size_gb=model_gb, user_load_mode=user_lm)

    save_manifest(root, {
        "active_model": fname, "active_alias": alias, "port": eff_port,
        "ctx_size": eff_ctx, "gpu_device": eff_gpu,
    })

    sup_flags = _detect_llama_server_flags(exe)
    if "--models-preset" in sup_flags:
        preset_p, all_mdls = write_models_preset_ini(
            root,
            active_alias=alias,
            ctx_size=eff_ctx,
            sup_flags=sup_flags,
            gpu_device=eff_gpu,
            gpus=gpus,
            load_mode=eff_load_mode,
        )
        cmd = [
            str(exe),
            "--host", "127.0.0.1",
            "--port", str(eff_port),
            "--models-preset", str(preset_p),
            "--models-max", "1",
            "--models-autoload",
        ]
    else:
        opt_args: list[str] = []
        if "--flash-attn" in sup_flags:
            opt_args.extend(["-fa", "on"])
        if "--cache-type-k" in sup_flags and "--cache-type-v" in sup_flags:
            opt_args.extend(["-ctk", "q8_0", "-ctv", "q8_0"])
        if "--fit" in sup_flags:
            opt_args.extend(["--fit", "on"])
        if "--no-reasoning-preserve" in sup_flags:
            opt_args.append("--no-reasoning-preserve")
        if eff_load_mode == "none":
            if "--load-mode" in sup_flags:
                opt_args.extend(["--load-mode", "none"])
            elif "--no-mmap" in sup_flags:
                opt_args.append("--no-mmap")

        cmd = [
            str(exe),
            "--host", "127.0.0.1",
            "--port", str(eff_port),
            "-m", str(mpath),
            "--alias", str(alias),
            "--ctx-size", str(eff_ctx),
            "--parallel", "1",
            "--jinja",
        ] + opt_args + dev_args
    log_p = server_log_path(root)
    log_p.parent.mkdir(parents=True, exist_ok=True)
    log_fh = log_p.open("wb")
    try:
        try:
            import hub_paths as _hp
            sub_env = _hp.clean_subprocess_env()
        except Exception:
            sub_env = os.environ.copy()
        with _hp.isolated_child_dll_dir():
            proc = subprocess.Popen(
                cmd,
                cwd=str(exe.parent),
                env=sub_env,
                stdin=subprocess.DEVNULL,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                close_fds=True,
                creationflags=(_NO_WIN | _NEW_GROUP) if IS_WINDOWS else 0,
            )
    finally:
        log_fh.close()

    pid_file_path(root).write_text(str(proc.pid), encoding="utf-8")
    if on_spawned is not None:
        try:
            on_spawned()
        except Exception:
            pass

    deadline = time.time() + 4.0
    while time.time() < deadline:
        if proc.poll() is not None:
            tail = ""
            try:
                tail = log_p.read_text(encoding="utf-8", errors="ignore")[-260:].strip()
            except Exception:
                pass
            raise RuntimeError(f"llama-server exited early (code {proc.returncode}). {tail}")
        if _test_tcp("127.0.0.1", eff_port, timeout=0.35):
            break
        time.sleep(0.25)

    gpu_note = f" on {eff_gpu}" if eff_gpu else ""
    return f"Started Portable llama-server (PID {proc.pid}) on http://127.0.0.1:{eff_port}/v1 with '{alias}' (ctx={eff_ctx:,}){gpu_note}."


def stop_portable_llm(portable_root: Path, port: int | None = None) -> bool:
    """Terminate the managed LocalLLM llama-server process cleanly if running."""
    root = Path(portable_root)
    sub_env = _hp.clean_subprocess_env()
    target_pids: set[int] = set(find_managed_llama_pids(root, port=port))
    pid_from_file = _read_pid(root)
    if pid_from_file > 0:
        target_pids.add(pid_from_file)
    stopped = False
    for pid in sorted(target_pids):
        try:
            if IS_WINDOWS:
                with _hp.isolated_child_dll_dir():
                    res = subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        env=sub_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8, creationflags=_NO_WIN,
                    )
                if res.returncode == 0:
                    stopped = True
                if _hp._is_pid_alive(pid) and _win32_terminate_pid(pid):
                    stopped = True
            else:
                os.kill(pid, 15)
                stopped = True
        except Exception:
            if IS_WINDOWS and _win32_terminate_pid(pid):
                stopped = True
    if IS_WINDOWS and (not stopped or (port and _test_tcp("127.0.0.1", int(port), timeout=0.35))):
        exe_str = str(llama_server_exe(root).resolve()).lower()
        port_check = (
            f" -or ($_.CommandLine -and $_.CommandLine -match '--port\\s+{int(port)}\\b')"
            if port else ""
        )
        try:
            ps_cmd = (
                "Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" | "
                "ForEach-Object { if (($_.ExecutablePath -and $_.ExecutablePath.ToLower() -eq '"
                + exe_str.replace("'", "''")
                + "')" + port_check + ") { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Output $_.ProcessId } }"
            )
            with _hp.isolated_child_dll_dir():
                res2 = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", ps_cmd],
                    env=sub_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8, creationflags=_NO_WIN,
                )
            for ln in (res2.stdout or "").splitlines():
                if ln.strip().isdigit():
                    stopped = True
                    _win32_terminate_pid(int(ln.strip()), wait_ms=1500)
        except Exception:
            pass
    if IS_WINDOWS and port and _test_tcp("127.0.0.1", int(port), timeout=0.35):
        # Fallback: find the exact process listening on 127.0.0.1:<port> and terminate it if it is llama-server
        try:
            ps_port = (
                f"$conns = Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue; "
                "foreach ($c in $conns) { "
                "$p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue; "
                "if ($p -and $p.ProcessName -like '*llama-server*') { "
                "Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue; Write-Output $p.Id } }"
            )
            with _hp.isolated_child_dll_dir():
                res3 = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", ps_port],
                    env=sub_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8, creationflags=_NO_WIN,
                )
            for ln in (res3.stdout or "").splitlines():
                if ln.strip().isdigit():
                    stopped = True
                    _win32_terminate_pid(int(ln.strip()), wait_ms=1500)
        except Exception:
            pass
    pf = pid_file_path(root)
    if port:
        dl = time.time() + 4.0
        while time.time() < dl and _test_tcp("127.0.0.1", int(port), timeout=0.25):
            time.sleep(0.15)
    pid_alive = is_portable_llm_process_alive(root)
    port_down = (not port) or (not _test_tcp("127.0.0.1", int(port), timeout=0.25))
    if not pid_alive:
        try:
            if pf.is_file():
                pf.unlink()
        except OSError:
            pass
    return bool(stopped and port_down and (not pid_alive))


def is_portable_llm_slot(slot: dict | None, portable_root: Path | None = None) -> bool:
    """Return True if this single LLM slot points to the managed LocalLLM (llama-server / llama.cpp) instance."""
    if not isinstance(slot, dict):
        return False
    import urllib.parse

    pllm_ports = {DEFAULT_PORT, 8088, 8080}
    if portable_root is not None:
        try:
            man = load_manifest(Path(portable_root))
            pllm_ports.add(int(man.get("port") or DEFAULT_PORT))
        except Exception:
            pass
    name = str(slot.get("name") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip()
    external_markers = ("lm studio", "lmstudio", "strata", "ollama", "jan", "vllm", "anythingllm", "openrouter", "openai", "gemini", "anthropic", "claude", "groq", "deepseek", "mistral")
    if any(m in name for m in external_markers):
        return False
    if url:
        try:
            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").strip().lower()
            port = parsed.port
            if host not in ("127.0.0.1", "localhost", "::1"):
                return False
            if port in (1234, 11434, 1337, 3001):
                return False
            if port in pllm_ports:
                return True
        except Exception:
            pass
    if any(k in name for k in ("localllm", "portable", "llama-server", "llama.cpp")):
        return True
    return False


def is_portable_llm_configured_in_slots(slots: list[dict], portable_root: Path) -> bool:
    """Return True if ANY configured LLM slot (enabled OR disabled) points to LocalLLM."""
    return any(is_portable_llm_slot(s, portable_root) for s in (slots or []))


def resolve_slot_local_llm_target(slot: dict | None, portable_root: Path) -> tuple[str | None, int | None]:
    """Resolve (model_filename, port) for a LocalLLM slot against downloaded GGUF models."""
    root = Path(portable_root)
    slot_port: int | None = None
    want_model = str((slot or {}).get("model") or "").strip().lower()
    raw_url = str((slot or {}).get("base_url") or "").strip()
    if raw_url:
        try:
            parsed = urllib.parse.urlparse(raw_url)
            if (parsed.hostname or "").strip().lower() in ("127.0.0.1", "localhost", "::1") and parsed.port:
                slot_port = int(parsed.port)
        except Exception:
            slot_port = None
    model_fname = ""
    if want_model:
        for mf in list_downloaded_models(root):
            cands = {
                str(mf.get("alias") or "").lower(),
                str(mf.get("name") or "").lower(),
                str(mf.get("filename") or "").lower(),
                Path(str(mf.get("filename") or "")).name.lower(),
                Path(str(mf.get("filename") or "")).stem.lower(),
            }
            if want_model in cands:
                model_fname = str(mf["filename"])
                break
    if not model_fname:
        best = pick_best_local_model(root)
        if best and best.get("filename"):
            model_fname = str(best["filename"])
    return (model_fname or None), slot_port


def ensure_portable_llm_running_on_startup(
    slots: list[dict],
    portable_root: Path,
    *,
    starter=None,
    running_checker=None,
    wait_ready_sec: float = 240.0,
    on_spawned: Callable[[], None] | None = None,
    stop_event: threading.Event | None = None,
) -> tuple[str, str]:
    """Ensure LocalLLM is started and HTTP-ready on app startup whenever configured (or installed with a model).

    Returns (status_code, detail) where status_code is one of:
    'not_used', 'not_installed', 'no_model', 'already_running', 'started', 'error'.
    """
    root = Path(portable_root)
    local_slot = next((s for s in (slots or []) if is_portable_llm_slot(s, root)), None)
    if local_slot is None:
        return "not_used", "LocalLLM is not configured in any LLM slot."
    if starter is None and not llama_server_exe(root).is_file():
        return "not_installed", "LocalLLM binary is not installed yet."
    model_fname, slot_port = resolve_slot_local_llm_target(local_slot, root)
    chk_ready = running_checker or (lambda r: is_portable_llm_ready(r, port=slot_port))
    chk_tcp = running_checker or (lambda r: is_portable_llm_running(r, port=slot_port))
    if chk_ready(root):
        return "already_running", "LocalLLM is already running."
    if starter is None:
        man = load_manifest(root)
        if not (model_fname or str(man.get("active_model") or "").strip() or list_downloaded_models(root)):
            return "no_model", "No GGUF model downloaded yet for LocalLLM."
    spawn_notified = [False]

    def _notify_spawned() -> None:
        if on_spawned is not None and not spawn_notified[0]:
            spawn_notified[0] = True
            try:
                on_spawned()
            except Exception:
                pass

    start_fn = starter or (lambda r: start_portable_llm(r, model_filename=model_fname, port=slot_port, on_spawned=_notify_spawned))
    try:
        msg = str(start_fn(root) or "LocalLLM started.")
    except Exception as ex:
        return "error", f"Failed to start LocalLLM on startup: {ex}"
    _notify_spawned()
    deadline = time.time() + max(0.0, float(wait_ready_sec))
    while time.time() < deadline:
        if stop_event is not None and stop_event.is_set():
            return "started", f"{msg} (closing)"
        if chk_ready(root):
            return "started", msg
        if starter is None and not is_portable_llm_process_alive(root) and not chk_tcp(root):
            tail = ""
            try:
                lp = server_log_path(root)
                if lp.is_file():
                    tail = lp.read_text(encoding="utf-8", errors="ignore")[-240:].strip()
            except Exception:
                pass
            return "error", f"LocalLLM exited while loading model. {tail}".strip()
        time.sleep(0.4)
    return ("started", msg) if chk_ready(root) else ("started", f"{msg} (warming up)")


def expand_portable_llm_context(
    portable_root: Path,
    slot: dict | None,
    required_tokens: int,
    *,
    wait_ready_sec: float = 75.0,
    on_status: Callable[[str], None] | None = None,
    hw_override: dict | None = None,
    meta_reader: Callable[[int], tuple[int, int]] | None = None,
    starter: Callable[..., str] | None = None,
    stopper: Callable[..., bool] | None = None,
    ready_checker: Callable[[Path, int | None], bool] | None = None,
) -> tuple[bool, int, str]:
    """Safely auto-expand managed LocalLLM's --ctx-size when a session exceeds its current window (Option A).

    Strictly refuses external/non-LocalLLM servers and rolls back cleanly to the previous working ctx_size on failure.
    Returns (expanded_ok, effective_ctx_tokens, detail_message).
    """
    root = Path(portable_root)
    if not is_portable_llm_slot(slot, root):
        return False, 0, "Slot is an external server; cannot manage context size."
    if starter is None and not llama_server_exe(root).is_file():
        return False, 0, "Managed LocalLLM binary not installed."

    man = load_manifest(root)
    model_fname, slot_port = resolve_slot_local_llm_target(slot, root)
    eff_port = int(slot_port or man.get("port") or DEFAULT_PORT)
    mpath = models_dir(root) / Path(model_fname or man.get("active_model") or "")
    model_gb = round(mpath.stat().st_size / (1024 ** 3), 2) if mpath.is_file() else 0.0

    read_meta = meta_reader or (lambda p: get_running_model_ctx_meta(p))
    live_ctx, train_ctx = read_meta(eff_port)
    prev_ctx = int(live_ctx or man.get("ctx_size") or (slot or {}).get("context_window") or DEFAULT_CTX_SIZE)
    hw = hw_override if hw_override is not None else detect_host_hardware(root)
    _init_c, max_safe_ctx = compute_local_ctx_limits(hw, model_size_gb=model_gb, n_ctx_train=train_ctx)

    req_with_headroom = int(max(int(required_tokens or 0), prev_ctx + 1) * 1.25)
    target_ctx = 0
    for tier in LOCAL_CTX_TIERS:
        if tier > prev_ctx and tier <= max_safe_ctx and tier >= req_with_headroom:
            target_ctx = tier
            break
    if target_ctx == 0 and max_safe_ctx > prev_ctx:
        target_ctx = max_safe_ctx
    if target_ctx <= prev_ctx:
        return False, prev_ctx, f"LocalLLM already at safe max context ({prev_ctx:,} tok)."

    if on_status:
        try:
            on_status(f"Auto-expanding LocalLLM context: {prev_ctx:,} → {target_ctx:,} tok...")
        except Exception:
            pass

    stop_fn = stopper or (lambda r, port=None: stop_portable_llm(r, port=port))
    start_fn = starter or (lambda r, **kw: start_portable_llm(r, **kw))
    chk_ready = ready_checker or (lambda r, p: is_portable_llm_ready(r, port=p))

    def _wait_ready(timeout_s: float) -> bool:
        dl = time.time() + max(0.5, float(timeout_s))
        while time.time() < dl:
            if chk_ready(root, eff_port):
                return True
            if starter is None and not is_portable_llm_process_alive(root) and not is_portable_llm_running(root, port=eff_port):
                return False
            time.sleep(0.35)
        return bool(chk_ready(root, eff_port))

    try:
        stop_fn(root, port=eff_port)
        time.sleep(0.35)
        start_fn(root, model_filename=model_fname, port=eff_port, ctx_size=target_ctx)
        if _wait_ready(wait_ready_sec):
            new_live, _ = read_meta(eff_port)
            eff_new = int(new_live or target_ctx)
            save_manifest(root, {"ctx_size": eff_new})
            return True, eff_new, f"Auto-expanded LocalLLM context: {prev_ctx:,} → {eff_new:,} tok."
        raise RuntimeError(f"Timed out waiting for LocalLLM at ctx={target_ctx:,}")
    except Exception as ex:
        # Roll back cleanly to previous working ctx_size so the user is never left offline
        try:
            stop_fn(root, port=eff_port)
            time.sleep(0.25)
            save_manifest(root, {"ctx_size": prev_ctx})
            start_fn(root, model_filename=model_fname, port=eff_port, ctx_size=prev_ctx)
            _wait_ready(min(45.0, float(wait_ready_sec)))
        except Exception:
            pass
        return False, prev_ctx, f"LocalLLM expansion to {target_ctx:,} tok failed ({str(ex)[:120]}); rolled back to {prev_ctx:,} tok."


def get_portable_llm_status(portable_root: Path) -> tuple[str, str]:
    """Return Software-tab (state, badge_label) for the portable_llm catalog item."""
    root = Path(portable_root)
    exe = llama_server_exe(root)
    if not exe.is_file():
        return "missing", "Not Installed (Portable Only)"
    man = load_manifest(root)
    port = int(man.get("port") or DEFAULT_PORT)
    if _test_tcp("127.0.0.1", port, timeout=0.45):
        alias = man.get("active_alias") or "model"
        return "ok", f"Running :{port} ({alias})"
    models = list_downloaded_models(root)
    if not models:
        return "stopped", "Installed (No Model - Click Models)"
    return "stopped", f"Not Running (:{port})"


def get_portable_llm_health(portable_root: Path, upd: dict | None = None) -> str:
    """Detailed hover diagnostic string for the Software tab Setup Log."""
    root = Path(portable_root)
    man = load_manifest(root)
    hw = detect_host_hardware(root)
    sel_gpu = resolve_selected_gpu(hw, man)
    exe = llama_server_exe(root)
    ddg_ok = ddg_mcp_exe(root).is_file() or ddg_venv_python(root).is_file()
    models = list_downloaded_models(root)
    port = int(man.get("port") or DEFAULT_PORT)
    running = _test_tcp("127.0.0.1", port, timeout=0.5)
    gpus_str = ", ".join(f"{g['device_id']}: {g['name']} ({g['vram_total_gb']} GB)" for g in (hw.get("gpus") or [])) or "CPU Only"
    lines = [
        "--- Health Diagnostics: Portable LLM + Web Search (llama-server + DDG, Portable Only) ---",
        f"  Install Mode : Portable Only ({portable_llm_dir(root)})",
        f"  Host Hardware: {hw['ram_total_gb']} GB RAM | GPUs: {gpus_str}",
        f"  Selected GPU : {sel_gpu['label']}",
        f"  llama-server : {'OK (' + (man.get('llama_tag') or 'installed') + ', ' + (man.get('backend') or 'vulkan') + ')' if exe.is_file() else 'Not Installed'}",
        f"  DuckDuckGo   : {'OK (Portable venv MCP ready)' if ddg_ok else 'Not Installed'}",
        f"  Local Models : {len(models)} downloaded | Active: {man.get('active_model') or '(none - click Models)'}",
        f"  API Endpoint : http://127.0.0.1:{port}/v1 ({'ONLINE' if running else 'Stopped'})",
    ]
    if upd and upd.get("has_update"):
        lines.append(f"  Update Avail : {upd.get('current')} -> {upd.get('latest')}")
    return "\n".join(lines)


def check_portable_llm_update(portable_root: Path) -> dict:
    """Compare installed llama.cpp build tag (bNNNNN) against latest GitHub binary release."""
    root = Path(portable_root)
    if not llama_server_exe(root).is_file():
        return {"has_update": False}
    man = load_manifest(root)
    cur = str(man.get("llama_tag") or "").strip()
    try:
        latest_tag, _, _ = resolve_llama_release_asset(backend=man.get("backend") or "vulkan")
        cur_num = int(re.sub(r"\D", "", cur) or "0")
        lat_num = int(re.sub(r"\D", "", latest_tag) or "0")
        if lat_num > cur_num and latest_tag:
            return {"has_update": True, "current": cur or "installed", "latest": latest_tag}
    except Exception:
        pass
    return {"has_update": False, "current": cur}

