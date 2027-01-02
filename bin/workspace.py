"""Unified Workspace, Projects, Templates, GitHub, Portable Installer, Updater & Backend Services."""

from __future__ import annotations


# ===========================================================================
# Project Access Discovery (absorbed from hub_access_discovery.py)
# ===========================================================================

#!/usr/bin/env python3

import difflib
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
_SKIP_DIRS = {"archive", "archives", "backup", "backups", "old", "node_modules", ".git", "vendor", "software", "localllm", "data"}


def _read_text(p: Path, max_bytes: int = 262144) -> str:
    try:
        return p.read_bytes()[:max_bytes].decode("utf-8", errors="ignore") if p.is_file() else ""
    except OSError:
        return ""


def _parse_apache_configs(roots: list[Path]) -> dict[str, object]:
    """Parse Apache / XAMPP httpd.conf & httpd-vhosts.conf for host, port & DocumentRoot."""
    confs: list[Path] = []
    for base in roots:
        for rel in (
            "xampp/apache/conf/extra/httpd-vhosts.conf", "xampp/apache/conf/httpd.conf",
            "apache/conf/extra/httpd-vhosts.conf", "apache/conf/httpd.conf",
            "conf/extra/httpd-vhosts.conf", "conf/httpd.conf",
            "sites-enabled/000-default.conf", "apache2.conf",
        ):
            p = base / rel
            if p.is_file() and p not in confs:
                confs.append(p)
    sources: list[str] = []
    port: int | None = None
    host, doc_root = "", ""
    for cf in confs:
        hit = False
        for raw in _read_text(cf).splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m_l = re.match(r"^Listen\s+(?:[\d\.\[\]:]+:)?(\d+)\b", line, re.I)
            if m_l and port is None:
                port, hit = int(m_l.group(1)), True
            m_vh = re.match(r"^<VirtualHost\s+[^:>]+:(\d+)\s*>", line, re.I)
            if m_vh and port is None:
                port, hit = int(m_vh.group(1)), True
            m_sn = re.match(r"^ServerName\s+([^\s:]+)(?::(\d+))?", line, re.I)
            if m_sn and not host:
                ch = m_sn.group(1).strip()
                if ch.lower() not in ("www.example.com", "example.com", "dummy-host.example.com", "dummy-host2.example.com"):
                    host, hit = ch, True
                    if m_sn.group(2) and port is None:
                        port = int(m_sn.group(2))
            m_dr = re.match(r'^DocumentRoot\s+"?([^"#\r\n]+?)"?\s*$', line, re.I)
            if m_dr and not doc_root:
                cdr = m_dr.group(1).strip().strip('"').strip("'")
                if cdr and "example.com" not in cdr.lower() and Path(cdr).is_dir():
                    doc_root, hit = str(Path(cdr).resolve()), True
        if hit:
            sources.append(f"{cf.name}" + (f" (:{port})" if port else ""))
    if doc_root or port or host:
        h, p = (host or "localhost"), (port or 80)
        sc = "https" if p == 443 else "http"
        return {"site_url": (f"{sc}://{h}/" if p in (80, 443) else f"{sc}://{h}:{p}/"), "source_folder": doc_root, "web_server": "Apache", "sources": sources}
    return {}


def _parse_nginx_configs(roots: list[Path]) -> dict[str, object]:
    """Parse nginx.conf & conf.d/*.conf for listen port, server_name & root."""
    confs: list[Path] = []
    for base in roots:
        for rel in ("nginx/conf/nginx.conf", "conf/nginx.conf", "nginx.conf"):
            p = base / rel
            if p.is_file() and p not in confs:
                confs.append(p)
        for sub in ("nginx/conf/conf.d", "conf.d", "sites-enabled"):
            sd = base / sub
            if sd.is_dir():
                for p in sorted(sd.iterdir())[:10]:
                    if p.is_file() and p not in confs:
                        confs.append(p)
    port: int | None = None
    host, root_dir = "", ""
    sources: list[str] = []
    for cf in confs:
        hit = False
        for raw in _read_text(cf).splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            m_l = re.match(r"^listen\s+(?:[\d\.\[\]:]+:)?(\d+)\b", line, re.I)
            if m_l and port is None:
                port, hit = int(m_l.group(1)), True
            m_sn = re.match(r"^server_name\s+([^;\s]+)", line, re.I)
            if m_sn and not host and m_sn.group(1) not in ("_", "example.com"):
                host, hit = m_sn.group(1).strip(), True
            m_rt = re.match(r'^root\s+"?([^";]+?)"?\s*;', line, re.I)
            if m_rt and not root_dir and Path(m_rt.group(1).strip()).is_dir():
                root_dir, hit = str(Path(m_rt.group(1).strip()).resolve()), True
        if hit:
            sources.append(f"{cf.name}" + (f" (:{port})" if port else ""))
    if root_dir or port or host:
        h, p = (host or "localhost"), (port or 80)
        sc = "https" if p == 443 else "http"
        return {"site_url": (f"{sc}://{h}/" if p in (80, 443) else f"{sc}://{h}:{p}/"), "source_folder": root_dir, "web_server": "Nginx", "sources": sources}
    return {}


def _parse_mysql_and_php_configs(roots: list[Path]) -> dict[str, object]:
    """Parse my.ini/my.cnf & php.ini for MariaDB/MySQL host, port & default user."""
    db_host, db_port, db_user = "", "", ""
    sources: list[str] = []
    for base in roots:
        for rel in ("xampp/mysql/bin/my.ini", "mysql/bin/my.ini", "mysql/my.ini", "my.ini", "my.cnf"):
            p = base / rel
            txt = _read_text(p)
            if not txt:
                continue
            hit = False
            for raw in txt.splitlines():
                line = raw.strip()
                if not line or line.startswith(("#", ";")):
                    continue
                m_p = re.match(r"^port\s*=\s*(\d+)", line, re.I)
                if m_p and not db_port:
                    db_port, hit = m_p.group(1), True
                m_h = re.match(r"^bind-address\s*=\s*([^\s#;]+)", line, re.I)
                if m_h and not db_host and m_h.group(1) not in ("0.0.0.0", "::"):
                    db_host, hit = m_h.group(1).strip('"').strip("'"), True
            if hit:
                sources.append(f"{p.name}" + (f" (:{db_port})" if db_port else ""))
                break
        for rel in ("xampp/php/php.ini", "php/php.ini", "php.ini"):
            p = base / rel
            txt = _read_text(p)
            if not txt:
                continue
            hit = False
            for raw in txt.splitlines():
                line = raw.strip()
                if not line or line.startswith(";"):
                    continue
                m_p = re.match(r"^mysqli\.default_port\s*=\s*(\d+)", line, re.I)
                if m_p and not db_port:
                    db_port, hit = m_p.group(1), True
                m_h = re.match(r'^mysqli\.default_host\s*=\s*"?([^"\s;]+)"?', line, re.I)
                if m_h and not db_host:
                    db_host, hit = m_h.group(1), True
                m_u = re.match(r'^mysqli\.default_user\s*=\s*"?([^"\s;]+)"?', line, re.I)
                if m_u and not db_user:
                    db_user, hit = m_u.group(1), True
            if hit:
                sources.append(p.name)
                break
    return {"db_host": db_host, "db_port": db_port, "db_user": db_user, "sources": sources}


def _find_wp_configs(search_dirs: list[Path], max_depth: int = 2) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()

    def _walk(cur: Path, depth: int) -> None:
        try:
            rc = cur.resolve()
        except OSError:
            return
        if rc in seen or not rc.is_dir():
            return
        seen.add(rc)
        wp = rc / "wp-config.php"
        if wp.is_file():
            found.append(wp)
            return
        if depth >= max_depth:
            return
        try:
            kids = sorted(rc.iterdir(), key=lambda x: x.name.lower())
        except OSError:
            return
        for ch in kids:
            if ch.is_dir() and ch.name.lower() not in _SKIP_DIRS and not ch.name.startswith("."):
                _walk(ch, depth + 1)

    for d in search_dirs:
        if d and d.is_dir():
            _walk(d, 0)
    return found


def _parse_wp_config_file(wp_cfg: Path) -> dict[str, str]:
    txt = _read_text(wp_cfg)
    vals: dict[str, str] = {}
    for key in ("DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "WP_HOME", "WP_SITEURL"):
        m = re.search(rf"""define\s*\(\s*['"]{key}['"]\s*,\s*['"]([^'"]*)['"]\s*\)""", txt)
        if m:
            vals[key] = m.group(1).strip()
    return vals


def _discover_wordpress_defaults(pdir: Path, include_system: bool, src_override: str) -> dict[str, object]:
    roots: list[Path] = [pdir]
    if include_system:
        cands = (Path(r"C:\xampp"), Path(r"C:\Apache24"), Path(r"C:\nginx"), Path(r"C:\laragon\etc\apache2"), Path(r"C:\laragon\etc\nginx")) if IS_WINDOWS else (Path("/etc/apache2"), Path("/etc/httpd"), Path("/etc/nginx"), Path("/etc/mysql"), Path("/etc/php"))
        for c in cands:
            if c.is_dir() and c not in roots:
                roots.append(c)
    web = _parse_apache_configs(roots) or _parse_nginx_configs(roots)
    dbi = _parse_mysql_and_php_configs(roots)
    sources: list[str] = list(web.get("sources") or []) + list(dbi.get("sources") or [])

    doc_root = str(src_override or "").strip() or str(web.get("source_folder") or "")
    if not doc_root:
        for cand in (pdir / "xampp" / "htdocs", pdir / "WebSites", pdir / "websites", pdir / "htdocs", pdir / "public_html"):
            if cand.is_dir():
                doc_root = str(cand.resolve())
                break
    doc_root = doc_root or str(pdir)
    site_url = str(web.get("site_url") or "http://localhost/")

    wp_search = [Path(doc_root)]
    if not src_override:
        for extra in (pdir / "WebSites", pdir):
            if extra.is_dir() and extra not in wp_search:
                wp_search.append(extra)
    wp_files = _find_wp_configs(wp_search, max_depth=2)
    db_host = str(dbi.get("db_host") or "127.0.0.1")
    db_port = str(dbi.get("db_port") or "3306")
    db_user = str(dbi.get("db_user") or "root")
    db_name, db_pw, novamira_url = "", "", ""

    if wp_files:
        primary_wp = wp_files[0]
        wpc = _parse_wp_config_file(primary_wp)
        db_name = wpc.get("DB_NAME") or ""
        if wpc.get("DB_USER"):
            db_user = wpc["DB_USER"]
        if wpc.get("DB_PASSWORD"):
            db_pw = wpc["DB_PASSWORD"]
        if wpc.get("DB_HOST"):
            raw_h = wpc["DB_HOST"]
            if ":" in raw_h:
                h_p, p_p = raw_h.rsplit(":", 1)
                db_host = "127.0.0.1" if h_p.lower() == "localhost" else h_p
                if p_p.isdigit():
                    db_port = p_p
            else:
                db_host = "127.0.0.1" if raw_h.lower() == "localhost" else raw_h
        if wpc.get("WP_HOME") or wpc.get("WP_SITEURL"):
            site_url = (wpc.get("WP_HOME") or wpc.get("WP_SITEURL") or site_url).rstrip("/") + "/"
        elif len(wp_files) == 1:
            try:
                rel_sub = primary_wp.parent.resolve().relative_to(Path(doc_root).resolve()).as_posix()
                if rel_sub and rel_sub != ".":
                    site_url = f"{site_url.rstrip('/')}/{rel_sub.strip('/')}/"
            except ValueError:
                pass
        sources.append(f"wp-config.php ({len(wp_files)} site(s))" if len(wp_files) > 1 else f"{primary_wp.parent.name}/wp-config.php")
        plugins_dir = primary_wp.parent / "wp-content" / "plugins"
        if plugins_dir.is_dir() and any("novamira" in ch.name.lower() for ch in plugins_dir.iterdir()):
            novamira_url = f"{site_url.rstrip('/')}/wp-json/novamira/v1"
            sources.append("Novamira plugin")

    return {
        "site_url": site_url, "source_folder": doc_root,
        "db_host_port": f"{db_host}:{db_port}", "db_name": db_name,
        "db_user": db_user, "db_password": db_pw,
        "novamira_endpoint": novamira_url,
        "wp_sites_found": [str(p.parent) for p in wp_files],
        "sources": list(dict.fromkeys(sources)),
    }


def _discover_it_defaults(pdir: Path, include_system: bool) -> dict[str, object]:
    sources: list[str] = []
    host, proto, port, user = "127.0.0.1", "Localhost", "0", ""
    for inv in (pdir / "SysAdmin" / "inventory.md", pdir / "inventory.md"):
        txt = _read_text(inv, 65536)
        if not txt:
            continue
        m_ip = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", txt)
        if m_ip and m_ip.group(1) != "127.0.0.1":
            host = m_ip.group(1)
            low = txt.lower()
            proto, port = ("WinRM / PowerShell (:5985)", "5985") if ("winrm" in low or "5985" in low) else (("RDP (:3389)", "3389") if ("rdp" in low or "3389" in low) else ("OpenSSH (:22)", "22"))
            sources.append(inv.name)
            break
    if not sources and include_system:
        txt = _read_text(Path.home() / ".ssh" / "config", 32768)
        m_hn = re.search(r"^\s*HostName\s+([^\s#]+)", txt, re.M | re.I)
        if m_hn and m_hn.group(1) not in ("127.0.0.1", "localhost"):
            host, proto = m_hn.group(1), "OpenSSH (:22)"
            m_u = re.search(r"^\s*User\s+([^\s#]+)", txt, re.M | re.I)
            m_p = re.search(r"^\s*Port\s+(\d+)", txt, re.M | re.I)
            user, port = (m_u.group(1) if m_u else ""), (m_p.group(1) if m_p else "22")
            sources.append(".ssh/config")
    return {"it_host": host, "it_protocol": proto, "it_port": port, "it_admin_user": user, "sources": sources}


def _discover_software_defaults(pdir: Path, include_system: bool) -> dict[str, object]:
    sources: list[str] = []
    src = str((pdir / "src").resolve()) if (pdir / "src").is_dir() else str(pdir)
    if (pdir / "src").is_dir():
        sources.append("src/")
    ide = "Embedded Cline / CLI"
    if include_system:
        if shutil.which("code") or Path(os.environ.get("LOCALAPPDATA", ""), "Programs/Microsoft VS Code/Code.exe").is_file():
            ide = "VS Code"
            sources.append("VS Code")
        elif (pdir / "Software" / "Thonny" / "thonny.exe").is_file():
            ide = "Thonny"
    dev_url = ""
    env_txt = _read_text(pdir / ".env", 32768)
    if env_txt:
        m_u = re.search(r"^(?:APP_URL|BASE_URL|DATABASE_URL|VITE_API_URL)\s*=\s*([^\s#]+)", env_txt, re.M | re.I)
        if m_u:
            dev_url = m_u.group(1).strip('"').strip("'")
            sources.append(".env")
    if not dev_url and (pdir / "manage.py").is_file():
        dev_url = "http://127.0.0.1:8000"
        sources.append("manage.py")
    elif not dev_url and (pdir / "package.json").is_file():
        pj = _read_text(pdir / "package.json", 32768).lower()
        if "vite" in pj:
            dev_url = "http://localhost:5173"
            sources.append("package.json (Vite)")
        elif "next" in pj or "react" in pj:
            dev_url = "http://localhost:3000"
            sources.append("package.json")
    return {"dev_source_folder": src, "dev_ide": ide, "dev_endpoint": dev_url, "sources": sources}


def discover_step3_access_defaults(
    project_dir: str | Path,
    project_type: str,
    *,
    include_system: bool = True,
    source_folder_override: str = "",
) -> dict[str, object]:
    """Auto-discover Step 3 Administrator / Developer access config from local web server, LAMP, WP & project files."""
    pdir = Path(project_dir).resolve() if str(project_dir or "").strip() else Path.cwd()
    pt = str(project_type or "IT Services").strip() or "IT Services"
    if pt == "WordPress & Websites":
        return _discover_wordpress_defaults(pdir, include_system, source_folder_override)
    if pt == "IT Services":
        return _discover_it_defaults(pdir, include_system)
    return _discover_software_defaults(pdir, include_system)


# ===========================================================================
# Template Engine (absorbed from hub_template_engine.py)
# ===========================================================================

import datetime as _dt
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import storage as hp

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
AI_GENERATE_OPTION = "Other (AI-Generate Template)"
OTHER_SERVICE_OPTION = "Other..."


def normalize_os_family(os_str: str) -> str:
    """Map an OS label (e.g. 'Windows 11', 'Ubuntu Linux', 'macOS') to a canonical OS family."""
    low = (os_str or "").strip().lower()
    if "win" in low:
        return "Windows"
    if any(k in low for k in ("mac", "darwin", "osx", "os x")):
        return "macOS"
    if any(k in low for k in ("network", "router", "switch", "firewall", "printer", "peripheral", "appliance", "ups", "camera", "iot", "nas", "access point")):
        return "Network Device"
    if any(k in low for k in ("linux", "ubuntu", "debian", "centos", "rhel", "rocky", "alma", "fedora", "arch", "manjaro", "suse", "alpine", "unix", "proxmox")):
        return "Linux"
    return "Cross-Platform"


def supports_open_interpreter(os_type: str) -> bool:
    """Return True ONLY for Windows 11, macOS, and Linux Servers/Workstations.

    Ancillary network devices (switches, routers, printers, firewalls, appliances) and
    unsupported OS editions cannot host Open Interpreter.
    """
    low = (os_type or "").strip().lower()
    if not low:
        return False
    if any(k in low for k in (
        "network", "router", "switch", "printer", "peripheral", "firewall",
        "appliance", "ups", "camera", "iot", "nas", "access point", "modem",
    )):
        return False
    if any(k in low for k in ("windows 11", "win 11", "win11", "windows (11)")):
        return True
    if any(k in low for k in ("mac", "darwin", "osx", "os x")):
        return True
    if any(k in low for k in ("linux", "ubuntu", "debian", "centos", "rhel", "rocky", "alma", "fedora", "arch", "manjaro", "suse", "alpine", "proxmox")):
        return True
    return False


CONNECTION_CATALOG: tuple[dict[str, Any], ...] = (
    # Localhost / 127.0.0.1 Workspace Connections (never remote protocols)
    {"name": "Local PowerShell", "protocol": "local", "port": 0, "description": "Run Windows PowerShell commands directly on this PC", "os_families": ("Windows",), "scope": "local"},
    {"name": "Local Command Prompt", "protocol": "local", "port": 0, "description": "Run standard Windows command-line tools on this PC", "os_families": ("Windows",), "scope": "local"},
    {"name": "Local Terminal (Bash / Zsh)", "protocol": "local", "port": 0, "description": "Run shell commands directly on this computer", "os_families": ("Linux", "macOS"), "scope": "local"},
    {"name": "Local File System", "protocol": "local", "port": 0, "description": "Direct local folder and file access on this computer", "os_families": ("Windows", "Linux", "macOS"), "scope": "local"},
    {"name": "Open Interpreter (Local)", "protocol": "open-interpreter", "port": 0, "description": "Local AI assistant running on this Windows 11, macOS, or Linux machine", "os_families": ("Windows", "Linux", "macOS"), "scope": "local", "requires_oi_os": True},
    # Remote Workspace Connections (OS- and device-specific)
    {"name": "Windows Remote PowerShell (WinRM)", "protocol": "winrm", "port": 5985, "description": "Remote PowerShell management for Windows PCs & Servers", "os_families": ("Windows",), "scope": "remote"},
    {"name": "Windows Remote PowerShell (HTTPS)", "protocol": "winrm-https", "port": 5986, "description": "Encrypted remote PowerShell management for Windows", "os_families": ("Windows",), "scope": "remote"},
    {"name": "Remote Desktop (RDP)", "protocol": "rdp", "port": 3389, "description": "Graphical Windows Remote Desktop session", "os_families": ("Windows",), "scope": "remote"},
    {"name": "Secure Shell (SSH)", "protocol": "ssh-dpapi", "port": 22, "description": "Encrypted remote terminal & file transfer (OpenSSH)", "os_families": ("Linux", "macOS", "Windows", "Network Device"), "scope": "remote"},
    {"name": "Remote Desktop (xRDP)", "protocol": "rdp", "port": 3389, "description": "Graphical Linux desktop over RDP protocol", "os_families": ("Linux",), "scope": "remote"},
    {"name": "Remote Desktop (VNC)", "protocol": "vnc", "port": 5900, "description": "Graphical remote screen access over VNC", "os_families": ("Linux",), "scope": "remote"},
    {"name": "Screen Sharing (VNC)", "protocol": "vnc", "port": 5900, "description": "Built-in macOS Screen Sharing graphical remote desktop", "os_families": ("macOS",), "scope": "remote"},
    {"name": "Web Management Console (HTTPS)", "protocol": "https", "port": 443, "description": "Encrypted browser admin console for switches, routers, firewalls & printers", "os_families": ("Network Device",), "scope": "remote"},
    {"name": "Web Management Console (HTTP)", "protocol": "http", "port": 80, "description": "Browser admin console for network devices & printers", "os_families": ("Network Device",), "scope": "remote"},
    {"name": "Network Monitoring (SNMP)", "protocol": "snmp", "port": 161, "description": "Read-only SNMP health & status polling for network equipment", "os_families": ("Network Device",), "scope": "remote"},
    {"name": "Network Printing (IPP)", "protocol": "ipp", "port": 631, "description": "Internet Printing Protocol for network printers", "os_families": ("Network Device",), "scope": "remote"},
    {"name": "Open Interpreter (Remote Agent)", "protocol": "open-interpreter", "port": 0, "description": "Deployable AI assistant for remote Windows 11, macOS, or Linux servers/workstations", "os_families": ("Windows", "Linux", "macOS"), "scope": "remote", "requires_oi_os": True},
)

# Running application / infrastructure Services (strictly separate from Workspace Connections)
SERVICE_CATALOG: tuple[dict[str, Any], ...] = (
    {"name": "Web Server (HTTP)", "port": 80, "description": "Standard web server (HTTP)", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP", "Python", "IT Services", "C# / VB.NET")},
    {"name": "Secure Web Server (HTTPS)", "port": 443, "description": "Encrypted web / API server (HTTPS)", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP", "Python", "IT Services", "C# / VB.NET")},
    {"name": "WordPress", "port": 80, "description": "WordPress website & admin tools", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP")},
    {"name": "Apache Web Server", "port": 80, "description": "Apache HTTP Server (XAMPP / httpd)", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP", "IT Services")},
    {"name": "Nginx Web Server", "port": 80, "description": "Nginx web server / reverse proxy", "os_families": ("Linux", "macOS", "Windows"), "project_types": ("WordPress & Websites", "PHP", "Python", "IT Services")},
    {"name": "Windows Web Server (IIS)", "port": 80, "description": "Windows Internet Information Services", "os_families": ("Windows",), "project_types": ("C# / VB.NET", "PowerShell", "IT Services", "WordPress & Websites")},
    {"name": "MySQL / MariaDB Database", "port": 3306, "description": "MySQL or MariaDB database server", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP", "Python", "IT Services")},
    {"name": "PostgreSQL Database", "port": 5432, "description": "PostgreSQL database server", "os_families": ("All",), "project_types": ("Python", "PHP", "C# / VB.NET", "IT Services")},
    {"name": "Microsoft SQL Server", "port": 1433, "description": "Microsoft SQL Server database", "os_families": ("Windows", "Linux"), "project_types": ("C# / VB.NET", "PowerShell", "Excel VBA", "IT Services")},
    {"name": "Docker Engine", "port": 2375, "description": "Docker container host service", "os_families": ("Linux", "Windows", "macOS"), "project_types": ("IT Services", "PowerShell", "Python", "PHP", "C# / VB.NET")},
    {"name": "Proxmox VE Web Console", "port": 8006, "description": "Proxmox VE virtualization host interface", "os_families": ("Linux",), "project_types": ("IT Services",)},
    {"name": "File Share (SMB)", "port": 445, "description": "Windows / Samba network file sharing", "os_families": ("Windows", "Linux", "macOS"), "project_types": ("IT Services", "PowerShell", "Excel VBA")},
    {"name": "DNS Server", "port": 53, "description": "Domain Name System resolver/server", "os_families": ("All",), "project_types": ("IT Services", "WordPress & Websites")},
    {"name": "Mail Server (SMTP)", "port": 587, "description": "Outbound email submission / relay", "os_families": ("All",), "project_types": ("IT Services", "WordPress & Websites")},
    {"name": "PHP Debugger (Xdebug)", "port": 9003, "description": "PHP runtime & Xdebug live debugger", "os_families": ("All",), "project_types": ("PHP", "WordPress & Websites")},
    {"name": "Python Web App / API", "port": 8000, "description": "Python web service or API server", "os_families": ("All",), "project_types": ("Python",)},
    {"name": ".NET Web App / API", "port": 5000, "description": ".NET / ASP.NET Core web service", "os_families": ("All",), "project_types": ("C# / VB.NET",)},
    {"name": "C / C++ Application Service", "port": 8080, "description": "Compiled native daemon or service", "os_families": ("All",), "project_types": ("C / C++",)},
    {"name": "Microsoft Excel Automation", "port": 0, "description": "Excel workbook & macro automation", "os_families": ("Windows", "macOS"), "project_types": ("Excel VBA",)},
)


_LOCAL_HOSTNAMES_CACHE: frozenset[str] | None = None


def _get_local_hostnames() -> frozenset[str]:
    """Return cached local host aliases with zero blocking DNS / reverse-DNS lookups."""
    global _LOCAL_HOSTNAMES_CACHE
    if _LOCAL_HOSTNAMES_CACHE is None:
        import socket
        names = {"", "localhost", "127.0.0.1", "::1", ".", "this pc"}
        try:
            hn = socket.gethostname().strip().lower()
            if hn:
                names.add(hn)
                names.add(f"{hn}.local")
        except Exception:
            pass
        cn = os.environ.get("COMPUTERNAME", "").strip().lower()
        if cn:
            names.add(cn)
        _LOCAL_HOSTNAMES_CACHE = frozenset(names)
    return _LOCAL_HOSTNAMES_CACHE


def is_remote_workspace_host(host: str = "", protocol: str = "") -> bool:
    """Return True when the workspace targets a remote machine rather than localhost/127.0.0.1/this PC."""
    h = (host or "").strip().lower()
    p = (protocol or "").strip().lower()
    if not h or h in ("localhost", "127.0.0.1", "::1", ".", "this pc"):
        return False
    if h in _get_local_hostnames() and p in ("", "local", "http", "https"):
        return False
    return True


def list_connections_for_workspace(workspace_os: str = "", *, is_remote: bool = False) -> list[dict[str, Any]]:
    """Return OS-appropriate available Connections for localhost/127.0.0.1 vs. a remote machine."""
    os_fam = normalize_os_family(workspace_os)
    oi_ok = supports_open_interpreter(workspace_os)
    scope = "remote" if (is_remote or os_fam == "Network Device") else "local"
    out = []
    for item in CONNECTION_CATALOG:
        if item.get("scope") != scope:
            continue
        if item.get("requires_oi_os") and not oi_ok:
            continue
        osf = item.get("os_families") or ("All",)
        if "All" in osf or os_fam == "Cross-Platform" or os_fam in osf:
            out.append(dict(item))
    if not out and scope == "local":
        out = [dict(i) for i in CONNECTION_CATALOG if i.get("scope") == "local" and (not i.get("requires_oi_os") or oi_ok)]
    return out


def connection_display_options(workspace_os: str = "", *, is_remote: bool = False) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Return dropdown labels (`Name (:Port)`) + map to connection dict for a Workspace."""
    labels, mapping = [], {}
    for conn in list_connections_for_workspace(workspace_os, is_remote=is_remote):
        p = int(conn.get("port") or 0)
        lbl = f"{conn['name']} (:{p})" if p > 0 else conn["name"]
        labels.append(lbl)
        mapping[lbl] = conn
    return labels, mapping


def default_connections_for_workspace(workspace_os: str = "", *, is_remote: bool = False) -> list[dict[str, Any]]:
    """Return sensible starter Connection entries for a local or remote Workspace based on OS."""
    os_fam = normalize_os_family(workspace_os)
    avail = list_connections_for_workspace(workspace_os, is_remote=is_remote)
    if not is_remote:
        return avail[:1]
    if os_fam == "Windows":
        return [c for c in avail if c.get("protocol") in ("winrm", "rdp")] or avail[:2]
    if os_fam in ("Linux", "macOS", "Network Device"):
        return [c for c in avail if c.get("protocol") == "ssh-dpapi"] or avail[:1]
    return avail[:1]


def normalize_connection_entries(raw: Any) -> list[dict[str, Any]]:
    """Normalize saved Connection entries into [{name, protocol, port, description}]."""
    out, seen = [], set()
    by_name = {c["name"].lower(): c for c in CONNECTION_CATALOG}
    by_proto = {str(c.get("protocol") or "").lower(): c for c in CONNECTION_CATALOG}
    items = raw if isinstance(raw, list) else ([x.strip() for x in str(raw or "").split(",") if x.strip()] if raw else [])
    for it in items:
        if isinstance(it, dict):
            nm = str(it.get("name") or it.get("service_app") or "").strip()
            proto = str(it.get("protocol") or "").strip().lower()
            desc = str(it.get("description") or "").strip()
            cat = by_name.get(nm.lower()) or by_proto.get(proto)
            nm = nm or (str(cat["name"]) if cat else "")
            proto = proto or (str(cat.get("protocol") or "local") if cat else "local")
            desc = desc or (str(cat.get("description") or "") if cat else "")
            try:
                port = max(0, min(65535, int(it.get("port") or 0)))
            except (TypeError, ValueError):
                port = int(cat.get("port") or 0) if cat else 0
        else:
            txt = str(it or "").strip()
            if not txt:
                continue
            m = re.match(r"^(.*?)\s*\(:?(\d+)\)\s*(?:[-—]\s*(.*))?$", txt)
            nm, port, desc = (m.group(1).strip(), max(0, min(65535, int(m.group(2)))), (m.group(3) or "").strip()) if m else (txt, 0, "")
            cat = by_name.get(nm.lower()) or by_proto.get(nm.lower())
            proto = str(cat.get("protocol") or "local") if cat else "local"
            if cat:
                port = port or int(cat.get("port") or 0)
                desc = desc or str(cat.get("description") or "")
        key = (nm.lower(), port)
        if nm and key not in seen:
            seen.add(key)
            out.append({"name": nm, "protocol": proto or "local", "port": port, "description": desc})
    return out


def format_connection_entry(conn: dict[str, Any] | str) -> str:
    """Format a normalized Workspace Connection cleanly for UI lists and tree nodes."""
    if isinstance(conn, str):
        return conn.strip()
    nm = str(conn.get("name") or "").strip()
    p = int(conn.get("port") or 0)
    return f"{nm} (:{p})" if p > 0 else nm


def list_services_for_context(project_type: str = "", workspace_os: str = "") -> list[dict[str, Any]]:
    """Return catalog services prioritized for the given Project Type and Workspace OS."""
    pt = (project_type or "").strip()
    os_fam = normalize_os_family(workspace_os)
    scored: list[tuple[int, int, str, dict[str, Any]]] = []
    for item in SERVICE_CATALOG:
        osf = item.get("os_families") or ("All",)
        os_match = ("All" in osf) or (os_fam == "Cross-Platform") or (os_fam in osf)
        if not os_match and os_fam != "Cross-Platform":
            continue
        pt_match = (not pt) or (pt in (item.get("project_types") or ()))
        os_specific = 0 if (os_fam in osf) else 1
        scored.append((0 if pt_match else 1, os_specific, item["name"].lower(), dict(item)))
    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    return [x[3] for x in scored]


def service_display_options(project_type: str = "", workspace_os: str = "") -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Return dropdown labels (`Name (:Port)`) + map to service dict, ending with 'Other...'."""
    labels: list[str] = []
    mapping: dict[str, dict[str, Any]] = {}
    for svc in list_services_for_context(project_type, workspace_os):
        p = int(svc.get("port") or 0)
        lbl = f"{svc['name']} (:{p})" if p > 0 else svc["name"]
        labels.append(lbl)
        mapping[lbl] = svc
    labels.append(OTHER_SERVICE_OPTION)
    return labels, mapping


def normalize_service_entries(raw: Any) -> list[dict[str, Any]]:
    """Normalize legacy string services or structured service dicts into [{name, description, port}]."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    by_name = {s["name"].lower(): s for s in SERVICE_CATALOG}
    items = raw if isinstance(raw, list) else ([x.strip() for x in str(raw or "").split(",") if x.strip()] if raw else [])
    for it in items:
        if isinstance(it, dict):
            nm = str(it.get("name") or it.get("service_app") or "").strip()
            desc = str(it.get("description") or "").strip()
            try:
                port = max(0, min(65535, int(it.get("port") or 0)))
            except (TypeError, ValueError):
                port = 0
        else:
            txt = str(it or "").strip()
            if not txt:
                continue
            m = re.match(r"^(.*?)\s*\(:?(\d+)\)\s*(?:[-—]\s*(.*))?$", txt)
            if m:
                nm = m.group(1).strip()
                port = max(0, min(65535, int(m.group(2))))
                desc = (m.group(3) or "").strip()
            else:
                nm = txt
                cat = by_name.get(nm.lower())
                port = int(cat["port"]) if cat else 0
                desc = str(cat["description"]) if cat else ""
        if not nm:
            continue
        key = (nm.lower(), port)
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": nm, "description": desc, "port": port})
    return out


def format_service_entry(svc: dict[str, Any] | str) -> str:
    """Format a normalized service entry cleanly for UI chips/lists and briefs."""
    if isinstance(svc, str):
        return svc.strip()
    nm = str(svc.get("name") or "").strip()
    p = int(svc.get("port") or 0)
    desc = str(svc.get("description") or "").strip()
    base = f"{nm} (:{p})" if p > 0 else nm
    return f"{base} - {desc}" if desc and desc.lower() != nm.lower() else base


def custom_templates_path(app_root: Path | None = None) -> Path:
    root = Path(app_root) if app_root else hp.get_app_root()
    return root / "Data" / "custom_templates.json"


def load_custom_templates(app_root: Path | None = None) -> list[dict[str, Any]]:
    p = custom_templates_path(app_root)
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
        rows = raw.get("templates") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        return [r for r in rows if isinstance(r, dict) and r.get("id") and r.get("title") and isinstance(r.get("fields"), list)]
    except Exception:
        return []


def save_custom_template(tpl: dict[str, Any], app_root: Path | None = None) -> dict[str, Any]:
    """Persist a reusable AI-generated template in Data\\custom_templates.json (zero DB)."""
    p = custom_templates_path(app_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = sanitize_template_dict(tpl)
    rows = [r for r in load_custom_templates(app_root) if r.get("id") != clean["id"]]
    rows.append(clean)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"schema_version": "1.0", "templates": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    return clean


def _slugify(text: str, prefix: str = "custom") -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (text or "").strip().lower()).strip("_")[:40]
    return f"{prefix}_{slug}" if slug else f"{prefix}_{int(_dt.datetime.now().timestamp())}"


def sanitize_template_dict(
    raw: dict[str, Any],
    *,
    entity_type: str = "task",
    project_type: str = "IT Services",
    workspace_os: str = "Cross-Platform",
) -> dict[str, Any]:
    """Validate & sanitize an AI-generated or custom template into the canonical Playbook schema."""
    et = (str(raw.get("entity_type") or "").strip().lower() or entity_type or "task")
    if et not in ("project", "task"):
        et = "task"
    pt = str(raw.get("project_type") or "").strip() or project_type or "IT Services"
    os_fam = normalize_os_family(str(raw.get("os_family") or workspace_os or "Cross-Platform"))
    title = str(raw.get("title") or "").strip()[:80] or f"{pt}: Custom {et.title()}"
    sub_cat = str(raw.get("sub_category") or "Custom").strip()[:48] or "Custom"
    safety = str(raw.get("safety_mode") or "guarded_write").strip().lower()
    if safety not in ("readonly", "guarded_write", "mocked_stub"):
        safety = "guarded_write"
    summary = str(raw.get("summary") or f"Structured {et} template for {pt} on {os_fam}.").strip()[:220]
    tid = str(raw.get("id") or "").strip() or _slugify(f"{pt}_{sub_cat}_{title}", prefix=f"ai_{et}")

    clean_fields: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for idx, f in enumerate((raw.get("fields") or [])[:5]):
        if not isinstance(f, dict):
            continue
        cap = str(f.get("caption") or f.get("label") or "").strip()[:64]
        if not cap:
            continue
        key = re.sub(r"[^a-z0-9_]+", "_", str(f.get("key") or cap).strip().lower()).strip("_") or f"field_{idx + 1}"
        if key in seen_keys:
            key = f"{key}_{idx + 1}"
        seen_keys.add(key)
        kind = str(f.get("kind") or "entry").strip().lower()
        if kind not in ("entry", "combo", "text"):
            kind = "entry"
        opts = [str(o).strip()[:60] for o in (f.get("options") or []) if str(o).strip()][:8]
        if kind == "combo" and not opts:
            kind = "entry"
        default = str(f.get("default") or "").strip()[:140]
        if kind == "combo" and opts and default not in opts:
            default = opts[0]
        ph = str(f.get("placeholder") or "").strip()[:160]
        clean_fields.append({
            "key": key, "caption": cap, "kind": kind, "placeholder": ph,
            "options": opts, "required": bool(f.get("required", idx == 0)),
            "default": default, "help": str(f.get("help") or ph).strip()[:160],
        })

    if not clean_fields:
        return build_fallback_ai_template(
            entity_type=et, project_type=pt, workspace_os=os_fam, user_description=title,
        )

    plats = tuple(raw.get("platforms") or (pt,))
    os_fams = tuple(raw.get("os_families") or (("All",) if os_fam == "Cross-Platform" else (os_fam,)))
    ents = tuple(raw.get("entities") or (et,))
    return {
        "id": tid, "title": title, "platforms": plats, "os_families": os_fams,
        "entities": ents, "sub_category": sub_cat, "activity": sub_cat,
        "safety_mode": safety, "summary": summary, "fields": clean_fields,
        "is_ai_generated": True,
    }



def build_fallback_ai_template(
    *,
    entity_type: str,
    project_type: str,
    workspace_os: str,
    user_description: str,
    services: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministic structured template fallback when the LLM is offline or returns invalid JSON."""
    et = "project" if (entity_type or "").strip().lower() == "project" else "task"
    os_fam = normalize_os_family(workspace_os)
    desc = (user_description or "").strip()
    short_desc = (desc[:48].rstrip(" .,;:") + ("..." if len(desc) > 48 else "")) if desc else f"Custom {project_type} {et.title()}"
    svc_hint = ", ".join(s.get("name", "") for s in normalize_service_entries(services or [])[:3]) or "host services"
    if et == "project":
        fields = [
            {"key": "objective", "caption": "Project Objective", "kind": "text", "required": True, "default": desc, "options": [], "placeholder": f"Core goal for this {project_type} project on {os_fam}", "help": ""},
            {"key": "scope", "caption": "Target Scope & Components", "kind": "entry", "required": True, "default": "", "options": [], "placeholder": f"Key folders, {svc_hint}, and systems on {os_fam}", "help": ""},
            {"key": "constraints", "caption": "OS / Safety Constraints", "kind": "entry", "required": False, "default": f"Target OS: {os_fam}; verify before destructive actions", "options": [], "placeholder": "Guardrails, compatibility, or rollback rules", "help": ""},
            {"key": "acceptance", "caption": "Definition of Done", "kind": "entry", "required": False, "default": "", "options": [], "placeholder": "How success will be verified", "help": ""},
        ]
    else:
        fields = [
            {"key": "objective", "caption": "Task Goal & Scope", "kind": "text", "required": True, "default": desc, "options": [], "placeholder": f"Exact outcome needed on {os_fam} ({svc_hint})", "help": ""},
            {"key": "environment", "caption": "Affected Component / Target", "kind": "entry", "required": False, "default": "", "options": [], "placeholder": f"Service, config, module, or feature on {os_fam}", "help": ""},
            {"key": "constraints", "caption": "Safety & Rollback Guardrails", "kind": "entry", "required": False, "default": f"Verify state on {os_fam} before/after; propose rollback first", "options": [], "placeholder": "Constraints or read-only checks", "help": ""},
            {"key": "acceptance", "caption": "Acceptance / Verification Criteria", "kind": "entry", "required": True, "default": "", "options": [], "placeholder": "Concrete proof that this task succeeded", "help": ""},
        ]
    return {
        "id": _slugify(f"{project_type}_{os_fam}_{short_desc}", prefix=f"ai_{et}"),
        "title": f"{project_type} ({os_fam}): {short_desc}",
        "platforms": (project_type or "IT Services",),
        "os_families": (os_fam,) if os_fam != "Cross-Platform" else ("All",),
        "entities": (et,), "sub_category": "AI Custom", "activity": "AI Custom",
        "safety_mode": "guarded_write",
        "summary": f"Structured {et} template tailored for {project_type} on {os_fam}.",
        "fields": fields, "is_ai_generated": True,
    }


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    txt = (raw_text or "").strip()
    if not txt:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.S | re.I)
    if m:
        txt = m.group(1).strip()
    else:
        i0, i1 = txt.find("{"), txt.rfind("}")
        if i0 >= 0 and i1 > i0:
            txt = txt[i0:i1 + 1]
    try:
        doc = json.loads(txt)
        return doc if isinstance(doc, dict) else None
    except Exception:
        return None



def _llm_complete_text(llm_cfg: dict[str, Any], api_key: str, sys_msg: str, user_msg: str, timeout: float = 20.0) -> tuple[bool, str]:
    prov = (llm_cfg.get("provider") or "openai").strip().lower()
    mdl = (llm_cfg.get("model") or "").strip()
    base = (llm_cfg.get("base_url") or "").strip().rstrip("/")
    if not mdl:
        return False, "No LLM model configured."
    if prov == "gemini":
        if not api_key:
            return False, "Gemini API key missing."
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(mdl)}:generateContent?key={urllib.parse.quote(api_key)}"
        body = {
            "systemInstruction": {"parts": [{"text": sys_msg}]},
            "contents": [{"role": "user", "parts": [{"text": user_msg}]}],
            "generationConfig": {"maxOutputTokens": 900, "temperature": 0.2},
        }
        payload = json.dumps(body).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as ex:
            if sys.platform == "win32":
                cexe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
                if cexe.is_file():
                    r = subprocess.run(
                        [str(cexe), "-sSL", "--fail", "--ssl-no-revoke", "--max-time", str(int(max(5, timeout))),
                         "-H", "Content-Type: application/json", "-d", payload.decode("utf-8"), url],
                        stdin=subprocess.DEVNULL, capture_output=True, timeout=int(timeout) + 4, creationflags=_NO_WIN,
                    )
                    if r.returncode == 0:
                        doc = json.loads((r.stdout or b"{}").decode("utf-8", errors="replace"))
                    else:
                        return False, str(ex)
                else:
                    return False, str(ex)
            else:
                return False, str(ex)
        parts = (((doc.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
        txt = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
        return (True, txt) if txt else (False, "Empty Gemini response.")

    if not base:
        return False, "LLM Base URL missing."
    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    body = {
        "model": mdl,
        "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
        "max_tokens": 900, "temperature": 0.2,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        req = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8", errors="replace"))
        msg = ((doc.get("choices") or [{}])[0].get("message") or {})
        txt = str(msg.get("content") or msg.get("reasoning_content") or "").strip()
        return (True, txt) if txt else (False, "Empty LLM response.")
    except Exception as ex:
        return False, str(ex)


def generate_ai_template(
    *,
    llm_cfg: dict[str, Any],
    api_key: str = "",
    entity_type: str = "task",
    project_type: str = "IT Services",
    workspace_os: str = "Windows",
    services: list[Any] | None = None,
    user_description: str = "",
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Ask the verified LLM to design a concise 3-5 field structured template; fall back safely on error."""
    et = "project" if (entity_type or "").strip().lower() == "project" else "task"
    os_fam = normalize_os_family(workspace_os)
    svcs = normalize_service_entries(services or [])
    svc_txt = ", ".join(format_service_entry(s) for s in svcs) or "None specified"
    desc = (user_description or "").strip()
    if not desc:
        tpl = build_fallback_ai_template(
            entity_type=et, project_type=project_type, workspace_os=os_fam, user_description="", services=svcs,
        )
        return {"ok": True, "used_ai": False, "template": tpl, "message": "Enter a brief description for AI tailoring; loaded general structured template."}

    sys_msg = (
        "You design concise, structured intake form templates so an AI coding/SysAdmin agent (Cline) "
        "receives exact context. Respond with STRICT JSON ONLY (no prose, no markdown outside JSON). "
        'Schema: {"title": "short title", "sub_category": "short category", "safety_mode": "readonly|guarded_write", '
        '"summary": "one line", "fields": [{"key": "snake_case", "caption": "Label", "kind": "entry|combo|text", '
        '"placeholder": "helpful example", "options": ["opt1","opt2"], "required": true, "default": ""}]}. '
        "Return 3 to 5 practical fields tailored to the OS, Project Type, and Services."
    )
    user_msg = (
        f"Entity: {et}\nProject Type: {project_type}\nWorkspace OS: {workspace_os} ({os_fam})\n"
        f"Workspace Services: {svc_txt}\nUser Description: {desc}\n"
        "Return ONLY the JSON object."
    )
    ok, raw = _llm_complete_text(llm_cfg, api_key, sys_msg, user_msg, timeout=timeout)
    if ok:
        parsed = _extract_json_object(raw)
        if parsed and isinstance(parsed.get("fields"), list) and parsed["fields"]:
            tpl = sanitize_template_dict(parsed, entity_type=et, project_type=project_type, workspace_os=os_fam)
            return {"ok": True, "used_ai": True, "template": tpl, "message": f"AI generated template: {tpl['title']}"}
    tpl = build_fallback_ai_template(
        entity_type=et, project_type=project_type, workspace_os=os_fam, user_description=desc, services=svcs,
    )
    reason = raw[:80] if not ok else "LLM returned non-JSON"
    return {"ok": True, "used_ai": False, "template": tpl, "message": f"Loaded structured fallback template ({reason})."}


def compile_structured_brief(
    *,
    entity_type: str,
    title: str,
    project_type: str,
    workspace: dict[str, Any],
    template: dict[str, Any] | None,
    values: dict[str, str],
    folders: list[str] | None = None,
    active_skills: list[str] | None = None,
) -> dict[str, Any]:
    """LLM-optimal Markdown + JSON brief compiler for Projects & Tasks."""
    et_lbl = "Project" if (entity_type or "").lower() == "project" else "Task"
    tpl = template or {}
    tpl_title = str(tpl.get("title") or "General")
    sub_cat = str(tpl.get("sub_category") or tpl.get("activity") or "General")
    safety = str(values.get("safety_mode") or tpl.get("safety_mode") or "guarded_write")
    ws_name = str(workspace.get("name") or "localhost")
    ws_host = str(workspace.get("host") or "127.0.0.1")
    ws_os = str(workspace.get("os_type") or "")
    svcs = normalize_service_entries(workspace.get("services") or [])
    flds = [str(f).strip() for f in (folders or []) if str(f).strip()]

    lines: list[str] = [
        f"# {et_lbl}: {title.strip() or tpl_title}",
        "",
        f"- **Project Type:** {project_type}",
        f"- **Sub-Category / Template:** {sub_cat} — {tpl_title}",
        f"- **Workspace:** {ws_name} (`{ws_host}`, OS: {ws_os or 'Unknown'})",
        f"- **Safety Mode:** `{safety}`",
    ]
    if svcs:
        lines.append("- **Services:** " + ", ".join(format_service_entry(s) for s in svcs))
    if active_skills:
        lines.append("- **Active Skills:** " + ", ".join(f"`/{s}`" for s in active_skills))
    if flds:
        lines.append("\n## Folders")
        for idx, f in enumerate(flds, 1):
            lines.append(f"{idx}. `{f}`")

    lines.append("\n## Structured Requirements")
    fields = list(tpl.get("fields") or [])
    rendered_keys: set[str] = set()
    for f in fields:
        k = str(f.get("key") or "")
        val = str(values.get(k) or "").strip()
        if not val:
            continue
        rendered_keys.add(k)
        cap = str(f.get("caption") or k.replace("_", " ").title())
        lines.append(f"- **{cap}:** {val}" if "\n" not in val else f"- **{cap}:**\n  " + val.replace("\n", "\n  "))
    for k, v in values.items():
        if k not in rendered_keys and str(v or "").strip():
            lines.append(f"- **{k.replace('_', ' ').title()}:** {str(v).strip()}")

    lines.append(
        "\n## Execution Instructions for Cline\n"
        "Respect the Workspace OS, Services, Folders, Safety Mode, and Active Skills above. "
        "Verify with concrete evidence before declaring completion."
    )
    return {
        "title": title.strip() or tpl_title,
        "entity_type": entity_type,
        "project_type": project_type,
        "sub_category": sub_cat,
        "template_id": str(tpl.get("id") or ""),
        "template_title": tpl_title,
        "workspace_os": ws_os,
        "services": svcs,
        "folders": flds,
        "values": dict(values),
        "brief_markdown": "\n".join(lines).strip() + "\n",
    }


# ===========================================================================
# GitHub Repo Sync & Audit (absorbed from hub_github.py)
# ===========================================================================

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import storage as _hp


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
    ".git", ".cline", ".vscode", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "archive", "backups", "cline", "data", "history", "localllm", "logs",
    "node_modules", "releases", "software", "updates", "__pycache__",
}
SYNC_EXCLUDE_ANY_DIRS = {
    ".git", "__pycache__", "node_modules", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "__archive", "archive", "logs", "history", "backups", "tmp", "cline_session",
}
SYNC_EXCLUDE_SUFFIXES = (
    ".exe", ".msi", ".7z", ".zip", ".lnk", ".xlsb", ".dpapi", ".db", ".db-wal", ".db-shm",
    ".bak", ".pyc", ".pyo", ".log", ".gguf", ".gguf.part", ".pem", ".key", ".pfx",
)
SYNC_EXCLUDE_FILENAMES = {
    ".suite_root.txt", ".portable_install", "hub.db", "vault.dpapi",
    "secrets.json", "sessions.db", "gemini_ide_tools.txt", "inventory.md",
    "onboarding_instruction.txt",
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
    desired_cmp = {k.lower() for k in desired_rels} if IS_WINDOWS else desired_rels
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
            cmp_key = rel_key.lower() if IS_WINDOWS else rel_key
            if cmp_key not in desired_cmp:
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


# ===========================================================================
# Portable Software Installer (absorbed from hub_installer.py)
# ===========================================================================

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

import storage as _hp

IDE_ROOT = _hp.get_app_root()
SYSADMIN_BIN = _hp.get_sysadmin_bin_dir()
if str(SYSADMIN_BIN) not in sys.path:
    sys.path.insert(0, str(SYSADMIN_BIN))

import sysadmin_installer as si  # noqa: E402
import llm as pllm  # noqa: E402
import cline as dbg_tools  # noqa: E402

register_portable_debug_mcps = dbg_tools.register_portable_debug_mcps

_UA = {"User-Agent": si._BROWSER_UA}

CATEGORIES = [
    "Core Components",
    "Mandatory Tools & AI",
    "Cline Debugging Tools",
]

# Unified single-pane Software grouping & optimal display order
SOFTWARE_GROUPS: list[tuple[str, tuple[str, ...]]] = [
    ("AI Assistant & Local LLM Engine", ("cline", "portable_llm")),
    ("Core Runtimes & Services", ("git", "github_cli", "nodejs", "openssh", "python", "thonny", "xampp")),
    ("Debugging & Platform CLI Tools", ("chrome_devtools_mcp", "excel_cli", "mcp_debugger", "wp_cli", "xdebug_mcp")),
]

ALL = ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "Excel VBA", "C# / VB.NET")

CATALOG: list[dict] = [
    # 1. Core Components (Portable Only under <Target>\<SubFolder>\, alphabetical)
    {
        "id": "git",
        "cat": "Core Components",
        "name": "Git / Git Bash",
        "platforms": ALL,
        "cmd": "git",
        "portable_dir": "Git",
        "portable_rel": r"Git\cmd\git.exe",
        "alt_portable_rels": [r"Git\bin\git.exe"],
        "github": "git-for-windows/git",
        "asset_re": r"^PortableGit-.*-64-bit\.7z\.exe$",
        "fallback_zip_re": r"^MinGit-.*-64-bit\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/git-for-windows/git/releases",
    },
    {
        "id": "github_cli",
        "cat": "Core Components",
        "name": "GitHub CLI (gh)",
        "platforms": ALL,
        "cmd": "gh",
        "portable_dir": "GitHubCLI",
        "portable_rel": r"GitHubCLI\bin\gh.exe",
        "github": "cli/cli",
        "asset_re": r"^gh_.*_windows_amd64\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/cli/cli/releases",
    },
    {
        "id": "nodejs",
        "cat": "Core Components",
        "name": "Node.js LTS",
        "platforms": ALL,
        "cmd": "node",
        "portable_dir": "NodeJS",
        "portable_rel": r"NodeJS\node.exe",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://nodejs.org/dist/",
    },
    {
        "id": "openssh",
        "cat": "Core Components",
        "name": "OpenSSH Client (ssh/scp)",
        "platforms": ALL,
        "cmd": "ssh",
        "portable_dir": "OpenSSH",
        "portable_rel": r"OpenSSH\ssh.exe",
        "extra_paths": [r"C:\Windows\System32\OpenSSH\ssh.exe"],
        "github": "PowerShell/Win32-OpenSSH",
        "asset_re": r"^OpenSSH-Win64\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/PowerShell/Win32-OpenSSH/releases",
    },
    {
        "id": "python",
        "cat": "Core Components",
        "name": "Python 3",
        "platforms": ALL,
        "cmd": "python",
        "portable_dir": "Python",
        "portable_rel": r"Python\python.exe",
        "alt_portable_rels": [r"Thonny\python.exe"],
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://www.python.org/downloads/windows/",
    },
    # 2. Mandatory Tools & AI (Portable Only under <Target>\<SubFolder>\, alphabetical)
    {
        "id": "cline",
        "cat": "Mandatory Tools & AI",
        "name": "Cline CLI (npm)",
        "platforms": ALL,
        "cmd": "cline",
        "npm": "cline",
        "portable_dir": "Cline",
        "portable_rel": r"Cline\cline.cmd",
        "alt_portable_rels": [r"Cline\node_modules\.bin\cline.cmd"],
        "modes": ["portable"],
        "portable_only": True,
    },
    {
        "id": "portable_llm",
        "cat": "Mandatory Tools & AI",
        "name": "Portable LLM + DDG Search (llama-server :11438, Portable Only)",
        "platforms": ALL,
        "cmd": "llama-server",
        "portable_rel": r"LocalLLM\llama\llama-server.exe",
        "portable_dir": "LocalLLM",
        "port": pllm.DEFAULT_PORT,
        "modes": ["portable"],
        "portable_only": True,
        "github": "ggml-org/llama.cpp",
        "url": "https://github.com/ggml-org/llama.cpp/releases",
    },
    {
        "id": "thonny",
        "cat": "Mandatory Tools & AI",
        "name": "Thonny",
        "platforms": ALL,
        "cmd": "thonny",
        "portable_dir": "Thonny",
        "portable_rel": r"Thonny\thonny.exe",
        "github": "thonny/thonny",
        "asset_re": r"^thonny-.*-windows-portable(?:-x64)?\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/thonny/thonny/releases",
    },
    {
        "id": "xampp",
        "cat": "Mandatory Tools & AI",
        "name": "XAMPP (Apache / PHP / MariaDB)",
        "platforms": ALL,
        "portable_dir": "XAMPP",
        "portable_rel": r"XAMPP\xampp-control.exe",
        "alt_portable_rels": [r"XAMPP\php\php.exe", r"XAMPP\apache\bin\httpd.exe"],
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://sourceforge.net/projects/xampp/files/XAMPP%20Windows/",
    },
    # 3. Cline Debugging Tools (Portable Only under <Target>\<SubFolder>\, alphabetical)
    {
        "id": "chrome_devtools_mcp",
        "cat": "Cline Debugging Tools",
        "name": "Chrome DevTools MCP (Web / DOM)",
        "platforms": ALL,
        "npm": "chrome-devtools-mcp",
        "portable_dir": r"DebugTools\chrome-devtools-mcp",
        "portable_rel": r"DebugTools\chrome-devtools-mcp\node_modules\chrome-devtools-mcp\package.json",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/ChromeDevTools/chrome-devtools-mcp",
    },
    {
        "id": "excel_cli",
        "cat": "Cline Debugging Tools",
        "name": "Excel CLI (VBA / Workbook Automation)",
        "platforms": ALL,
        "cmd": "excelcli",
        "portable_dir": "ExcelCLI",
        "portable_rel": r"ExcelCLI\excelcli.exe",
        "github": "sbroenne/mcp-server-excel",
        "asset_re": r"^ExcelMcp-CLI-.*-windows\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/sbroenne/mcp-server-excel/releases",
    },
    {
        "id": "mcp_debugger",
        "cat": "Cline Debugging Tools",
        "name": "MCP Debugger (Python/JS/C#/C++/Java)",
        "platforms": ALL,
        "npm": "@debugmcp/mcp-debugger",
        "portable_dir": r"DebugTools\mcp-debugger",
        "portable_rel": r"DebugTools\mcp-debugger\node_modules\@debugmcp\mcp-debugger\package.json",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/debugmcp/mcp-debugger",
    },
    {
        "id": "wp_cli",
        "cat": "Cline Debugging Tools",
        "name": "WP-CLI (WordPress CLI)",
        "platforms": ALL,
        "cmd": "wp",
        "portable_dir": "WP-CLI",
        "portable_rel": r"WP-CLI\wp-cli.phar",
        "github": "wp-cli/wp-cli",
        "asset_re": r"^wp-cli-.*\.phar$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/wp-cli/wp-cli/releases",
    },
    {
        "id": "xdebug_mcp",
        "cat": "Cline Debugging Tools",
        "name": "Xdebug 3 + MCP (PHP / WordPress)",
        "platforms": ALL,
        "npm": "xdebug-mcp",
        "portable_dir": r"DebugTools\xdebug-mcp",
        "portable_rel": r"DebugTools\xdebug-mcp\node_modules\xdebug-mcp\package.json",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/kpanuragh/xdebug-mcp",
    },
]

NOTES: dict[str, tuple[str, str]] = {
    "python": (
        "PORTABLE ONLY. Extracts official Python 3 Windows x64 embeddable ZIP into <Target>\\Python\\ (or reuses portable <Target>\\Thonny\\python.exe if already installed).",
        "Ready to use. Runs cleanly from portable Python / Thonny without modifying system PATH.",
    ),
    "nodejs": (
        "PORTABLE ONLY. Downloads official Node.js LTS win-x64 ZIP and extracts node.exe + npm.cmd directly into <Target>\\NodeJS\\. Required before installing Cline CLI.",
        "Ready to use. Portable Node.js/npm powers Cline CLI and MCP tooling.",
    ),
    "git": (
        "PORTABLE ONLY. Downloads PortableGit (64-bit) from git-for-windows and extracts Git + Git Bash into <Target>\\Git\\ with zero system changes.",
        "Ready to use. Portable Git and Git Bash are detected automatically by Hub scripts.",
    ),
    "openssh": (
        "PORTABLE ONLY. Downloads official Win32-OpenSSH (OpenSSH-Win64.zip) into <Target>\\OpenSSH\\ (or uses built-in Windows OpenSSH if present).",
        "Ready to use. ssh.exe and scp.exe power zero-key DPAPI Linux & macOS remote sessions (PuTTY/Plink retired).",
    ),
    "portable_llm": (
        "PORTABLE ONLY (zero admin, zero system-wide install). Deploys llama.cpp llama-server (Vulkan GPU / CPU) + isolated Python DuckDuckGo MCP venv into <Target>\\LocalLLM\\. After install, click 'Models' to pull a hardware-matched GGUF model.",
        "Click 'Models' to pull/switch hardware-compatible GGUF models or assign Slot 1 (http://127.0.0.1:11438/v1). Use Start/Stop here and toggle DuckDuckGo search via Console -> Web Search.",
    ),
    "thonny": (
        "PORTABLE ONLY. Downloads official Thonny Windows portable ZIP and extracts it into <Target>\\Thonny\\ (includes bundled Python 3 + Tkinter).",
        "Ready to use for fast Python editing/debugging; shares the portable Python 3 runtime in <Target>\\Thonny\\.",
    ),
    "xampp": (
        "PORTABLE ONLY. Downloads official XAMPP Windows x64 portable ZIP from SourceForge and extracts Apache, PHP, MariaDB & phpMyAdmin into <Target>\\XAMPP\\ (updates preserve existing htdocs\\ and mysql\\data\\).",
        "Ready to use. Launch <Target>\\XAMPP\\xampp-control.exe for local WordPress & web development.",
    ),
    "cline": (
        "PORTABLE ONLY. Requires Node.js LTS (portable <Target>\\NodeJS\\ or PATH). Installs Cline CLI locally into <Target>\\Cline\\ via 'npm install --prefix'.",
        "Ready to use in Console (Cline) and Native TUI. Switch LLMs anytime from Console or System Administration -> LLM Servers.",
    ),
    "mcp_debugger": (
        "PORTABLE ONLY. Installs @debugmcp/mcp-debugger (DAP step-through debugger MCP for Python, JS/TS, C#/.NET, C/C++ via CodeLLDB, Java, Go, Rust) into <Target>\\DebugTools\\mcp-debugger\\ + installs debugpy into portable Thonny Python and registers it in Cline MCP settings.",
        "Ready for Cline. Provides breakpoints, stepping, stack traces, and variable inspection across Python (debugpy), JS/TS, C#/.NET, C/C++, and Java.",
    ),
    "xdebug_mcp": (
        "PORTABLE ONLY. Installs xdebug-mcp (DBGp port 9003 MCP bridge) into <Target>\\DebugTools\\xdebug-mcp\\, downloads the matching Xdebug 3 DLL into <Target>\\XAMPP\\php\\ext\\php_xdebug.dll, configures XAMPP php.ini (trigger mode, port 9003), and registers 'xdebug' in Cline MCP settings.",
        "Ready for Cline. Set breakpoints via xdebug MCP and trigger PHP/WordPress requests with ?XDEBUG_TRIGGER=1.",
    ),
    "chrome_devtools_mcp": (
        "PORTABLE ONLY. Installs chrome-devtools-mcp locally into <Target>\\DebugTools\\chrome-devtools-mcp\\ and wires it to built-in Microsoft Edge (--slim --headless) in Cline MCP settings for DOM/CSS/console debugging alongside Xdebug.",
        "Ready for Cline. Inspect live rendered WordPress/web pages, CSS, network requests, and browser console errors.",
    ),
    "wp_cli": (
        "PORTABLE ONLY. Downloads official wp-cli.phar into <Target>\\WP-CLI\\ and creates a relocatable wp.bat bound to portable <Target>\\XAMPP\\php\\php.exe.",
        "Ready for Cline. Run <Target>\\WP-CLI\\wp.bat to inspect/debug WordPress plugins, themes, cron jobs, and databases.",
    ),
    "excel_cli": (
        "PORTABLE ONLY. Downloads standalone ExcelMcp CLI (excelcli.exe, zero .NET runtime required) into <Target>\\ExcelCLI\\ so Cline can read, write, and execute Excel VBA macros & inspect live workbook cells with minimal context tokens.",
        "Ready for Cline. Run <Target>\\ExcelCLI\\excelcli.exe for Excel VBA macro automation & live workbook verification.",
    ),
}


def items_for_platform(platform: str = "") -> list[dict]:
    """Return the simplified portable-only catalog (identical across all platforms)."""
    return list(CATALOG)


def get_item_note(item: dict, state: str) -> str:
    pre, post = NOTES.get(item["id"], ("Portable-only component installed under Target.", "Installed and ready to use."))
    return f"[Pre-Install - {item['name']}]  {pre}" if state == "missing" else f"[Post-Install - {item['name']}]  {post}"


def target_subdir(item: dict, portable_root: Path) -> Path:
    """Return the exact portable sub-folder under portable_root (3rd-party tools under Software\\; LocalLLM at root)."""
    root = Path(portable_root)
    pdir = str(item.get("portable_dir") or item["id"])
    if item.get("id") == "portable_llm" or pdir.lower() == "localllm":
        return root / pdir
    return _hp.get_software_dir(root) / pdir


def _resolve_item_rel(portable_root: Path, rel: str, item_id: str = "") -> Path:
    """Resolve a catalog relative path checking Software\\<rel> first (except LocalLLM), falling back to legacy <root>\\<rel>."""
    root = Path(portable_root)
    if item_id == "portable_llm" or str(rel).lower().startswith("localllm"):
        return root / rel
    return _hp.resolve_software_path(rel, root)


def resolve_executable(item: dict, portable_root: Path) -> str:
    """Resolve executable path prioritizing <Target>\\Software\\<Tool> (LocalLLM at root), with legacy fallback."""
    root = Path(portable_root)
    iid = str(item.get("id") or "")
    rel = item.get("portable_rel")
    if rel:
        cand = _resolve_item_rel(root, rel, iid)
        if cand.is_file():
            return str(cand)
    for alt in item.get("alt_portable_rels", []):
        cand = _resolve_item_rel(root, alt, iid)
        if cand.is_file():
            return str(cand)
    for ep in item.get("extra_paths", []):
        p = Path(os.path.expandvars(ep))
        if p.is_file():
            return str(p)
    # Bundled Cline must strictly stay portable inside <Target>\\Software\\Cline (or legacy <Target>\\Cline)
    if iid == "cline":
        return ""
    if item.get("cmd"):
        w = shutil.which(item["cmd"])
        if w:
            return w
        if IS_WINDOWS and item.get("npm"):
            cand = Path(os.environ.get("APPDATA", "")) / "npm" / f"{item['cmd']}.cmd"
            if cand.is_file():
                return str(cand)
    return ""


def check_item(item: dict, portable_root: Path) -> tuple[str, str]:
    """Return (state, label) where state is 'ok', 'stopped', or 'missing'."""
    root = Path(portable_root)
    iid = item["id"]
    if iid == "portable_llm":
        return pllm.get_portable_llm_status(root)

    rel = item.get("portable_rel")
    if rel and _resolve_item_rel(root, rel, iid).is_file():
        return "ok", "OK: Portable"

    if item.get("cat") == "Cline Debugging Tools" or iid == "cline":
        return "missing", "Not Installed"

    for alt in item.get("alt_portable_rels", []):
        if _resolve_item_rel(root, alt, iid).is_file():
            folder = Path(alt).parts[0]
            same = folder.lower() in item["name"].lower()
            return "ok", ("OK: Portable" if same else f"OK: Portable ({folder})")

    if item.get("cmd"):
        if shutil.which(item["cmd"]):
            return "ok", "Installed"
        if IS_WINDOWS and item.get("npm"):
            if (Path(os.environ.get("APPDATA", "")) / "npm" / f"{item['cmd']}.cmd").is_file():
                return "ok", "Installed"

    for ep in item.get("extra_paths", []):
        if Path(os.path.expandvars(ep)).is_file():
            return "ok", "Installed"

    return "missing", "Not Installed"


def _resolve_python_embed_zip() -> tuple[str, str]:
    """Resolve official Python 3 Windows x64 embeddable portable ZIP URL + filename."""
    html = si.http_get_text("https://www.python.org/downloads/windows/", headers=_UA, timeout=20)
    matches = re.findall(r"https://www\.python\.org/ftp/python/3\.\d+\.\d+/python-3\.\d+\.\d+-embed-amd64\.zip", html)
    if not matches:
        exe_matches = re.findall(r"https://www\.python\.org/ftp/python/(3\.\d+\.\d+)/python-(3\.\d+\.\d+)-amd64\.exe", html)
        if exe_matches:
            ver = exe_matches[0][0]
            fname = f"python-{ver}-embed-amd64.zip"
            return f"https://www.python.org/ftp/python/{ver}/{fname}", fname
        raise RuntimeError("Unable to resolve official Python 3 Windows x64 embeddable ZIP.")
    url = matches[0]
    return url, Path(url).name


def _resolve_nodejs_lts_zip() -> tuple[str, str]:
    """Resolve latest official Node.js LTS Windows x64 portable ZIP URL + filename."""
    idx = si.http_get_json("https://nodejs.org/dist/index.json", headers=_UA, timeout=20)
    lts = next((x for x in idx if x.get("lts") and "win-x64-zip" in (x.get("files") or [])), None)
    if not lts or not lts.get("version"):
        raise RuntimeError("Unable to resolve latest Node.js LTS win-x64 portable ZIP.")
    ver = str(lts["version"])
    fname = f"node-{ver}-win-x64.zip"
    return f"https://nodejs.org/dist/{ver}/{fname}", fname


def _resolve_xampp_portable_zip() -> tuple[str, str]:
    """Resolve latest official XAMPP Windows x64 portable ZIP URL + filename from SourceForge RSS."""
    rss_url = "https://sourceforge.net/projects/xampp/rss?path=/XAMPP%20Windows"
    xml_txt = si.http_get_text(rss_url, headers=_UA, timeout=20)
    matches = re.findall(
        r"https://sourceforge\.net/projects/xampp/files/XAMPP%20Windows/(\d+\.\d+\.\d+)/(xampp-portable-windows-x64-[^\"<\s]+\.zip)/download",
        xml_txt,
    )
    if not matches:
        raise RuntimeError("Unable to resolve official XAMPP Windows x64 portable ZIP from SourceForge.")
    best_ver, best_fname = max(matches, key=lambda pair: version_tuple(pair[0]))
    # Direct downloads.sourceforge.net mirror endpoint returns 302 -> binary ZIP (avoids HTML/403 landing page)
    url = f"https://downloads.sourceforge.net/project/xampp/XAMPP%20Windows/{best_ver}/{best_fname}"
    return url, best_fname


def resolve_portable_asset(item: dict) -> tuple[str, str] | None:
    """Resolve the direct portable archive URL + filename for a catalog item."""
    iid = item["id"]
    if iid == "python":
        return _resolve_python_embed_zip()
    if iid == "nodejs":
        return _resolve_nodejs_lts_zip()
    if iid == "xampp":
        return _resolve_xampp_portable_zip()
    if iid == "git":
        try:
            return si.resolve_github_release_asset(item["github"], item["asset_re"])
        except Exception:
            if item.get("fallback_zip_re"):
                return si.resolve_github_release_asset(item["github"], item["fallback_zip_re"])
            raise
    if item.get("github") and item.get("asset_re"):
        return si.resolve_github_release_asset(item["github"], item["asset_re"])
    return None


def _extract_zip_fast(zpath: Path, dest_dir: Path) -> None:
    """Extract a validated ZIP archive via Windows tar.exe -xf (fast, handles large archives) with zipfile fallback."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    tar_exe = shutil.which("tar.exe") if IS_WINDOWS else shutil.which("tar")
    if tar_exe:
        try:
            res = subprocess.run(
                [tar_exe, "-xf", str(zpath), "-C", str(dest_dir)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=600, creationflags=_NO_WIN,
            )
            if res.returncode == 0 and any(dest_dir.iterdir()):
                return
        except Exception:
            pass
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(dest_dir)


def _safe_extract_zip(
    zpath: Path,
    dest_dir: Path,
    flatten_single_dir: bool = True,
    preserve_existing: tuple[str, ...] = (),
) -> None:
    """Extract a ZIP archive safely into dest_dir using fast tar.exe + same-volume staging,
    optionally flattening a single wrapper folder and preserving user data sub-paths on updates."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    preserve_norm = {p.replace("\\", "/").strip("/").lower() for p in preserve_existing}

    # Validate all member paths against ZipSlip up front (fast header-only scan)
    top_names: set[str] = set()
    has_root_files = False
    probe_root = dest_dir.resolve()
    with zipfile.ZipFile(zpath) as zf:
        for member in zf.infolist():
            norm = (member.filename or "").replace("\\", "/").lstrip("/")
            if not norm:
                continue
            target = (probe_root / norm).resolve()
            if probe_root != target and probe_root not in target.parents:
                raise RuntimeError(f"Unsafe ZIP entry path rejected: {member.filename}")
            parts = [p for p in norm.split("/") if p]
            if parts:
                top_names.add(parts[0])
                if len(parts) == 1 and not member.is_dir():
                    has_root_files = True

    single_wrapper = flatten_single_dir and (len(top_names) == 1) and (not has_root_files)
    needs_preserve = any((dest_dir / Path(p)).exists() for p in preserve_norm)

    # Fast direct path: empty destination, no wrapper folder to flatten, and no pre-existing user data to protect
    if (not single_wrapper) and (not needs_preserve) and (not any(dest_dir.iterdir())):
        _extract_zip_fast(zpath, dest_dir)
        return

    # Stage on the SAME volume as dest_dir so moving extracted folders/files is an instant O(1) rename
    stage = dest_dir.parent / f".hub_stage_{dest_dir.name}_{os.getpid()}_{int(time.time() * 1000) % 100000}"
    stage.mkdir(parents=True, exist_ok=True)
    try:
        _extract_zip_fast(zpath, stage)
        entries = list(stage.iterdir())
        src_root = entries[0] if (flatten_single_dir and len(entries) == 1 and entries[0].is_dir()) else stage

        def _move_or_merge(src_path: Path, dst_path: Path, rel_posix: str) -> None:
            key = rel_posix.lower().strip("/")
            if key in preserve_norm and dst_path.exists():
                return
            if src_path.is_dir():
                if not dst_path.exists():
                    dst_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src_path), str(dst_path))
                    return
                dst_path.mkdir(parents=True, exist_ok=True)
                for sub in list(src_path.iterdir()):
                    sub_rel = f"{rel_posix}/{sub.name}" if rel_posix else sub.name
                    _move_or_merge(sub, dst_path / sub.name, sub_rel)
            else:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.replace(str(src_path), str(dst_path))
                except OSError:
                    shutil.copy2(src_path, dst_path)

        for child in list(src_root.iterdir()):
            _move_or_merge(child, dest_dir / child.name, child.name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _download_and_extract_zip(
    url: str,
    filename: str,
    dest_dir: Path,
    log: Callable[[str], None],
    flatten: bool = True,
    preserve_existing: tuple[str, ...] = (),
) -> None:
    with tempfile.TemporaryDirectory(prefix="hub_port_dl_") as td:
        zpath = Path(td) / (Path(filename).name or "portable.zip")
        si._download_file_stream(url, zpath, log, label=zpath.name)
        si._validate_installer_binary(zpath)
        log(f"  Extracting to {dest_dir}...")
        _safe_extract_zip(zpath, dest_dir, flatten_single_dir=flatten, preserve_existing=preserve_existing)


def _find_npm(portable_root: Path) -> tuple[str, dict[str, str]]:
    """Find portable <Target>\\NodeJS\\npm.cmd first, falling back to PATH npm."""
    env = dict(os.environ)
    node_dir = Path(portable_root) / "NodeJS"
    port_npm = node_dir / ("npm.cmd" if IS_WINDOWS else "npm")
    if port_npm.is_file():
        env["PATH"] = str(node_dir) + os.pathsep + env.get("PATH", "")
        return str(port_npm), env
    w = shutil.which("npm") or shutil.which("npm.cmd")
    return (w or ""), env


def _install_portable_cline(portable_root: Path, log: Callable[[str], None]) -> None:
    npm_cmd, env = _find_npm(portable_root)
    if not npm_cmd:
        raise RuntimeError("Node.js (npm) not found. Install 'Node.js LTS' first.")
    dest_dir = Path(portable_root) / "Software" / "Cline"
    dest_dir.mkdir(parents=True, exist_ok=True)
    args = [npm_cmd, "install", "--prefix", str(dest_dir), "cline@latest"]
    log(f"  > {' '.join(args)}")
    res = subprocess.run(
        args, env=env, text=True, encoding="utf-8", errors="replace",
        capture_output=True, creationflags=_NO_WIN,
    )
    for line in ((res.stdout or "") + "\n" + (res.stderr or "")).splitlines():
        s = line.strip()
        if s:
            log(f"    {s[:140]}")
    if res.returncode != 0:
        raise RuntimeError(f"Portable npm install failed (exit {res.returncode}).")
    if IS_WINDOWS:
        shim = dest_dir / "cline.cmd"
        shim.write_text(
            "@echo off\r\n"
            'if exist "%~dp0..\\NodeJS\\node.exe" set "PATH=%~dp0..\\NodeJS;%PATH%"\r\n'
            '"%~dp0node_modules\\.bin\\cline.cmd" %*\r\n',
            encoding="ascii",
        )
    log(f"  [PASS] Portable Cline CLI installed in {dest_dir}.")


def _install_portable_git(item: dict, portable_root: Path, log: Callable[[str], None]) -> None:
    dest_dir = target_subdir(item, portable_root)
    url, fname = resolve_portable_asset(item)
    if fname.lower().endswith(".zip"):
        _download_and_extract_zip(url, fname, dest_dir, log, flatten=True)
        log(f"  [PASS] Portable Git extracted to {dest_dir}.")
        return
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hub_git_dl_") as td:
        sfx = Path(td) / (Path(fname).name or "PortableGit.7z.exe")
        si._download_file_stream(url, sfx, log, label=sfx.name)
        si._validate_installer_binary(sfx)
        log(f"  Extracting PortableGit archive silently into {dest_dir}...")
        res = subprocess.run(
            [str(sfx), f"-o{dest_dir}", "-y"],
            text=True, encoding="utf-8", errors="replace",
            capture_output=True, creationflags=_NO_WIN,
        )
        if res.returncode != 0:
            detail = ((res.stderr or "") + " " + (res.stdout or "")).strip()[:200]
            raise RuntimeError(f"PortableGit extraction failed (exit {res.returncode}): {detail}")
    log(f"  [PASS] Portable Git / Git Bash extracted to {dest_dir}.")


def _install_portable_xampp(item: dict, portable_root: Path, log: Callable[[str], None]) -> None:
    dest_dir = target_subdir(item, portable_root)
    url, fname = resolve_portable_asset(item)
    _download_and_extract_zip(
        url, fname, dest_dir, log, flatten=True,
        preserve_existing=("htdocs", "mysql/data"),
    )
    setup_bat = dest_dir / "setup_xampp.bat"
    if IS_WINDOWS and setup_bat.is_file():
        log("  Configuring portable XAMPP paths via setup_xampp.bat...")
        try:
            subprocess.run(
                ["cmd.exe", "/c", str(setup_bat), "-refresh"],
                cwd=str(dest_dir), input="\r\n", text=True, encoding="utf-8",
                errors="replace", capture_output=True, timeout=60, creationflags=_NO_WIN,
            )
        except Exception as ex:
            log(f"  [WARN] setup_xampp.bat path refresh skipped: {ex}")
    log(f"  [PASS] Portable XAMPP extracted to {dest_dir}.")


def _clear_ver_cache(item_id: str) -> None:
    for k in [k for k in _VER_CACHE if k.endswith(f"|{item_id}")]:
        _VER_CACHE.pop(k, None)


def install_item(item: dict, mode: str, portable_root: Path, log: Callable[[str], None]) -> bool:
    """Install a catalog component strictly in Portable-Only mode under portable_root."""
    root = Path(portable_root)
    iid = item["id"]
    name = item["name"]
    log(f"\n[*] {name} (Portable -> {target_subdir(item, root)})...")
    if str(mode or "portable").strip().lower() != "portable":
        log("  [INFO] Portable-only mode: deploying into Target sub-folder.")

    if iid == "portable_llm":
        pllm.install_portable_llm_bundle(root, log)
        _clear_ver_cache(iid)
        return True
    if iid == "cline":
        _install_portable_cline(root, log)
        _clear_ver_cache(iid)
        return True
    if iid == "git":
        _install_portable_git(item, root, log)
        _clear_ver_cache(iid)
        return True
    if iid == "xampp":
        _install_portable_xampp(item, root, log)
        _clear_ver_cache(iid)
        return True
    if iid in ("mcp_debugger", "xdebug_mcp", "chrome_devtools_mcp"):
        npm_cmd, env = _find_npm(root)
        if not npm_cmd:
            raise RuntimeError("Node.js (npm) not found. Install 'Node.js LTS' first.")
        dbg_tools.install_portable_npm_tool(
            item, target_subdir(item, root), npm_cmd, env, log, run_fn=subprocess.run,
        )
        if iid == "mcp_debugger":
            dbg_tools.ensure_portable_debugpy(root, log)
        elif iid == "xdebug_mcp":
            dbg_tools.configure_xampp_xdebug(root, log)
        try:
            dbg_tools.register_portable_debug_mcps(root)
            log("  [PASS] Updated Cline MCP settings with portable debug server path.")
        except Exception as ex:
            log(f"  [WARN] Cline MCP registration skipped: {ex}")
        _clear_ver_cache(iid)
        return True
    if iid == "wp_cli":
        url, fname = resolve_portable_asset(item)
        dbg_tools.install_portable_wp_cli(url, fname, target_subdir(item, root), log)
        _clear_ver_cache(iid)
        return True
    if iid == "excel_cli":
        url, fname = resolve_portable_asset(item)
        dbg_tools.install_portable_excel_cli(url, fname, target_subdir(item, root), _download_and_extract_zip, log)
        _clear_ver_cache(iid)
        return True

    resolved = resolve_portable_asset(item)
    if not resolved:
        raise RuntimeError(f"No portable archive configured for '{name}'.")
    url, fname = resolved
    dest_dir = target_subdir(item, root)
    _download_and_extract_zip(url, fname, dest_dir, log, flatten=True)
    _clear_ver_cache(iid)
    log(f"  [PASS] Portable {name} extracted to {dest_dir}.")
    return True


def update_item(item: dict, portable_root: Path, log: Callable[[str], None]) -> bool:
    """Update an installed mandatory component in-place under portable_root (Portable-Only)."""
    root = Path(portable_root)
    iid = item["id"]
    log(f"\n[*] Updating {item['name']} in {target_subdir(item, root)}...")
    ok = install_item(item, "portable", root, log)
    _clear_ver_cache(iid)
    return ok


def start_server(item: dict, portable_root: Path) -> str:
    if item["id"] == "portable_llm":
        return pllm.start_portable_llm(portable_root)
    return si.start_server(item, portable_root)


def stop_server(item: dict, portable_root: Path) -> bool:
    if item["id"] == "portable_llm":
        return pllm.stop_portable_llm(portable_root)
    return False


def get_autostart(iid: str) -> bool:
    if iid == "portable_llm":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ) as k:
                winreg.QueryValueEx(k, "AIDevOpsAgent_PortableLLM")
                return True
        except Exception:
            return False
    return si.get_autostart(iid)


def set_autostart(item: dict, enable: bool, portable_root: Path) -> bool:
    if item["id"] == "portable_llm":
        import winreg
        run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        val_name = "AIDevOpsAgent_PortableLLM"
        if enable:
            exe = pllm.llama_server_exe(portable_root)
            man = pllm.load_manifest(portable_root)
            fname = (man.get("active_model") or "").strip()
            if not exe.is_file() or not fname:
                raise RuntimeError("Install Portable LLM and download/select an active GGUF model before enabling Auto-Start.")
            mpath = pllm.models_dir(portable_root) / fname
            port = int(man.get("port") or pllm.DEFAULT_PORT)
            ctx = int(man.get("ctx_size") or pllm.DEFAULT_CTX_SIZE)
            alias = man.get("active_alias") or mpath.stem
            dev_args = " ".join(pllm.build_llama_device_args(str(man.get("gpu_device") or ""), pllm.detect_all_gpus(portable_root)))
            sup = pllm._detect_llama_server_flags(exe)
            if "--models-preset" in sup:
                preset_p, _ = pllm.write_models_preset_ini(
                    portable_root, active_alias=alias, ctx_size=ctx, sup_flags=sup,
                    gpu_device=str(man.get("gpu_device") or ""),
                )
                cmd = f'"{exe}" --host 127.0.0.1 --port {port} --models-preset "{preset_p}" --models-max 1 --models-autoload'
            else:
                opt = []
                if "--flash-attn" in sup:
                    opt.append("-fa on")
                if "--cache-type-k" in sup and "--cache-type-v" in sup:
                    opt.append("-ctk q8_0 -ctv q8_0")
                if "--fit" in sup:
                    opt.append("--fit on")
                if "--no-reasoning-preserve" in sup:
                    opt.append("--no-reasoning-preserve")
                opt_s = (" " + " ".join(opt)) if opt else ""
                cmd = f'"{exe}" --host 127.0.0.1 --port {port} -m "{mpath}" --alias "{alias}" --ctx-size {ctx} --parallel 1 --jinja{opt_s} {dev_args}'
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, run_key) as k:
                winreg.SetValueEx(k, val_name, 0, winreg.REG_SZ, cmd)
            return True
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, val_name)
        except OSError:
            pass
        return False
    return si.set_autostart(item, enable, portable_root)


_VER_RE = re.compile(r"\d+\.\d+(?:\.\d+)?")
_VER_CACHE: dict[str, tuple[float, str]] = {}


def get_installed_version(item: dict, portable_root: Path, use_cache: bool = True) -> str:
    """Detect installed version for any mandatory portable component."""
    root = Path(portable_root)
    iid = item["id"]
    cache_key = f"{root.resolve()}|{iid}"
    now = time.time()
    if use_cache:
        cached = _VER_CACHE.get(cache_key)
        if cached and (now - cached[0]) < 60:
            return cached[1]

    ver = ""
    if iid == "portable_llm":
        ver = str(pllm.load_manifest(root).get("llama_tag") or "").strip()
    elif iid == "cline":
        p = root / "Cline" / "node_modules" / "cline" / "package.json"
        if p.is_file():
            try:
                ver = str(json.loads(p.read_text(encoding="utf-8")).get("version") or "")
            except Exception:
                pass
    elif iid in ("mcp_debugger", "xdebug_mcp", "chrome_devtools_mcp"):
        p = root / str(item.get("portable_rel") or "")
        if p.is_file():
            try:
                ver = str(json.loads(p.read_text(encoding="utf-8")).get("version") or "")
            except Exception:
                pass
    elif iid in ("wp_cli", "excel_cli"):
        vfile = target_subdir(item, root) / "version.txt"
        if vfile.is_file():
            m = _VER_RE.search(vfile.read_text(encoding="utf-8", errors="ignore"))
            if m:
                ver = m.group(0)
        if not ver:
            exe = resolve_executable(item, root)
            if exe:
                try:
                    cmd = [str(target_subdir(item, root) / "wp.bat"), "--version"] if iid == "wp_cli" else [exe, "--version"]
                    res = subprocess.run(cmd, text=True, capture_output=True, timeout=6, creationflags=_NO_WIN)
                    m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                    if m:
                        ver = m.group(0)
                except Exception:
                    pass
    elif iid == "thonny":
        vfile = root / "Thonny" / "Lib" / "site-packages" / "thonny" / "VERSION"
        if vfile.is_file():
            m = _VER_RE.search(vfile.read_text(encoding="utf-8", errors="ignore"))
            if m:
                ver = m.group(0)
        if not ver and (root / "Thonny" / "python.exe").is_file():
            try:
                res = subprocess.run(
                    [str(root / "Thonny" / "python.exe"), "-c", "import thonny; print(thonny.__version__)"],
                    text=True, capture_output=True, timeout=4, creationflags=_NO_WIN,
                )
                m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                if m:
                    ver = m.group(0)
            except Exception:
                pass
    elif iid == "xampp":
        for vpath in (root / "XAMPP" / "version.txt", root / "XAMPP" / "readme_en.txt"):
            if vpath.is_file():
                m = _VER_RE.search(vpath.read_text(encoding="utf-8", errors="ignore")[:400])
                if m:
                    ver = m.group(0)
                    break
        if not ver and (root / "XAMPP" / "php" / "php.exe").is_file():
            try:
                res = subprocess.run(
                    [str(root / "XAMPP" / "php" / "php.exe"), "--version"],
                    text=True, capture_output=True, timeout=4, creationflags=_NO_WIN,
                )
                m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                if m:
                    ver = m.group(0)
            except Exception:
                pass

    cli_flags = {
        "python": ["--version"], "nodejs": ["--version"],
        "git": ["--version"], "openssh": ["-V"], "cline": ["--version"],
    }
    if not ver and iid in cli_flags:
        exe = resolve_executable(item, root)
        if exe:
            try:
                res = subprocess.run(
                    [exe] + cli_flags[iid], text=True, capture_output=True,
                    timeout=4, creationflags=_NO_WIN,
                )
                m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                if m:
                    ver = m.group(0)
            except Exception:
                pass

    _VER_CACHE[cache_key] = (now, ver)
    return ver


def get_item_health(item: dict, portable_root: Path, upd: dict | None = None) -> str:
    if item["id"] == "portable_llm":
        return pllm.get_portable_llm_health(portable_root, upd=upd)
    state, label = check_item(item, portable_root)
    exe = resolve_executable(item, portable_root)
    ver = (upd or {}).get("current") or get_installed_version(item, portable_root) or "unknown"
    lines = [f"[HEALTH] {item['name']} | Status: {label} | Version: {ver}" + (f" | {exe}" if exe else "")]
    if upd and upd.get("has_update"):
        lines.append(f"  [UPDATE] Newer release available: {upd['current']} -> {upd['latest']} (click 'Update All' in the update banner).")
    elif upd and upd.get("latest"):
        lines.append(f"  [OK] Up to date (latest: {upd['latest']}).")
    return "\n".join(lines)


version_tuple = si.version_tuple


def fetch_latest_version(item: dict, timeout: float = 10.0) -> str:
    """Fetch latest release version for any mandatory portable component (AV-safe)."""
    iid = item["id"]
    try:
        if iid == "python":
            m = _VER_RE.search(_resolve_python_embed_zip()[1])
            return m.group(0) if m else ""
        if iid == "nodejs":
            m = _VER_RE.search(_resolve_nodejs_lts_zip()[1])
            return m.group(0) if m else ""
        if iid == "xampp":
            m = _VER_RE.search(_resolve_xampp_portable_zip()[1])
            return m.group(0) if m else ""
        if iid == "portable_llm":
            tag, _, _ = pllm.resolve_llama_release_asset()
            return str(tag or "")
        if item.get("npm"):
            pkg = item["npm"].split("@latest")[0]
            url = f"https://registry.npmjs.org/{pkg}/latest"
            return str((si.http_get_json(url, headers=_UA, timeout=timeout) or {}).get("version") or "")
        if item.get("github"):
            url = f"https://github.com/{item['github']}/releases/latest"
            final = si.http_get_final_url(url, headers=_UA, timeout=timeout)
            tag = final.rstrip("/").split("/")[-1]
            m = _VER_RE.search(tag)
            return m.group(0) if m else ""
    except Exception:
        return ""
    return ""


def _is_newer_version(current: str, latest: str, item_id: str = "") -> bool:
    if not current or not latest:
        return False
    if item_id == "portable_llm":
        c_num = re.search(r"\d+", current)
        l_num = re.search(r"\d+", latest)
        if c_num and l_num:
            return int(l_num.group(0)) > int(c_num.group(0))
        return current.strip() != latest.strip()
    return version_tuple(latest) > version_tuple(current)


def clear_update_cache(item_ids: list[str] | None = None) -> None:
    """Clear in-memory version cache and on-disk latest-version cache for specific items (or all)."""
    if item_ids:
        id_set = set(item_ids)
        for k in list(_VER_CACHE.keys()):
            if k.split("|")[-1] in id_set:
                _VER_CACHE.pop(k, None)
    else:
        _VER_CACHE.clear()
    cpath = si._update_cache_path()
    if cpath.is_file():
        try:
            if not item_ids:
                cpath.unlink()
            else:
                doc = json.loads(cpath.read_text(encoding="utf-8"))
                lat = doc.get("latest")
                if isinstance(lat, dict):
                    for iid in item_ids:
                        lat.pop(iid, None)
                    cpath.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        except Exception:
            pass


def check_updates(portable_root: Path, force: bool = False) -> dict[str, dict]:
    """Check all installed mandatory portable items for newer releases (6h cache unless force=True)."""
    root = Path(portable_root)
    cpath = si._update_cache_path()
    latest_cache: dict[str, str] = {}
    if not force and cpath.is_file():
        try:
            doc = json.loads(cpath.read_text(encoding="utf-8"))
            if (time.time() - float(doc.get("ts", 0))) < 21600:
                latest_cache = doc.get("latest") or {}
        except Exception:
            pass

    out: dict[str, dict] = {}
    fetched_any = False
    for item in CATALOG:
        iid = item["id"]
        st, _ = check_item(item, root)
        if st == "missing":
            continue
        if iid == "portable_llm":
            try:
                u = pllm.check_portable_llm_update(root)
                out[iid] = u
                if u.get("latest"):
                    latest_cache[iid] = str(u["latest"])
                    fetched_any = True
            except Exception:
                pass
            continue
        cur = get_installed_version(item, root, use_cache=not force)
        lat = latest_cache.get(iid, "") if not force else ""
        if not lat:
            lat = fetch_latest_version(item)
            if lat:
                latest_cache[iid] = lat
                fetched_any = True
        out[iid] = {"current": cur, "latest": lat, "has_update": _is_newer_version(cur, lat, iid)}

    if fetched_any or force:
        try:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_text(json.dumps({"ts": time.time(), "latest": latest_cache}, indent=2), encoding="utf-8")
        except Exception:
            pass
    return out


def check_updates_for_platform(platform: str, portable_root: Path, force: bool = False) -> dict[str, dict]:
    """Run cached update check across all mandatory portable items."""
    return check_updates(portable_root, force=force)


# ===========================================================================
# Self-Updater (absorbed from hub_updater.py)
# ===========================================================================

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

import storage as _hp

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

MIN_VALID_EXE_BYTES = 2 * 1024 * 1024
UPDATE_CHECK_COOLDOWN_SEC = 6 * 3600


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
        import ui_views as hsu
        hsu.stage_core_suite_files(root, lambda m: notes.append(str(m)))
        lnk_u = _hp.ensure_app_launch_shortcut(root)
        if lnk_u is not None:
            notes.append(f"Refreshed copyable shortcut: {lnk_u.name}")
    except Exception as ex:
        notes.append(f"Refresh note: {ex}")
    try:
        import storage as hdb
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
            import ui_views as _hsu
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
            import ui_views as _hcui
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


# ===========================================================================
# Projects, Tasks & Ignore Rules (absorbed from hub_projects.py)
# ===========================================================================

import datetime as _dt
import json
import os
import re
from pathlib import Path

import storage as _hp
import storage as vault

PROJECTS_ROOT = IDE_ROOT / "Projects"
TEMPLATES_ROOT = _hp.get_templates_root()

PROJECT_MD_NAME = "Project.md"
SPECIFICATIONS_MD_NAME = "Specifications.md"
TESTING_MD_NAME = "Testing.md"
TASK_PACKS_JSON_NAME = "task_packs.json"
CLINERULES_NAME = ".clinerules"
CLINEIGNORE_NAME = ".clineignore"
GITIGNORE_NAME = ".gitignore"
RGIGNORE_NAME = ".ignore"
COMMON_TEMPLATE_DIR_NAME = "_Common"
TASKS_DIR_NAME = "Tasks"
LOGS_DIR_NAME = "Logs"
HISTORY_DIR_NAME = "History"
TASK_MD_NAME = "task.md"
TASK_JSON_NAME = "task.json"

PLATFORM_TEMPLATE_DIRS: dict[str, str] = {
    "IT Services": "IT Services",
    "Software Application": "Python",
    "WordPress & Websites": "WordPress & Websites",
    "Python": "Python",
    "PowerShell": "PowerShell",
    "PHP": "PHP",
    "C / C++": "C - C++",
    "Excel VBA": "Excel VBA",
    "C# / VB.NET": "C# - VB.NET",
}

HIGH_LEVEL_PROJECT_TYPES: tuple[str, ...] = (
    "IT Services",
    "Software Application",
    "WordPress & Websites",
)

PREFERRED_IDES: tuple[str, ...] = (
    "Embedded Cline / CLI",
    "VS Code",
    "Visual Studio",
    "JetBrains IDE",
    "Thonny",
    "Cursor / Windsurf",
    "Other",
)

PROJECT_TAXONOMY: dict[str, dict[str, dict]] = {
    "IT Services": {
        "Microsoft Windows & Active Directory / Entra": {
            "skills": ("powershell-scripting", "cross-os-target-admin", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"),
            "tools": ("PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Apple macOS": {
            "skills": ("bash-scripting", "cross-os-target-admin", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"),
            "tools": ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Linux (Debian/Ubuntu, Arch/Manjaro, RHEL)": {
            "skills": ("bash-scripting", "cross-os-target-admin", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"),
            "tools": ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Proxmox VE & Virtualization": {
            "skills": ("bash-scripting", "devops-engineer", "monitoring-expert", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"),
            "tools": ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "Proxmox CLI (qm/pct/pvesh)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Docker & Docker Compose": {
            "skills": ("devops-engineer", "bash-scripting", "monitoring-expert"),
            "tools": ("Docker", "Docker Compose", "SSH (OpenSSH / DPAPI)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Monitoring & Application Logs": {
            "skills": ("monitoring-expert", "sre-engineer", "sysadmin-incident-diagnosis"),
            "tools": ("Log Collectors", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Network & Devices": {
            "skills": ("sysadmin-it-discovery", "sysadmin-incident-diagnosis", "security-reviewer"),
            "tools": ("SSH (OpenSSH / DPAPI)", "HTTP/SNMP Diagnostics"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Information Security": {
            "skills": ("security-reviewer", "sysadmin-incident-diagnosis", "monitoring-expert"),
            "tools": ("Security Audit / Secret Scanner",),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
    },
    "Software Application": {
        "Python": {"skills": ("python-pro", "sql-pro", "security-reviewer", "mcp-live-debugging"), "tools": ("Python", "Thonny"), "mcps": ("mcp-debugger",), "template_dir": "Python"},
        "PowerShell": {"skills": ("powershell-scripting", "security-reviewer"), "tools": ("PowerShell (WinRM)",), "mcps": ("mcp-debugger",), "template_dir": "PowerShell"},
        "JavaScript / TypeScript / Node.js": {"skills": ("web-design-guidelines", "debugging-wizard", "security-reviewer"), "tools": ("NodeJS",), "mcps": ("mcp-debugger", "chrome-devtools"), "template_dir": "Python"},
        "PHP": {"skills": ("php-pro", "sql-pro", "security-reviewer", "mcp-live-debugging"), "tools": ("XAMPP",), "mcps": ("xdebug", "mcp-debugger"), "template_dir": "PHP"},
        "C# / VB.NET": {"skills": ("csharp-expert", "msbuild", "sql-pro", "mcp-live-debugging"), "tools": (".NET SDK",), "mcps": ("mcp-debugger",), "template_dir": "C# - VB.NET"},
        "C / C++": {"skills": ("cpp-pro", "security-reviewer", "mcp-live-debugging"), "tools": ("CMake",), "mcps": ("mcp-debugger",), "template_dir": "C - C++"},
        "Go": {"skills": ("debugging-wizard", "security-reviewer", "mcp-live-debugging"), "tools": ("Go (golang)",), "mcps": ("mcp-debugger",), "template_dir": "_Common"},
        "Rust": {"skills": ("debugging-wizard", "security-reviewer", "mcp-live-debugging"), "tools": ("Rust (rustc / cargo)",), "mcps": ("mcp-debugger",), "template_dir": "_Common"},
        "Excel VBA & Office Automation": {"skills": ("excel-vba-ops", "xlsx"), "tools": ("ExcelCLI",), "mcps": ("mcp-debugger",), "template_dir": "Excel VBA"},
        "SQL & Databases": {"skills": ("sql-pro", "security-reviewer"), "tools": ("SQLite / DB CLI",), "mcps": ("mcp-debugger",), "template_dir": "Python"},
        "Other / Custom Language": {"skills": ("debugging-wizard", "security-reviewer"), "tools": (), "mcps": ("mcp-debugger",), "template_dir": "_Common"},
    },
    "WordPress & Websites": {
        "WordPress (Local & Remote — Novamira / WP-CLI)": {
            "skills": ("wp-project-triage", "wp-plugin-development", "wp-wpcli-and-ops", "wp-performance", "php-pro", "sql-pro", "web-design-guidelines"),
            "tools": ("XAMPP", "WP-CLI", "Novamira", "SSH (OpenSSH / DPAPI)"),
            "mcps": ("xdebug", "chrome-devtools", "mcp-debugger"),
            "template_dir": "WordPress & Websites",
        },
        "Static / Custom Websites & Web Apps": {
            "skills": ("web-design-guidelines", "devops-engineer", "security-reviewer", "bash-scripting"),
            "tools": ("NodeJS", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)"),
            "mcps": ("chrome-devtools", "remote-ops"),
            "template_dir": "WordPress & Websites",
        },
        "E-Commerce / WooCommerce & Hosting Ops": {
            "skills": ("wp-wpcli-and-ops", "wp-performance", "sql-pro", "security-reviewer"),
            "tools": ("WP-CLI", "Novamira", "MySQL/MariaDB", "SSH (OpenSSH / DPAPI)"),
            "mcps": ("xdebug", "chrome-devtools", "remote-ops"),
            "template_dir": "WordPress & Websites",
        },
    },
}

_LEGACY_FLAT_TO_HIGH: dict[str, tuple[str, str]] = {
    "python": ("Software Application", "Python"),
    "powershell": ("Software Application", "PowerShell"),
    "php": ("Software Application", "PHP"),
    "c / c++": ("Software Application", "C / C++"),
    "excel vba": ("Software Application", "Excel VBA & Office Automation"),
    "c# / vb.net": ("Software Application", "C# / VB.NET"),
}


def list_project_types(custom_types: list[str] | tuple[str, ...] | None = None) -> list[str]:
    out = list(HIGH_LEVEL_PROJECT_TYPES)
    for ct in (custom_types or ()):
        s = str(ct or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def list_subcategories_for_type(
    project_type: str, custom_subcats: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    pt = str(project_type or "").strip()
    base = list((PROJECT_TAXONOMY.get(pt) or {}).keys())
    if not base:
        base = ["General"]
    for sc in (custom_subcats or ()):
        s = str(sc or "").strip()
        if s and s not in base:
            base.append(s)
    return base


def normalize_project_type_and_subcategories(
    raw_type: str, subcategories: list[str] | tuple[str, ...] | None = None,
) -> tuple[str, list[str]]:
    """Map legacy flat language Project Types to high-level ('Software Application', [subcat]) cleanly."""
    rt = str(raw_type or "IT Services").strip() or "IT Services"
    subs = [str(x).strip() for x in (subcategories or ()) if str(x).strip()]
    mapped = _LEGACY_FLAT_TO_HIGH.get(rt.lower())
    if mapped:
        hi, def_sub = mapped
        if def_sub not in subs:
            subs.insert(0, def_sub)
        return hi, subs
    return rt, subs


def resolve_subcategory_bundle(
    project_type: str, subcategories: list[str] | tuple[str, ...] | None = None,
) -> dict[str, list[str]]:
    """Aggregate baseline skills, tools, mcps, and template dirs for a high-level Type + Sub-Categories."""
    hi, subs = normalize_project_type_and_subcategories(project_type, subcategories)
    cat_map = PROJECT_TAXONOMY.get(hi) or {}
    skills: list[str] = []
    tools: list[str] = []
    mcps: list[str] = []
    tpl_dirs: list[str] = []
    use_subs = subs or (list(cat_map.keys())[:1] if cat_map else [])
    for sc in use_subs:
        info = cat_map.get(sc)
        if not isinstance(info, dict):
            continue
        for k, dst in (("skills", skills), ("tools", tools), ("mcps", mcps)):
            for it in (info.get(k) or ()):
                if it not in dst:
                    dst.append(it)
        td = str(info.get("template_dir") or "").strip()
        if td and td not in tpl_dirs:
            tpl_dirs.append(td)
    return {"project_type": [hi], "subcategories": subs, "skills": skills, "tools": tools, "mcps": mcps, "template_dirs": tpl_dirs}


def detect_installed_ides(app_root: Path | None = None) -> list[dict[str, str]]:
    """Detect already-installed IDEs/editors on Windows 11, macOS, and Linux (fast, zero-network)."""
    import shutil
    import sys

    root = Path(app_root) if app_root else _hp.get_app_root()
    found: list[dict[str, str]] = [
        {"id": "cline", "name": "Embedded Cline / CLI", "path": "built-in"},
    ]
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        lad = os.environ.get("LOCALAPPDATA", "")
        vs_hits = [
            p for base in (pf, pf86) if Path(base, "Microsoft Visual Studio").is_dir()
            for p in Path(base, "Microsoft Visual Studio").glob("*/*/Common7/IDE/devenv.exe")
        ]
        if vs_hits:
            found.append({"id": "visual_studio", "name": "Visual Studio", "path": str(vs_hits[0])})
        code_p = shutil.which("code") or (str(Path(lad, "Programs", "Microsoft VS Code", "Code.exe")) if lad and Path(lad, "Programs", "Microsoft VS Code", "Code.exe").is_file() else "")
        if code_p:
            found.append({"id": "vscode", "name": "VS Code", "path": code_p})
        nb_hits = list(Path(pf).glob("NetBeans*/netbeans/bin/netbeans64.exe")) if Path(pf).is_dir() else []
        if nb_hits or shutil.which("netbeans"):
            found.append({"id": "netbeans", "name": "Apache NetBeans", "path": str(nb_hits[0] if nb_hits else shutil.which("netbeans"))})
        jb_dir = Path(pf, "JetBrains")
        if jb_dir.is_dir() and any(jb_dir.iterdir()):
            found.append({"id": "jetbrains", "name": "JetBrains IDE", "path": str(jb_dir)})
        th = _hp.resolve_software_path(Path("Thonny") / "thonny.exe", root)
        if th.is_file() or shutil.which("thonny"):
            found.append({"id": "thonny", "name": "Thonny", "path": str(th if th.is_file() else shutil.which("thonny"))})
    else:
        for iid, nm, bins, app_p in (
            ("vscode", "VS Code", ("code",), "/Applications/Visual Studio Code.app"),
            ("netbeans", "Apache NetBeans", ("netbeans",), "/Applications/Apache NetBeans.app"),
            ("jetbrains", "JetBrains IDE", ("idea", "pycharm", "rider"), "/Applications/IntelliJ IDEA.app"),
            ("thonny", "Thonny", ("thonny",), "/Applications/Thonny.app"),
        ):
            hit = next((shutil.which(b) for b in bins if shutil.which(b)), None)
            if not hit and sys.platform == "darwin" and Path(app_p).exists():
                hit = app_p
            if hit:
                found.append({"id": iid, "name": nm, "path": str(hit)})
    return found
def _cap(
    cid: str, label: str, default: bool, subcat: str,
    skills: tuple[str, ...], tools: tuple[str, ...], mcps: tuple[str, ...],
    install_kind: str, install_label: str, install_id: str = "",
) -> dict:
    return {
        "id": cid, "label": label, "default": default, "subcat": subcat,
        "skills": skills, "tools": tools, "mcps": mcps,
        "install_kind": install_kind, "install_label": install_label, "install_id": install_id,
    }


PROJECT_TYPE_CAPABILITY_CHOICES: dict[str, list[dict]] = {
    "IT Services": [
        _cap("ssh_bash", "SSH & Bash (Linux / macOS)", True, "Linux (Debian/Ubuntu, Arch/Manjaro, RHEL)", ("bash-scripting", "cross-os-target-admin", "sysadmin-it-discovery"), ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)"), ("remote-ops",), "builtin", "Built-in OpenSSH / Git Bash"),
        _cap("ps_winrm", "PowerShell & WinRM (Windows)", True, "Microsoft Windows & Active Directory / Entra", ("powershell-scripting", "cross-os-target-admin", "sysadmin-incident-diagnosis"), ("PowerShell (WinRM)",), ("remote-ops",), "builtin", "Built-in PowerShell"),
        _cap("rdp", "Remote Desktop (RDP :3389)", False, "Microsoft Windows & Active Directory / Entra", ("cross-os-target-admin",), ("Remote Desktop UI (RDP :3389)",), ("remote-ops",), "builtin", "Built-in RDP"),
        _cap("docker", "Docker & Containers", False, "Docker & Docker Compose", ("devops-engineer", "bash-scripting"), ("Docker", "Docker Compose"), ("remote-ops",), "pkg_mgr", "Install Docker (winget / brew / apt)", "docker"),
        _cap("proxmox", "Proxmox & Virtualization", False, "Proxmox VE & Virtualization", ("devops-engineer", "monitoring-expert", "bash-scripting"), ("Proxmox CLI (qm/pct/pvesh)", "SSH (OpenSSH / DPAPI)"), ("remote-ops",), "builtin", "Uses SSH CLI"),
        _cap("open_interpreter", "Open Interpreter Support", False, "", ("open-interpreter-ops",), ("Open Interpreter",), ("open-interpreter",), "cline_guided", "Install Open Interpreter (isolated venv)", "open_interpreter"),
    ],
    "Software Application": [
        _cap("python", "Python", True, "Python", ("python-pro", "sql-pro", "security-reviewer"), ("Python", "Thonny"), ("mcp-debugger",), "builtin", "Bundled Portable Python"),
        _cap("csharp", "C# / .NET", False, "C# / VB.NET", ("csharp-expert", "msbuild", "sql-pro"), (".NET SDK",), ("mcp-debugger",), "pkg_mgr", "Install .NET SDK (winget / brew / apt)", "dotnet_sdk"),
        _cap("cpp", "C / C++", False, "C / C++", ("cpp-pro", "security-reviewer"), ("CMake",), ("mcp-debugger",), "pkg_mgr", "Install C/C++ Compiler & CMake", "cpp_toolchain"),
        _cap("go", "Go (Golang)", False, "Go", ("debugging-wizard", "security-reviewer", "mcp-live-debugging"), ("Go (golang)",), ("mcp-debugger",), "pkg_mgr", "Install Go (winget / brew / apt)", "golang"),
        _cap("rust", "Rust (Cargo / rustc)", False, "Rust", ("debugging-wizard", "security-reviewer", "mcp-live-debugging"), ("Rust (rustc / cargo)",), ("mcp-debugger",), "pkg_mgr", "Install Rust (rustup / winget / brew)", "rustup"),
        _cap("java", "Java (JDK + NetBeans)", False, "Other / Custom Language", ("debugging-wizard", "security-reviewer"), ("Java JDK", "Apache NetBeans"), ("mcp-debugger",), "pkg_mgr", "Install OpenJDK + Apache NetBeans", "openjdk_netbeans"),
        _cap("nodejs", "JavaScript / TypeScript / Node.js", False, "JavaScript / TypeScript / Node.js", ("web-design-guidelines", "debugging-wizard"), ("NodeJS",), ("mcp-debugger",), "builtin", "Bundled Portable Node.js"),
        _cap("php", "PHP", False, "PHP", ("php-pro", "sql-pro"), ("XAMPP",), ("xdebug",), "portable", "Download Portable XAMPP", "xampp"),
        _cap("powershell", "PowerShell Scripting", False, "PowerShell", ("powershell-scripting", "security-reviewer"), ("PowerShell (WinRM)",), (), "builtin", "Built-in PowerShell"),
        _cap("excel_vba", "Excel VBA", False, "Excel VBA & Office Automation", ("excel-vba-ops", "xlsx"), ("ExcelCLI",), (), "portable", "Download Portable ExcelCLI", "excel_cli"),
        _cap("live_debug", "Live Step Debugger (MCP)", True, "", ("mcp-live-debugging",), ("mcp-debugger MCP",), ("mcp-debugger",), "portable", "Download Portable Debugger MCP", "mcp_debugger"),
    ],
    "WordPress & Websites": [
        _cap("xampp_stack", "Local Web Stack (XAMPP)", True, "WordPress (Local & Remote — Novamira / WP-CLI)", ("wp-project-triage", "wp-plugin-development", "php-pro"), ("XAMPP",), (), "portable", "Download Portable XAMPP", "xampp"),
        _cap("wp_cli", "WP-CLI & WordPress Ops", True, "WordPress (Local & Remote — Novamira / WP-CLI)", ("wp-wpcli-and-ops", "wp-performance"), ("WP-CLI", "Novamira"), (), "portable", "Download Portable WP-CLI", "wp_cli"),
        _cap("xdebug", "PHP Live Debugging (Xdebug MCP)", False, "", ("mcp-live-debugging",), ("xdebug MCP",), ("xdebug",), "portable", "Download Portable Xdebug MCP", "xdebug_mcp"),
        _cap("web_devtools", "Browser DevTools Inspector (MCP)", True, "Static / Custom Websites & Web Apps", ("web-design-guidelines",), ("chrome-devtools MCP",), ("chrome-devtools",), "portable", "Download Chrome DevTools MCP", "chrome_devtools_mcp"),
        _cap("ssh_deploy", "Remote Hosting (SSH / SFTP)", True, "E-Commerce / WooCommerce & Hosting Ops", ("bash-scripting", "security-reviewer"), ("SSH (OpenSSH / DPAPI)",), ("remote-ops",), "builtin", "Built-in OpenSSH"),
    ],
    "Custom": [
        _cap("python", "Python", True, "", ("python-pro",), ("Python",), (), "builtin", "Bundled Portable Python"),
        _cap("nodejs", "Node.js / JS / TS", False, "", ("debugging-wizard",), ("NodeJS",), (), "builtin", "Bundled Portable Node.js"),
        _cap("ssh_bash", "SSH & Bash / Remote Ops", False, "", ("bash-scripting", "cross-os-target-admin"), ("SSH (OpenSSH / DPAPI)",), ("remote-ops",), "builtin", "Built-in OpenSSH"),
        _cap("ps_winrm", "PowerShell Scripting", False, "", ("powershell-scripting",), ("PowerShell (WinRM)",), (), "builtin", "Built-in PowerShell"),
        _cap("open_interpreter", "Open Interpreter Support", False, "", ("open-interpreter-ops",), ("Open Interpreter",), ("open-interpreter",), "cline_guided", "Install Open Interpreter", "open_interpreter"),
        _cap("live_debug", "Live Step Debugger (MCP)", False, "", ("mcp-live-debugging",), ("mcp-debugger MCP",), ("mcp-debugger",), "portable", "Download Portable Debugger MCP", "mcp_debugger"),
    ],
}
def detect_capability_software(cap_id: str, app_root: Path | None = None) -> tuple[bool, str]:
    """Fast local check returning (is_installed, human_status_badge) for a capability choice."""
    import shutil
    import sys

    root = Path(app_root) if app_root else _hp.get_app_root()
    cid = str(cap_id or "").strip().lower()
    if cid in ("ssh_bash", "ssh_deploy", "proxmox"):
        hit = shutil.which("ssh") or (r"C:\Windows\System32\OpenSSH\ssh.exe" if sys.platform == "win32" and Path(r"C:\Windows\System32\OpenSSH\ssh.exe").is_file() else "")
        return (bool(hit), "Installed (OpenSSH)" if hit else "Not detected")
    if cid in ("ps_winrm", "powershell"):
        hit = shutil.which("pwsh") or shutil.which("powershell")
        return (bool(hit), "Installed (PowerShell)" if hit else "Not detected")
    if cid == "rdp":
        return (True, "Built-in (RDP)") if sys.platform == "win32" else (bool(shutil.which("xfreerdp")), "Installed" if shutil.which("xfreerdp") else "Optional RDP client")
    if cid == "python":
        py = _hp.resolve_software_path(Path("Thonny") / "python.exe", root)
        return (True, "Installed (Python)") if (py.is_file() or shutil.which("python") or shutil.which("python3")) else (False, "Not detected")
    if cid == "nodejs":
        nd = _hp.resolve_software_path(Path("NodeJS") / "node.exe", root)
        return (True, "Installed (Node.js)") if (nd.is_file() or shutil.which("node")) else (False, "Not detected")
    if cid == "docker":
        return (True, "Installed (Docker)") if shutil.which("docker") else (False, "Not detected")
    if cid == "open_interpreter":
        oi = shutil.which("interpreter") or str(root / "Software" / "OpenInterpreter" / "Scripts" / "interpreter.exe")
        ok = bool(oi and Path(oi).is_file())
        return (ok, "Installed (Open Interpreter)" if ok else "Not detected")
    if cid == "csharp":
        ides = [i["name"] for i in detect_installed_ides(root) if i["id"] == "visual_studio"]
        if shutil.which("dotnet") or ides:
            lbl = " & ".join((["Visual Studio"] if ides else []) + ([".NET SDK"] if shutil.which("dotnet") else []))
            return True, f"Installed ({lbl})"
        return False, "Not detected"
    if cid == "cpp":
        if shutil.which("g++") or shutil.which("clang++") or shutil.which("cl") or shutil.which("cmake"):
            return True, "Installed (C/C++ toolchain)"
        return False, "Not detected"
    if cid == "go":
        go_bin = shutil.which("go") or (r"C:\Program Files\Go\bin\go.exe" if sys.platform == "win32" and Path(r"C:\Program Files\Go\bin\go.exe").is_file() else "")
        if not go_bin and sys.platform != "win32" and Path("/usr/local/go/bin/go").is_file():
            go_bin = "/usr/local/go/bin/go"
        return (True, "Installed (Go)") if go_bin else (False, "Not detected")
    if cid == "rust":
        cargo_home = Path.home() / ".cargo" / "bin" / ("rustc.exe" if sys.platform == "win32" else "rustc")
        if shutil.which("rustc") or shutil.which("cargo") or cargo_home.is_file():
            return True, "Installed (Rust / Cargo)"
        return False, "Not detected"
    if cid == "java":
        ides = [i["name"] for i in detect_installed_ides(root) if i["id"] in ("netbeans", "jetbrains")]
        if shutil.which("javac"):
            return True, f"Installed (JDK{(' + ' + ides[0]) if ides else ''})"
        return False, "Not detected"
    if cid in ("php", "xampp_stack"):
        return (True, "Installed (XAMPP / PHP)") if (Path(r"C:\xampp\php\php.exe").is_file() or shutil.which("php")) else (False, "Not detected")
    if cid == "wp_cli":
        wp_p = _hp.resolve_software_path(Path("WP-CLI") / "wp-cli.phar", root)
        return (True, "Installed (WP-CLI)") if (wp_p.is_file() or shutil.which("wp")) else (False, "Not detected")
    if cid == "excel_vba":
        ex_p = _hp.resolve_software_path(Path("ExcelCLI") / "vba-edit.exe", root)
        return (True, "Installed (ExcelCLI)") if (ex_p.is_file() or shutil.which("vba-edit")) else (False, "Not detected")
    if cid in ("live_debug", "xdebug", "web_devtools"):
        dbg_d = root / "Software" / "DebugTools"
        ok = dbg_d.is_dir() and any(dbg_d.iterdir())
        return (ok, "Installed (Portable MCP)" if ok else "Not detected")
    return False, "Optional"


def list_capability_choices_for_type(project_type: str, app_root: Path | None = None) -> list[dict]:
    """Return context-filtered Skills & Tools choices annotated with live local detection + 1 curated FOSS install option."""
    pt = str(project_type or "").strip()
    base = PROJECT_TYPE_CAPABILITY_CHOICES.get(pt) or PROJECT_TYPE_CAPABILITY_CHOICES["Custom"]
    out: list[dict] = []
    for item in base:
        row = dict(item)
        inst_ok, det_txt = detect_capability_software(row["id"], app_root=app_root)
        row["installed"] = inst_ok
        row["detected_detail"] = det_txt
        out.append(row)
    return out


def get_common_template_dir(templates_root: Path | None = None) -> Path:
    """Return the shared cross-platform reusable template folder under Templates\\_Common."""
    base = templates_root or TEMPLATES_ROOT
    return base / COMMON_TEMPLATE_DIR_NAME


def get_platform_template_dir(
    platform: str,
    templates_root: Path | None = None,
    *,
    subcategories: list[str] | tuple[str, ...] | None = None,
) -> Path:
    """Return the disk template folder for the given Platform / high-level Type + Sub-Category under Templates\\."""
    base = templates_root or TEMPLATES_ROOT
    if subcategories:
        bundle = resolve_subcategory_bundle(platform, subcategories)
        for td in bundle.get("template_dirs") or []:
            cand = base / td
            if cand.is_dir():
                return cand
    sub = PLATFORM_TEMPLATE_DIRS.get(platform, platform.replace("/", "-").strip() or "IT Services")
    cand = base / sub
    return cand if cand.is_dir() else (base / COMMON_TEMPLATE_DIR_NAME)


def _substitute_placeholders(obj, variables: dict[str, str]):
    if isinstance(obj, str):
        out = obj
        for k, v in variables.items():
            out = out.replace("{{" + k + "}}", str(v))
        return out
    if isinstance(obj, list):
        return [_substitute_placeholders(x, variables) for x in obj]
    if isinstance(obj, dict):
        return {k: _substitute_placeholders(v, variables) for k, v in obj.items()}
    return obj


def build_merged_task_packs(
    platform: str,
    variables: dict[str, str] | None = None,
    templates_root: Path | None = None,
) -> dict:
    """Merge Projects\\Templates\\_Common\\task_packs.json + <Platform>\\task_packs.json with placeholder substitution."""
    vars_map = dict(variables or {})
    merged: list[dict] = []
    seen_ids: set[str] = set()
    for path in (
        get_common_template_dir(templates_root) / TASK_PACKS_JSON_NAME,
        get_platform_template_dir(platform, templates_root) / TASK_PACKS_JSON_NAME,
    ):
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        for pack in doc.get("packs") or []:
            if not isinstance(pack, dict):
                continue
            pid = str(pack.get("pack_id") or "").strip()
            if not pid or pid in seen_ids:
                continue
            seen_ids.add(pid)
            merged.append(_substitute_placeholders(pack, vars_map))
    return {
        "schema_version": "1.0",
        "project_name": vars_map.get("PROJECT_NAME", ""),
        "platform": platform,
        "generated_at": vars_map.get("DATE", _dt.date.today().isoformat()),
        "packs": merged,
    }


def _render_template_file(tpl_path: Path, variables: dict[str, str]) -> str | None:
    if not tpl_path.is_file():
        return None
    try:
        txt = tpl_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    for k, v in variables.items():
        txt = txt.replace("{{" + k + "}}", str(v))
    return txt

_COMMON_ARTIFACT_IGNORES = """# Logs, transcripts, release binaries & non-code artifacts (prevent search pollution)
Logs/
History/
**/cline_session/
Releases/
**/*.log
**/*.jsonl
Cline_History*.txt
**/*.exe
**/*.lnk
**/*.docx
**/*.pdf
**/*.pptx
"""

_COMMON_SECRET_IGNORES = """# Credentials, keys, secrets & sensitive exports (never send to Cloud LLMs)
**/*.env
**/*.env.*
**/*.key
**/*.pem
**/*.pfx
**/*.p12
**/*.kdbx
**/*.dpapi
**/*vault*
**/*secret*
**/*credential*
**/*password*
"""

_TOPIC_IGNORES: dict[str, str] = {
    "IT Services": """# SysAdmin diagnostic artifacts, dumps & archives
**/*.evtx
**/*.dmp
**/*.zip
**/*.tar.gz
**/*.xml
""",
    "WordPress & Websites": """# WordPress sensitive config, media uploads, caches & archives
wp-config.php
wp-content/uploads/
wp-content/cache/
wp-content/wflogs/
wp-content/ai1wm-backups/
node_modules/
vendor/
**/*.sql
**/*.sql.gz
**/*.zip
""",
    "Python": """# Python virtualenvs, bytecode, build artifacts & caches (prefer .venv/)
.venv/
.build_venv/
*_venv/
venv/
env/
__pycache__/
*.py[cod]
.pytest_cache/
.mypy_cache/
.ruff_cache/
dist/
build/
*.egg-info/
""",
    "PowerShell": """# PowerShell transcripts, test outputs & archives
TestResults/
**/*.transcript
**/*.xml
**/*.zip
""",
    "PHP": """# PHP dependencies, caches & sensitive configs
vendor/
node_modules/
.phpunit.result.cache
**/*.sql
""",
    "C / C++": """# C/C++ build outputs, object files & CMake artifacts
build/
out/
cmake-build-*/
*.o
*.obj
*.dll
*.so
*.dylib
*.pdb
*.ilk
""",
    "Excel VBA": """# Excel backups, lock files & temporary artifacts
Backups/
~$*.xls*
*.tmp
*.bak
""",
    "C# / VB.NET": """# .NET build outputs, IDE caches & packages
bin/
obj/
.vs/
packages/
TestResults/
*.user
*.suo
""",
}

_TOPIC_CONTEXT_PROMPTS: dict[str, str] = {
    "IT Services": (
        "You are assisting with a SysAdmin diagnostics, administration, and repair project.\n"
        "Follow read-only-first diagnostics across all active targets and folders, summarize root cause, "
        "exact repair steps, and rollback commands before any mutating action, never expose credentials, "
        "and keep remote output truncated at the source."
    ),
    "WordPress & Websites": (
        "You are assisting with a WordPress & Websites development/maintenance project.\n"
        "Respect the configured Web Server and Database stack, isolate local development/testing settings "
        "from live production hosting, verify WordPress/PHP/plugin APIs before editing, and protect wp-config.php "
        "and database credentials."
    ),
    "Python": (
        "You are assisting with a Python software development and automation project.\n"
        "Keep all code clean, compact, and succinct; follow Python 3 conventions, keep dependencies minimal and well-documented, "
        "write repeatable automated verification tests, and validate all edits before finishing."
    ),
    "PowerShell": (
        "You are assisting with a PowerShell 5.1 / PowerShell 7 (pwsh) scripting and automation project.\n"
        "Keep all code clean, compact, and succinct; use ASCII-safe UTF-8 (no BOM), typed param() blocks, -LiteralPath, "
        "strict error handling, safe native quoting, and validate every edit via Parser::ParseFile and Pester."
    ),
    "PHP": (
        "You are assisting with a modern PHP 8.x application or API project.\n"
        "Use strict typing, parameterized queries, output escaping, Composer autoloading where appropriate, "
        "and validate syntax (php -l) and Xdebug/PHPUnit checks before finishing."
    ),
    "C / C++": (
        "You are assisting with a C / C++ systems or application project.\n"
        "Prefer modern C++ (RAII, smart pointers, const-correctness), clean CMake/compiler flags with warnings enabled, "
        "memory-safety verification, and repeatable build & test validation."
    ),
    "Excel VBA": (
        "You are assisting with an Excel VBA automation project.\n"
        "Use vba-edit (excel-vba CLI) workflows cleanly, keep workbook backups before modifying macros, "
        "maintain clean module exports under src/, and verify VBA syntax and Excel Win32 API calls."
    ),
    "C# / VB.NET": (
        "You are assisting with a C# / VB.NET (.NET) application project.\n"
        "Follow established solution/project structure, target the configured .NET SDK cleanly, "
        "keep build/test steps repeatable via dotnet CLI, and validate compilation and tests after changes."
    ),
}

_TOPIC_SPEC_TEMPLATES: dict[str, str] = {
    "IT Services": (
        "- **Scope:** Systems, services, and network paths covered by this project.\n"
        "- **Safety & Rollback:** Read-only diagnostics first; document exact repair & rollback commands.\n"
        "- **Verification:** Commands and expected outputs confirming healthy post-fix state."
    ),
    "WordPress & Websites": (
        "- **Site & Stack:** Web Server={web_server}, Database={database}.\n"
        "- **Functional Requirements:** Theme, plugin, layout, and performance goals.\n"
        "- **Deployment Guardrails:** Keep local dev flags/tools out of production."
    ),
    "Python": (
        "- **Runtime & Dependencies:** Python version, virtual environment / portable runtime, and packages.\n"
        "- **Functional Requirements:** CLI/GUI entry points, inputs, outputs, and edge cases.\n"
        "- **Verification:** Automated test commands and acceptance criteria."
    ),
    "PowerShell": (
        "- **Runtime & Compatibility:** Windows PowerShell 5.1 and/or PowerShell 7 (`pwsh`), required modules.\n"
        "- **Functional Requirements:** Script entry points, typed parameters, `-WhatIf` safety, and error handling.\n"
        "- **Verification:** AST `Parser::ParseFile`, `PSScriptAnalyzer`, and `Pester` acceptance criteria."
    ),
    "PHP": (
        "- **Runtime & Stack:** PHP 8.x version, XAMPP/Apache/PHP-FPM, Composer packages, and DB driver.\n"
        "- **Functional Requirements:** Routes, APIs, business logic, and security validation.\n"
        "- **Verification:** `php -l`, PHPUnit/Xdebug checks, and acceptance criteria."
    ),
    "C / C++": (
        "- **Toolchain & Standard:** Compiler (MSVC/GCC/Clang), C++17/20/23 standard, and CMake/build target.\n"
        "- **Functional Requirements:** Public headers, data ownership/RAII, performance & error handling.\n"
        "- **Verification:** Clean build, sanitizer/unit tests, and acceptance criteria."
    ),
    "Excel VBA": (
        "- **Workbook & Modules:** Target .xlsm/.xlsb workbook(s), exported modules in src/, and Backup policy.\n"
        "- **Functional Requirements:** Macro entry points, sheet layouts, formulas, and error handling.\n"
        "- **Verification:** Backup confirmation and macro execution checks."
    ),
    "C# / VB.NET": (
        "- **Target Framework:** .NET SDK / runtime version, solution & project layout.\n"
        "- **Functional Requirements:** Features, interfaces, data contracts, and error handling.\n"
        "- **Verification:** `dotnet build` and `dotnet test` acceptance criteria."
    ),
}

_TOPIC_RULES_BODY: dict[str, str] = {
    "IT Services": """## SysAdmin Operational Rules
- **Read-Only First:** Run non-mutating diagnostics before proposing any system change.
- **Two-Phase Repair:** Present root cause, exact repair command, and rollback step before mutating a host.
- **Remote Execution:** Use `SysAdmin\\bin\\sysadmin-run.ps1 -Target <alias> -Command '<cmd>'` for connected temporary targets; never invent raw ssh commands or install SSH keys on temporary client machines.
- **Credential Protection:** Never print, log, or upload passwords, API keys, private keys, or DPAPI files. Never inspect remote credential files while a Cloud LLM is active.
- **Output Discipline:** Truncate remote command output at the source (`| head -n 60`, `| tail -n 60`, `Select-Object -First 30`).
""",
    "WordPress & Websites": """## WordPress & Websites Rules
- **Local vs Live Safety:** Never push local dev flags (`WP_ENVIRONMENT_TYPE='local'`, debug toggles, local tooling) to live hosting.
- **Credential Protection:** Never expose `wp-config.php` secrets, database passwords, salts, or API keys.
- **Verification:** Verify PHP syntax (`php -l`), WordPress hooks/APIs, and browser rendering after changes.
""",
    "Python": """## Python Engineering Rules
- **Code Quality:** All coding must be clean, compact, and succinct; keep modules focused, readable, and compatible with the project's Python runtime.
- **Verification:** Compile (`py_compile`) and run automated tests after every change.
- **Environment Hygiene:** Keep secrets in local environment variables (excluded by `.clineignore`), never hardcoded.
""",
    "PowerShell": """## PowerShell Engineering Rules
- **Code Quality:** All coding must be clean, compact, and succinct; prefer built-in cmdlets, small focused functions, and minimal boilerplate.
- **PowerShell 5.1 / 7 Hygiene:** Keep `.ps1`/`.psm1` files ASCII-safe UTF-8 (no BOM), use `[CmdletBinding()]`, typed `param(...)`, `-LiteralPath`, and safe native executable quoting.
- **Verification:** Validate every `.ps1`/`.psm1` edit via `[System.Management.Automation.Language.Parser]::ParseFile(...)` and Pester / `-WhatIf` checks.
- **Secrets:** Keep credentials in Windows DPAPI or `.clineignore`-excluded env files, never hardcoded.
""",
    "PHP": """## PHP Engineering Rules
- **Type Safety & Security:** Use `declare(strict_types=1);`, parameterized SQL queries, and strict output escaping.
- **Verification:** Run `php -l` syntax checks, PHPUnit/automated tests, and Xdebug (:9003) live debugging when diagnosing runtime faults.
- **Secrets:** Keep DB credentials and API tokens in `.env` (excluded by `.clineignore`), never committed.
""",
    "C / C++": """## C / C++ Engineering Rules
- **Safety & Modern C++:** Prefer RAII, smart pointers, `const`-correctness, and warning-clean builds (`-Wall -Wextra` / `/W4`).
- **Verification:** Build cleanly, run unit tests/sanitizers, and use `mcp-debugger` (LLDB/GDB) for runtime crashes or memory faults.
""",
    "Excel VBA": """## Excel VBA Engineering Rules
- **Backup First:** Always ensure a fresh workbook backup exists under `Backups/` before importing or modifying VBA modules.
- **Source Control Friendly:** Keep exported `.bas` / `.cls` / `.frm` files clean under `src/` and avoid modifying binary workbooks blindly.
- **Verification:** Confirm Option Explicit, 64-bit `PtrSafe` declarations, error handling, and clean import/export round-trips.
""",
    "C# / VB.NET": """## C# / VB.NET Engineering Rules
- **Build & Test Gate:** Run `dotnet build` and `dotnet test` after code changes and confirm zero new warnings/errors.
- **Clean Architecture:** Follow existing solution conventions, naming standards, and dependency injection patterns.
- **Secrets:** Use user-secrets or environment variables; never commit connection strings or keys.
""",
}

_PLATFORM_DOCS_HINTS: dict[str, str] = {
    "IT Services": "Windows/AD/PowerShell -> `docs_ms_learn` | Networking/RFCs -> `docs_ietf_rfc` | macOS -> `docs_apple` | Linux -> `docs_linux_wiki`/`docs_tldr` | CVEs -> `docs_cve_intel` | Docker/Nginx -> `docs_context7`",
    "WordPress & Websites": "WordPress -> `docs_wordpress` | PHP 8 -> `docs_php` | HTML/CSS/JS/HTTP -> `docs_mdn`",
    "Python": "Python 3 stdlib/APIs -> `docs_python` | Third-party libs -> `docs_context7`",
    "PowerShell": "PowerShell/Windows/AD -> `docs_ms_learn` | CLI flags -> `docs_tldr`",
    "PHP": "PHP 8 -> `docs_php` | HTML/CSS/JS/HTTP -> `docs_mdn`",
    "C / C++": "CLI/compiler flags -> `docs_tldr` | Libraries -> `docs_context7`",
    "Excel VBA": "Excel/Office/Win32 -> `docs_ms_learn`",
    "C# / VB.NET": ".NET/C#/Azure -> `docs_ms_learn`",
}


def render_cross_os_rules_block(
    primary_platform: str = "IT Services",
    extra_platforms: list[str] | tuple[str, ...] | None = None,
) -> str:
    """Render a concise, platform-scoped HUB:CROSS_OS_OPS block (zero unrelated domain bloat)."""
    plats: list[str] = []
    for p in [primary_platform, *(extra_platforms or ())]:
        s = str(p or "").strip()
        if s and s not in plats:
            plats.append(s)
    is_ops = any(p in ("IT Services", "PowerShell") for p in plats)
    docs_parts: list[str] = []
    for p in plats:
        hint = _PLATFORM_DOCS_HINTS.get(p)
        if hint and hint not in docs_parts:
            docs_parts.append(hint)
    docs_line = " | ".join(docs_parts) if docs_parts else "CLI flags -> `docs_tldr`"
    lines = [
        "<!-- HUB:CROSS_OS_OPS:START -->",
        "## Default Cross-OS Target Administration Rules",
        "- **Clean, Compact & Succinct Coding (Mandatory):** All code must be clean, compact, and succinct — clear, idiomatic, minimal, with zero dead code or boilerplate.",
        "- **Default OS Shell:** Use **PowerShell** (`powershell-scripting`) on Windows and **Bash** (`bash-scripting`) on Linux/macOS.",
        "- **Output & Session Discipline:** Cap directory/log commands (`-Depth 2`, `Select-Object -First 30`, `| head -n 60`); avoid re-reading unchanged files already in context; keep one focused phase per Cline session (<40 messages).",
    ]
    if is_ops:
        lines.append(
            "- **Remote Targets (Read-Only First):** Run `SysAdmin\\bin\\sysadmin-run.ps1 -Target <alias> -Command \"<cmd>\"` "
            "(WinRM for Windows, OpenSSH+DPAPI for macOS/Linux; zero SSH keys on temporary hosts). Present root cause, backup, exact change, and rollback before mutating."
        )
    lines.append(f"- **Authoritative Docs (only when `docs-hub` MCP is enabled):** {docs_line}.")
    lines.append("- **Strict Security:** Never print, log, or commit passwords, API keys, private keys, or DPAPI blobs; never send secrets to Cloud LLMs.")
    lines.append("<!-- HUB:CROSS_OS_OPS:END -->")
    return "\n".join(lines)


DEFAULT_CROSS_OS_RULES_BLOCK = render_cross_os_rules_block("IT Services")


def is_reparse_or_symlink(path: str | Path) -> bool:
    """Return True if path is a POSIX symlink or Windows NTFS directory junction / reparse point."""
    p = Path(path)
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
    if os.name == "nt":
        try:
            st = os.lstat(str(p))
            return bool(getattr(st, "st_file_attributes", 0) & 0x0400)
        except OSError:
            return False
    return False


def ensure_project_junction(
    project_dir: str | Path,
    project_name: str = "",
    *,
    projects_root: Path | None = None,
) -> dict:
    """No-op compatibility stub: Data\\hub.db is the sole project registry (never creates Projects\\ links or .project_link.json files)."""
    raw = str(project_dir or "").strip()
    if not raw:
        return {"ok": False, "status": "missing", "link_path": "", "target_path": ""}
    try:
        target = Path(raw).resolve()
    except OSError:
        return {"ok": False, "status": "missing", "link_path": "", "target_path": raw}
    if not target.is_dir():
        return {"ok": False, "status": "missing", "link_path": "", "target_path": str(target)}
    return {"ok": True, "status": "db_only", "kind": "db_registry", "link_path": "", "target_path": str(target)}


def _hub_state_path() -> Path:
    if _hp.is_portable_install():
        port = _hp.get_portable_data_dir() / "state.json"
        if not port.is_file():
            legacy = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "DevHub" / "state.json"
            if legacy.is_file():
                try:
                    port.parent.mkdir(parents=True, exist_ok=True)
                    port.write_text(legacy.read_text(encoding="utf-8", errors="ignore"), encoding="utf-8")
                except Exception:
                    pass
        return port
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "DevHub" / "state.json"


def save_last_project(project_dir: str) -> None:
    p = _hub_state_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {}
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        norm = str(Path(project_dir))
        data["last_project_dir"] = norm
        recents = [str(Path(x)) for x in data.get("recent_projects", []) if str(x).strip()]
        recents = [norm] + [r for r in recents if r.lower() != norm.lower()]
        data["recent_projects"] = recents[:10]
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def clear_last_project() -> None:
    """Clear remembered last_project_dir so Hub starts cleanly without re-opening a closed project."""
    p = _hub_state_path()
    try:
        if not p.is_file():
            return
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "last_project_dir" in data:
            data["last_project_dir"] = ""
            p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_last_project() -> str:
    p = _hub_state_path()
    if not p.is_file():
        return ""
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        d = str(data.get("last_project_dir") or "").strip()
        if d and (Path(d) / PROJECT_MD_NAME).is_file():
            return d
    except Exception:
        pass
    return ""


def clear_last_project(match_dir: str = "") -> None:
    """Clear last_project_dir in state.json (optionally only when matching match_dir)."""
    p = _hub_state_path()
    if not p.is_file():
        return
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        cur = str(data.get("last_project_dir") or "").strip()
        if not match_dir or (cur and cur.lower().rstrip("\\/") == str(Path(match_dir)).lower().rstrip("\\/")):
            data["last_project_dir"] = ""
            p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def resolve_project_root(folder: str | Path) -> dict:
    """Resolve the Project root folder containing Project.md (accepting Project.md file, root folder, or subfolder)."""
    raw = str(folder or "").strip()
    if not raw:
        return {"found": False, "root": "", "resolved_from_subfolder": False, "project_md": "", "message": "No Project.md or folder selected."}
    p = Path(raw).resolve()
    if p.is_file():
        if p.name.lower() == PROJECT_MD_NAME.lower():
            return {"found": True, "root": str(p.parent), "resolved_from_subfolder": False, "project_md": str(p), "message": ""}
        if (p.parent / PROJECT_MD_NAME).is_file():
            return {"found": True, "root": str(p.parent), "resolved_from_subfolder": False, "project_md": str(p.parent / PROJECT_MD_NAME), "message": ""}
        return {
            "found": False, "root": "", "resolved_from_subfolder": False, "project_md": "",
            "message": f"Selected file '{p.name}' is not {PROJECT_MD_NAME}. Select a {PROJECT_MD_NAME} file.",
        }
    if not p.is_dir():
        return {"found": False, "root": "", "resolved_from_subfolder": False, "project_md": "", "message": f"Path does not exist: {p}"}
    direct = p / PROJECT_MD_NAME
    if direct.is_file():
        return {"found": True, "root": str(p), "resolved_from_subfolder": False, "project_md": str(direct), "message": ""}
    for anc in p.parents:
        cand = anc / PROJECT_MD_NAME
        if cand.is_file():
            return {
                "found": True, "root": str(anc), "resolved_from_subfolder": True, "project_md": str(cand),
                "message": f"Resolved Project root '{anc}' (contains {PROJECT_MD_NAME}) from subfolder '{p}'.",
            }
    return {
        "found": False, "root": "", "resolved_from_subfolder": False, "project_md": "",
        "message": f"No {PROJECT_MD_NAME} found in '{p}'. Select a {PROJECT_MD_NAME} file.",
    }


def discover_projects(projects_root: Path | None = None, *, db_path: Path | None = None) -> list[dict]:
    """List all valid Projects registered in Data\\hub.db (sole project registry), plus workspace root and optional explicit scan root."""
    out: list[dict] = []
    seen: set[str] = set()

    def _add(cand: Path) -> None:
        if not cand.is_dir() or not (cand / PROJECT_MD_NAME).is_file():
            return
        key = str(cand.resolve()).lower().rstrip("\\/")
        if key in seen:
            return
        info = load_project(str(cand))
        if info.get("exists"):
            seen.add(key)
            out.append(info)

    if projects_root is None:
        _add(IDE_ROOT)
        try:
            for pr in db.query_projects_and_tasks(db_path=db_path):
                fp = str(pr.get("folder_path") or "").strip()
                if fp:
                    _add(Path(fp))
        except Exception:
            pass
    elif projects_root.is_dir():
        for child in sorted(projects_root.iterdir(), key=lambda x: x.name.lower()):
            if not child.is_dir() or child.name.lower() == "templates":
                continue
            _add(child)
    return out


def normalize_folders(project_dir: str, extra_folders: list[str] | None = None) -> list[str]:
    """Return deduplicated folder list with project_dir ALWAYS first."""
    primary = str(Path(project_dir)) if (project_dir or "").strip() else ""
    out: list[str] = []
    seen: set[str] = set()
    if primary:
        out.append(primary)
        seen.add(primary.lower().rstrip("\\/"))
    for f in extra_folders or []:
        s = (f or "").strip()
        if not s:
            continue
        norm = str(Path(s))
        key = norm.lower().rstrip("\\/")
        if key and key not in seen:
            out.append(norm)
            seen.add(key)
    return out


def _render_meta_block(
    project_name: str,
    platform: str,
    project_dir: str,
    web_server: str = "",
    database: str = "",
    description: str = "",
    cline_session_id: str = "",
) -> str:
    today = _dt.date.today().isoformat()
    lines = [
        "<!-- HUB:META:START -->",
        f"- **Project Name:** {project_name}",
        f"- **Platform:** {platform}",
        f"- **Project Folder:** `{project_dir}`",
    ]
    clean_desc = vault.redact_secrets((description or "").strip()).replace("\n", " ")[:300]
    if clean_desc:
        lines.append(f"- **Description:** {clean_desc}")
    if platform == "WordPress & Websites" and (web_server or database):
        lines.append(f"- **Web Server:** {web_server or 'unspecified'}")
        lines.append(f"- **Database:** {database or 'unspecified'}")
    if (cline_session_id or "").strip():
        lines.append(f"- **Cline Session ID:** `{cline_session_id.strip()}`")
    lines.append(f"- **Last Updated:** {today}")
    lines.append("<!-- HUB:META:END -->")
    return "\n".join(lines)


_STANDARD_ROOT_DOCS = frozenset({
    "project.md", "specifications.md", "testing.md", "readme.md", "changelog.md",
    "contributing.md", "security.md", "license", "license.md", "license.txt",
    "requirements.txt", "constraints.txt", "task_packs.json",
})
_BINARY_DISTRACTION_EXTS = frozenset({
    ".docx", ".doc", ".pdf", ".pptx", ".ppt", ".lnk", ".exe", ".dll", ".msi",
    ".zip", ".7z", ".rar", ".tar", ".gz", ".iso",
})
_MOVABLE_REF_EXTS = frozenset({".docx", ".doc", ".pdf", ".pptx", ".ppt", ".txt", ".md"})
_STALE_DIR_RE = re.compile(
    r"(?i)(?:--|_(?:old|bak|backup|copy|tmp)$|^(\.build_venv|.*_venv|build|dist|releases|__pycache__|node_modules|vendor)$)"
)


def scan_spurious_artifacts(project_dir: str | Path, platform: str = "") -> list[dict]:
    """Scan a project folder root for pre-existing non-code distractions, binaries, transcripts & stale folders."""
    root = Path(project_dir)
    if not root.is_dir():
        return []
    found: list[dict] = []
    seen: set[str] = set()
    pf = (platform or "").strip()
    try:
        entries = sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError:
        return []
    for ent in entries[:250]:
        name, low = ent.name, ent.name.lower()
        if low in (".git", ".cline", "tasks", "logs", "history", "bin", "src", "tests", "config", "docs"):
            continue
        if low in _STANDARD_ROOT_DOCS or low.startswith(".clinerules") or low in (".clineignore", ".gitignore", ".ignore"):
            continue
        if ent.is_dir():
            if is_reparse_or_symlink(ent):
                continue
            if _STALE_DIR_RE.search(name):
                rel = f"{name}/"
                if rel.lower() not in seen:
                    seen.add(rel.lower())
                    is_vb = any(k in low for k in ("venv", "build", "dist", "node_modules", "vendor", "pycache", "releases"))
                    found.append({
                        "rel_path": rel, "kind": "venv_build" if is_vb else "stale_dir",
                        "size_bytes": 0, "reason": "Build/venv/release folder" if is_vb else "Stale/backup folder",
                        "recommended_ignore": True, "movable_ref": False,
                    })
            continue
        if not ent.is_file():
            continue
        ext = ent.suffix.lower()
        try:
            sz = int(ent.stat().st_size)
        except OSError:
            sz = 0
        kind, reason, movable = "", "", False
        if low.startswith("cline_history") and ext in (".txt", ".md", ".log"):
            kind, reason = "transcript", "Past AI transcript (causes search self-poisoning)"
        elif ext in (".log", ".jsonl", ".bak", ".tmp"):
            kind, reason = "log_temp", "Log / temporary file"
        elif ext in _BINARY_DISTRACTION_EXTS or (ext in (".xlsx", ".xls", ".xlsm", ".xlsb") and pf != "Excel VBA"):
            kind, reason, movable = "binary", "Binary / Office / shortcut artifact", ext in _MOVABLE_REF_EXTS
        elif ext in (".txt", ".md"):
            kind, reason, movable = "reference_doc", "Unrecognized root reference note", True
        if kind and low not in seen:
            seen.add(low)
            found.append({
                "rel_path": name, "kind": kind, "size_bytes": sz, "reason": reason,
                "recommended_ignore": True, "movable_ref": movable,
            })
    return found


def organize_reference_artifacts(project_dir: str | Path, rel_paths: list[str] | None) -> list[str]:
    """Non-destructively move selected reference docs (.docx/.pdf/.txt/.md) into docs\\reference\\."""
    root = Path(project_dir)
    if not root.is_dir() or not rel_paths:
        return []
    dest_dir = root / "docs" / "reference"
    moved: list[str] = []
    for rp in rel_paths:
        clean = str(rp or "").strip().strip("/\\")
        if not clean or "/" in clean or "\\" in clean:
            continue
        src = root / clean
        if not src.is_file() or src.suffix.lower() not in _MOVABLE_REF_EXTS:
            continue
        dest_dir.mkdir(parents=True, exist_ok=True)
        dst = dest_dir / src.name
        if dst.exists():
            continue
        try:
            src.replace(dst)
            moved.append(clean)
        except OSError:
            continue
    return moved


def _render_llm_block(llm_slots: list[dict] | None = None) -> str:
    """Render High-Level LLM Server / Model configuration WITHOUT any API keys."""
    lines = [
        "<!-- HUB:LLM:START -->",
        "## Hub LLM Configuration",
        "*(AI Primer Agent coding LLM slots — distinct from any target application's own LLM configuration.)*",
        "",
        "| Slot | Server Name | Tier | Provider | Model | Base URL | Enabled |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :---: |",
    ]
    slots = sorted((llm_slots or []), key=lambda s: int(s.get("slot", 0) or 0))
    if not slots:
        lines.append("| - | *(default)* | - | - | - | - | - |")
    else:
        for s in slots:
            lines.append(
                f"| {_safe_cell(s.get('slot', ''))} | {_safe_cell(s.get('name', ''))} "
                f"| {_safe_cell(s.get('tier', ''))} | {_safe_cell(s.get('provider', ''))} "
                f"| {_safe_cell(s.get('model', ''))} | {_safe_cell(s.get('base_url', ''))} "
                f"| {'Yes' if s.get('enabled', 1) else 'No'} |"
            )
    lines.append("<!-- HUB:LLM:END -->")
    return "\n".join(lines)


def _render_folders_block(project_dir: str, extra_folders: list[str] | None = None) -> str:
    folders = normalize_folders(project_dir, extra_folders)
    lines = [
        "<!-- HUB:FOLDERS:START -->",
        "## Active Folders",
    ]
    if folders:
        lines.append(f"1. **Project Folder:** `{folders[0]}`")
        for idx, fld in enumerate(folders[1:], start=2):
            lines.append(f"{idx}. **Folder:** `{fld}`")
    else:
        lines.append("1. *(No project folder set)*")
    lines.append("<!-- HUB:FOLDERS:END -->")
    return "\n".join(lines)


def _safe_cell(val: object) -> str:
    return str(val if val is not None else "").replace("|", "/").replace("\n", " ").strip()


def _render_targets_block(
    targets: list[dict] | None = None,
    store_usernames: bool = True,
    vault_path: Path | None = None,
    db_targets: list[dict] | None = None,
) -> str:
    """Render Active Targets + Canonical Project Targets table WITHOUT usernames, passwords, or API keys."""
    lines = [
        "<!-- HUB:TARGETS:START -->",
        "## Active Targets",
        "",
        "| Slot | Alias | OS | Protocol | Host | Port | Working Folder |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    clean_targets = sorted((targets or []), key=lambda t: int(t.get("slot", 0) or 0))
    if not clean_targets:
        lines.append("| - | *(none)* | - | - | - | - | - |")
    else:
        for t in clean_targets:
            slot = _safe_cell(t.get("slot", ""))
            alias = _safe_cell(t.get("alias", ""))
            os_name = _safe_cell(t.get("os", ""))
            proto = _safe_cell(t.get("protocol", ""))
            host = _safe_cell(t.get("host") or t.get("hostname") or "")
            port = _safe_cell(t.get("port", 0))
            rpwd = _safe_cell(t.get("remote_pwd", ""))
            user = str(t.get("user") or "").strip()
            if store_usernames and user and host:
                try:
                    vault.save_target_username(host, port, proto, user, vault_path=vault_path)
                except Exception:
                    pass
            lines.append(f"| {slot} | {alias} | {os_name} | {proto} | {host} | {port} | {rpwd} |")
    if db_targets:
        lines.extend([
            "",
            "### Attached Project Targets (Canonical Registry)",
            "",
            "| Type | Name | Host / IP | Port | Protocol | OS | URL / Folder Path | Role | Enabled |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: |",
        ])
        for dt in db_targets:
            lines.append(
                f"| {_safe_cell(dt.get('target_type', ''))} | {_safe_cell(dt.get('name', ''))} "
                f"| {_safe_cell(dt.get('host', ''))} | {_safe_cell(dt.get('port', ''))} "
                f"| {_safe_cell(dt.get('protocol', ''))} | {_safe_cell(dt.get('os_type', ''))} "
                f"| {_safe_cell(dt.get('uri_or_path', ''))} | {_safe_cell(dt.get('role', 'primary'))} "
                f"| {'Yes' if dt.get('enabled', 1) else 'No'} |"
            )
    lines.append("<!-- HUB:TARGETS:END -->")
    return "\n".join(lines)


def validate_project_folder(folder_path: str | Path) -> dict:
    """Validate whether a folder already contains valid Cline project files (Project.md, .clinerules, .clineignore)."""
    raw = str(folder_path or "").strip()
    if not raw:
        return {"valid": False, "exists": False, "missing": [PROJECT_MD_NAME, CLINERULES_NAME, CLINEIGNORE_NAME], "project_dir": "", "info": {}}
    root = Path(raw).resolve()
    if root.is_file():
        root = root.parent
    if not root.is_dir():
        return {"valid": False, "exists": False, "missing": [PROJECT_MD_NAME, CLINERULES_NAME, CLINEIGNORE_NAME], "project_dir": str(root), "info": {}}
    missing: list[str] = []
    for fname in (PROJECT_MD_NAME, CLINERULES_NAME, CLINEIGNORE_NAME):
        fp = root / fname
        try:
            if not fp.is_file() or not fp.read_text(encoding="utf-8", errors="ignore").strip():
                missing.append(fname)
        except OSError:
            missing.append(fname)
    info = load_project(str(root)) if (root / PROJECT_MD_NAME).is_file() else {}
    return {
        "valid": len(missing) == 0 and bool(info.get("exists")),
        "exists": root.is_dir(),
        "has_project_md": (root / PROJECT_MD_NAME).is_file(),
        "missing": missing,
        "project_dir": str(root),
        "info": info,
    }


def render_supplemented_rules_block(extra_platforms: list[str] | tuple[str, ...] | None) -> str:
    """Render fenced rules for additional Project Types added to a Project or Task."""
    extras: list[str] = []
    for p in (extra_platforms or ()):
        s = str(p or "").strip()
        if s and s not in extras and s in _TOPIC_RULES_BODY:
            extras.append(s)
    if not extras:
        return ""
    sections = [_TOPIC_RULES_BODY[p].strip() for p in extras]
    return (
        "<!-- HUB:SUPPLEMENTED_RULES:START -->\n"
        + "\n\n".join(sections)
        + "\n<!-- HUB:SUPPLEMENTED_RULES:END -->"
    )


def ensure_clinerules_cross_os_and_types(
    project_dir: str | Path,
    primary_platform: str,
    extra_platforms: list[str] | tuple[str, ...] | None = None,
) -> Path | None:
    """Non-destructively ensure .clinerules contains the default Cross-OS Ops rules and any supplemented Project Type rules."""
    root = Path(project_dir)
    if not root.is_dir():
        return None
    rules_path = root / CLINERULES_NAME
    if not rules_path.is_file():
        rules_path.write_text(
            render_default_clinerules(primary_platform, root.name or "Project", str(root), extra_platforms=extra_platforms),
            encoding="utf-8", newline="\n",
        )
        return rules_path
    existing = rules_path.read_text(encoding="utf-8", errors="ignore")
    updated = existing
    xosos_blk = render_cross_os_rules_block(primary_platform, extra_platforms=extra_platforms)
    if "<!-- HUB:CROSS_OS_OPS:START -->" in updated:
        updated = _replace_or_append_block(updated, "CROSS_OS_OPS", xosos_blk)
    elif "Default Cross-OS Target Administration Rules" not in updated:
        updated = updated.rstrip() + "\n\n" + xosos_blk + "\n"
    clean_extras = [str(p).strip() for p in (extra_platforms or ()) if str(p).strip() and str(p).strip() != primary_platform]
    if clean_extras:
        supp_blk = render_supplemented_rules_block(clean_extras)
        if supp_blk:
            updated = _replace_or_append_block(updated, "SUPPLEMENTED_RULES", supp_blk)
    if updated != existing:
        rules_path.write_text(updated, encoding="utf-8", newline="\n")
    return rules_path


def render_default_clinerules(
    platform: str,
    project_name: str,
    project_dir: str,
    web_server: str = "",
    database: str = "",
    extra_platforms: list[str] | tuple[str, ...] | None = None,
) -> str:
    body = _TOPIC_RULES_BODY.get(platform, _TOPIC_RULES_BODY["IT Services"]).strip()
    stack_line = ""
    if platform == "WordPress & Websites" and (web_server or database):
        stack_line = f"- **Selected Stack:** Web Server={web_server or 'unspecified'}, Database={database or 'unspecified'}\n"
    clean_extras = [str(p).strip() for p in (extra_platforms or ()) if str(p).strip() and str(p).strip() != platform]
    extra_line = f"- **Additional Project Types:** {', '.join(clean_extras)}\n" if clean_extras else ""
    supp_blk = render_supplemented_rules_block(clean_extras)
    supp_part = f"\n\n{supp_blk}" if supp_blk else ""
    xosos_blk = render_cross_os_rules_block(platform, extra_platforms=clean_extras)
    return (
        f"# Project Rules: {project_name} ({platform})\n\n"
        f"## Project Scope & Fast Context Startup\n"
        f"- **Project Folder:** `{project_dir}`\n"
        f"- **Platform:** {platform}\n"
        f"{extra_line}"
        f"{stack_line}"
        f"- **Fast Startup (Do NOT bulk-read docs):** Read `Project.md` (`## Quick State`) first; open `Specifications.md`, `Testing.md`, or `task_packs.json` **only** when modifying requirements, tests, or Task Packs.\n\n"
        f"{body}{supp_part}\n\n"
        f"{xosos_blk}\n\n"
        f"## Living Project Files (Mandatory)\n"
        f"- Keep **`Project.md`** (`## Quick State`, `## Context Restoration Prompt`, `## Specifications`), **`.clinerules`**, **`.clineignore`**, **`.gitignore`**, and **`.ignore`** up to date whenever requirements or ignored artifacts change.\n"
        f"- Store task plans/notes/logs under **`Tasks\\<YYYY-MM-DD - Task Name>\\`** (`task.md` + `task.json`; do not scan unrelated historical Tasks); edit source code in its normal project folders (`bin/`, `src/`, `tests/`, etc.).\n"
        f"- Preserve all Hub-managed `<!-- HUB:...:START -->` / `<!-- HUB:...:END -->` marker blocks inside `Project.md` and `.clinerules`.\n"
        f"- Never store passwords, API keys, tokens, or private keys in `Project.md`, `.clinerules`, ignore files, or Task files.\n"
    )


def render_default_clineignore(platform: str) -> str:
    pf_part = _TOPIC_IGNORES.get(platform, _TOPIC_IGNORES["IT Services"]).strip()
    return (
        f"# .clineignore ({platform})\n"
        f"{pf_part}\n\n"
        f"{_COMMON_ARTIFACT_IGNORES.strip()}\n\n"
        f"{_COMMON_SECRET_IGNORES.strip()}\n"
    )


def _merge_auto_ignore_block(text: str, extra_ignores: list[str]) -> str:
    clean = list(dict.fromkeys(str(x).strip().replace("\\", "/") for x in extra_ignores if str(x).strip()))
    if not clean:
        return text
    block = (
        "# HUB:AUTO_IGNORE:START\n"
        "# Detected pre-existing non-code / reference / build artifacts\n"
        + "\n".join(clean)
        + "\n# HUB:AUTO_IGNORE:END"
    )
    pat = re.compile(r"# HUB:AUTO_IGNORE:START.*?# HUB:AUTO_IGNORE:END", flags=re.S)
    if pat.search(text):
        return pat.sub(lambda _m: block, text, count=1)
    return text.rstrip() + "\n\n" + block + "\n"


def sync_project_ignore_files(
    project_dir: str | Path,
    platform: str,
    *,
    extra_ignores: list[str] | None = None,
    templates_root: Path | None = None,
    overwrite: bool = False,
) -> tuple[list[str], list[str]]:
    """Create or non-destructively update .clineignore, .gitignore, and .ignore in sync."""
    root = Path(project_dir)
    tpl_dir = get_platform_template_dir(platform, templates_root=templates_root)
    base_tpl = _render_template_file(tpl_dir / CLINEIGNORE_NAME, {"PLATFORM": platform}) or render_default_clineignore(platform)
    if "Cline_History*.txt" not in base_tpl:
        base_tpl = base_tpl.rstrip() + "\n\n" + _COMMON_ARTIFACT_IGNORES.strip() + "\n"
    extras = [str(x).strip() for x in (extra_ignores or []) if str(x).strip()]
    created, preserved = [], []
    for fname, hdr in (
        (CLINEIGNORE_NAME, None),
        (GITIGNORE_NAME, f"# .gitignore ({platform} — synced by AI Primer Agent)\n"),
        (RGIGNORE_NAME, f"# .ignore ({platform} — ripgrep/search_codebase ignore for non-git workspaces)\n"),
    ):
        fp = root / fname
        if fp.is_file() and not overwrite:
            preserved.append(fname)
            if extras:
                cur = fp.read_text(encoding="utf-8", errors="ignore")
                upd = _merge_auto_ignore_block(cur, extras)
                if upd != cur:
                    fp.write_text(upd, encoding="utf-8", newline="\n")
        else:
            body = base_tpl if hdr is None else (hdr + base_tpl)
            if extras:
                body = _merge_auto_ignore_block(body, extras)
            fp.write_text(body.rstrip() + "\n", encoding="utf-8", newline="\n")
            created.append(fname)
    return created, preserved


def render_project_md(
    project_name: str,
    platform: str,
    project_dir: str,
    extra_folders: list[str] | None = None,
    targets: list[dict] | None = None,
    web_server: str = "",
    database: str = "",
    context_prompt: str | None = None,
    specifications: str | None = None,
    vault_path: Path | None = None,
    description: str = "",
    llm_slots: list[dict] | None = None,
    db_targets: list[dict] | None = None,
    cline_session_id: str = "",
) -> str:
    ctx_body = (
        context_prompt if context_prompt is not None
        else _TOPIC_CONTEXT_PROMPTS.get(platform, _TOPIC_CONTEXT_PROMPTS["IT Services"])
    ).strip()
    if specifications is not None:
        spec_body = specifications.strip()
    else:
        spec_tpl = _TOPIC_SPEC_TEMPLATES.get(platform, _TOPIC_SPEC_TEMPLATES["IT Services"])
        spec_body = spec_tpl.format(web_server=web_server or "unspecified", database=database or "unspecified").strip()

    meta_blk = _render_meta_block(
        project_name, platform, project_dir, web_server=web_server, database=database,
        description=description, cline_session_id=cline_session_id,
    )
    llm_blk = _render_llm_block(llm_slots)
    fld_blk = _render_folders_block(project_dir, extra_folders)
    tgt_blk = _render_targets_block(targets, vault_path=vault_path, db_targets=db_targets)
    return (
        f"# Project: {project_name}\n\n"
        f"{meta_blk}\n\n"
        f"## Quick State\n"
        f"- **Project Root:** `{project_dir}` (keep code, tests, logs, and builds inside this folder)\n"
        f"- **Platform:** {platform}\n"
        f"- **Entry Points / Key Files:** *(fill in as modules are added)*\n"
        f"- **Verify / Test Command:** *(fill in primary syntax & test command)*\n"
        f"- **Build / Package Command:** *(optional — fill in if packaged)*\n\n"
        f"## Context Restoration Prompt\n\n"
        f"{ctx_body}\n\n"
        f"{llm_blk}\n\n"
        f"{fld_blk}\n\n"
        f"{tgt_blk}\n\n"
        f"## Specifications\n\n"
        f"{spec_body}\n"
    )


def _replace_or_append_block(text: str, marker: str, new_block: str, insert_after_heading: bool = False) -> str:
    pat = re.compile(rf"<!-- HUB:{re.escape(marker)}:START -->.*?<!-- HUB:{re.escape(marker)}:END -->", flags=re.S)
    if pat.search(text):
        return pat.sub(lambda _m: new_block, text, count=1)
    if insert_after_heading:
        m = re.match(r"^(# .+\n+)", text)
        if m:
            return text[:m.end()] + new_block + "\n\n" + text[m.end():]
        return new_block + "\n\n" + text
    return text.rstrip() + "\n\n" + new_block + "\n"


def sync_project_md(
    project_dir: str,
    platform: str,
    extra_folders: list[str] | None = None,
    targets: list[dict] | None = None,
    web_server: str = "",
    database: str = "",
    project_name: str = "",
    create_if_missing: bool = False,
    description: str | None = None,
    llm_slots: list[dict] | None = None,
    db_targets: list[dict] | None = None,
    cline_session_id: str | None = None,
) -> Path | None:
    """Update only Hub-managed fenced sections in Project.md while preserving user/AI prose."""
    root = Path(project_dir)
    md_path = root / PROJECT_MD_NAME
    if not md_path.is_file():
        if not create_if_missing:
            return None
        root.mkdir(parents=True, exist_ok=True)
        name = (project_name or "").strip() or root.name or "Project"
        content = render_project_md(
            name, platform, str(root),
            extra_folders=extra_folders, targets=targets,
            web_server=web_server, database=database,
            description=description or "", llm_slots=llm_slots,
            db_targets=db_targets, cline_session_id=cline_session_id or "",
        )
        md_path.write_text(content, encoding="utf-8", newline="\n")
        return md_path

    existing = md_path.read_text(encoding="utf-8", errors="ignore")
    parsed = parse_project_md(existing, str(root))
    name = (project_name or "").strip() or parsed.get("name") or root.name or "Project"
    existing_desc = str(parsed.get("description") or "").strip()
    incoming_desc = (description or "").strip() if description is not None else ""
    eff_desc = existing_desc if (existing_desc and (not incoming_desc or incoming_desc.startswith("Auto-discovered"))) else (incoming_desc or existing_desc)
    eff_sid = cline_session_id if cline_session_id is not None else str(parsed.get("cline_session_id") or "")
    meta_blk = _render_meta_block(
        name, platform, str(root), web_server=web_server, database=database,
        description=eff_desc, cline_session_id=eff_sid,
    )
    fld_blk = _render_folders_block(str(root), extra_folders)
    tgt_blk = _render_targets_block(targets, db_targets=db_targets)

    updated = _replace_or_append_block(existing, "META", meta_blk, insert_after_heading=True)
    if llm_slots is not None:
        updated = _replace_or_append_block(updated, "LLM", _render_llm_block(llm_slots))
    updated = _replace_or_append_block(updated, "FOLDERS", fld_blk)
    updated = _replace_or_append_block(updated, "TARGETS", tgt_blk)
    if updated != existing:
        md_path.write_text(updated, encoding="utf-8", newline="\n")
    return md_path


def create_project(
    project_dir: str,
    platform: str,
    extra_folders: list[str] | None = None,
    targets: list[dict] | None = None,
    web_server: str = "",
    database: str = "",
    project_name: str = "",
    overwrite: bool = False,
    vault_path: Path | None = None,
    templates_root: Path | None = None,
    description: str = "",
    llm_slots: list[dict] | None = None,
    db_targets: list[dict] | None = None,
    extra_platforms: list[str] | None = None,
    extra_ignores: list[str] | None = None,
    move_reference_docs: bool = False,
) -> dict:
    """Create or non-destructively initialize a Project folder seeded from Projects\\Templates\\<Platform>\\."""
    root = Path(project_dir)
    root.mkdir(parents=True, exist_ok=True)
    detected_spurious = scan_spurious_artifacts(root, platform)
    eff_ignores = list(extra_ignores) if extra_ignores is not None else [
        it["rel_path"] for it in detected_spurious if it.get("recommended_ignore")
    ]
    moved_refs: list[str] = []
    if move_reference_docs and eff_ignores:
        movable_set = {it["rel_path"] for it in detected_spurious if it.get("movable_ref")}
        to_move = [p for p in eff_ignores if p in movable_set]
        moved_refs = organize_reference_artifacts(root, to_move)
        if moved_refs:
            moved_low = {m.lower() for m in moved_refs}
            eff_ignores = [p for p in eff_ignores if p.lower() not in moved_low] + ["docs/reference/"]
    (root / TASKS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    (root / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    (root / HISTORY_DIR_NAME).mkdir(parents=True, exist_ok=True)
    name = (project_name or "").strip() or root.name or "Project"
    tpl_dir = get_platform_template_dir(platform, templates_root=templates_root)
    tpl_vars = {
        "PROJECT_NAME": name,
        "PLATFORM": platform,
        "TOPIC": platform,
        "PROJECT_DIR": str(root),
        "DATE": _dt.date.today().isoformat(),
        "WEB_SERVER": web_server or "unspecified",
        "DATABASE": database or "unspecified",
    }
    created: list[str] = []
    preserved: list[str] = []

    md_path = root / PROJECT_MD_NAME
    if md_path.is_file() and not overwrite:
        sync_project_md(
            str(root), platform, extra_folders=extra_folders, targets=targets,
            web_server=web_server, database=database, project_name=name,
            description=description or None, llm_slots=llm_slots, db_targets=db_targets,
        )
        preserved.append(PROJECT_MD_NAME)
    else:
        existing_specs = None
        legacy_spec = root / "Specifications.md"
        if legacy_spec.is_file():
            raw_spec = legacy_spec.read_text(encoding="utf-8", errors="ignore").strip()
            if raw_spec:
                existing_specs = (
                    "> Imported from existing `Specifications.md` (kept intact alongside `Project.md`).\n\n"
                    f"{raw_spec}"
                )
        seeded_md = None if existing_specs else _render_template_file(tpl_dir / PROJECT_MD_NAME, tpl_vars)
        if seeded_md:
            md_path.write_text(seeded_md, encoding="utf-8", newline="\n")
            sync_project_md(
                str(root), platform, extra_folders=extra_folders, targets=targets,
                web_server=web_server, database=database, project_name=name,
                description=description, llm_slots=llm_slots, db_targets=db_targets,
            )
        else:
            content = render_project_md(
                name, platform, str(root),
                extra_folders=extra_folders, targets=targets,
                web_server=web_server, database=database,
                specifications=existing_specs,
                vault_path=vault_path,
                description=description, llm_slots=llm_slots, db_targets=db_targets,
            )
            md_path.write_text(content, encoding="utf-8", newline="\n")
        created.append(PROJECT_MD_NAME)

    rules_path = root / CLINERULES_NAME
    if rules_path.is_file() and not overwrite:
        preserved.append(CLINERULES_NAME)
        ensure_clinerules_cross_os_and_types(root, platform, extra_platforms=extra_platforms)
    else:
        seeded_rules = _render_template_file(tpl_dir / CLINERULES_NAME, tpl_vars)
        rules_path.write_text(
            seeded_rules or render_default_clinerules(
                platform, name, str(root), web_server=web_server, database=database, extra_platforms=extra_platforms,
            ),
            encoding="utf-8", newline="\n",
        )
        if seeded_rules:
            ensure_clinerules_cross_os_and_types(root, platform, extra_platforms=extra_platforms)
        created.append(CLINERULES_NAME)

    ign_created, ign_preserved = sync_project_ignore_files(
        root, platform, extra_ignores=eff_ignores, templates_root=templates_root, overwrite=overwrite,
    )
    created.extend(ign_created)
    preserved.extend(ign_preserved)

    test_path = root / TESTING_MD_NAME
    if test_path.is_file() and not overwrite:
        preserved.append(TESTING_MD_NAME)
    else:
        seeded_test = (
            _render_template_file(tpl_dir / TESTING_MD_NAME, tpl_vars)
            or _render_template_file(get_common_template_dir(templates_root) / TESTING_MD_NAME, tpl_vars)
        )
        if not seeded_test:
            seeded_test = (
                f"# {name} — Testing Plan ({platform})\n\n"
                f"**Project:** [`Project.md`](Project.md) | **Platform:** {platform} | **Created:** {tpl_vars['DATE']}\n\n"
                f"## Verification Status\n- **Status:** Not Started\n"
            )
        test_path.write_text(seeded_test, encoding="utf-8", newline="\n")
        created.append(TESTING_MD_NAME)

    spec_path = root / SPECIFICATIONS_MD_NAME
    if spec_path.is_file() and not overwrite:
        preserved.append(SPECIFICATIONS_MD_NAME)
    else:
        seeded_spec = (
            _render_template_file(tpl_dir / SPECIFICATIONS_MD_NAME, tpl_vars)
            or _render_template_file(get_common_template_dir(templates_root) / SPECIFICATIONS_MD_NAME, tpl_vars)
        )
        if not seeded_spec:
            spec_tpl = _TOPIC_SPEC_TEMPLATES.get(platform, _TOPIC_SPEC_TEMPLATES["IT Services"])
            seeded_spec = (
                f"# {name} — Living Specifications ({platform})\n\n"
                f"**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Created:** {tpl_vars['DATE']}\n\n"
                f"## Functional & Technical Specifications (ISO/IEC/IEEE 29148 / 42010)\n\n"
                f"{spec_tpl.format(web_server=web_server or 'unspecified', database=database or 'unspecified')}\n"
            )
        spec_path.write_text(seeded_spec, encoding="utf-8", newline="\n")
        created.append(SPECIFICATIONS_MD_NAME)

    tp_path = root / TASK_PACKS_JSON_NAME
    if tp_path.is_file() and not overwrite:
        preserved.append(TASK_PACKS_JSON_NAME)
    else:
        merged_tp = build_merged_task_packs(platform, tpl_vars, templates_root=templates_root)
        if merged_tp.get("packs"):
            tp_path.write_text(json.dumps(merged_tp, indent=2) + "\n", encoding="utf-8", newline="\n")
            created.append(TASK_PACKS_JSON_NAME)

    info = load_project(str(root))
    info["created_files"] = created
    info["preserved_files"] = preserved
    info["template_dir"] = str(tpl_dir) if tpl_dir.is_dir() else ""
    info["detected_spurious"] = detected_spurious
    info["auto_ignored"] = eff_ignores
    info["moved_reference_docs"] = moved_refs
    return info


def parse_project_md(text: str, project_dir: str) -> dict:
    """Parse Project.md into structured project metadata, folders, targets, and prose sections."""
    root = Path(project_dir)
    name = root.name or "Project"
    m_title = re.search(r"^#\s+Project:\s*(.+)$", text, flags=re.M)
    if m_title:
        name = m_title.group(1).strip()

    platform = ""
    web_server = ""
    database = ""
    description = ""
    cline_session_id = ""
    m_meta = re.search(r"<!-- HUB:META:START -->(.*?)<!-- HUB:META:END -->", text, flags=re.S)
    meta_src = m_meta.group(1) if m_meta else text
    for pat, key in [
        (r"\*\*Project Name:\*\*\s*(.+)", "name"),
        (r"\*\*(?:Project Type|Platform|Topic):\*\*\s*(.+)", "platform"),
        (r"\*\*Description:\*\*\s*(.+)", "description"),
        (r"\*\*Web Server:\*\*\s*(.+)", "web_server"),
        (r"\*\*Database:\*\*\s*(.+)", "database"),
        (r"\*\*Cline Session ID:\*\*\s*`?([^`\s]+)`?", "cline_session_id"),
    ]:
        mm = re.search(pat, meta_src)
        if mm:
            val = mm.group(1).strip()
            if key == "name" and val:
                name = val
            elif key == "platform":
                platform = val
            elif key == "description":
                description = val
            elif key == "web_server":
                web_server = val
            elif key == "database":
                database = val
            elif key == "cline_session_id":
                cline_session_id = val

    raw_folders: list[str] = []
    m_fld = re.search(r"<!-- HUB:FOLDERS:START -->(.*?)<!-- HUB:FOLDERS:END -->", text, flags=re.S)
    if m_fld:
        for ln in m_fld.group(1).splitlines():
            bm = re.search(r"`([^`]+)`", ln)
            if bm:
                raw_folders.append(bm.group(1).strip())
    extra = [
        f for f in raw_folders
        if str(Path(f)).lower().rstrip("\\/") != str(root).lower().rstrip("\\/")
    ]
    folders = normalize_folders(str(root), extra)

    targets: list[dict] = []
    m_tgt = re.search(r"<!-- HUB:TARGETS:START -->(.*?)<!-- HUB:TARGETS:END -->", text, flags=re.S)
    if m_tgt:
        tgt_lines = m_tgt.group(1).splitlines()
        has_legacy_user = any("| User |" in ln for ln in tgt_lines)
        for ln in tgt_lines:
            s = ln.strip()
            if not s.startswith("|") or s.startswith("| ---") or s.startswith("| :---") or "| Slot |" in s:
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 6 or not cells[0].isdigit():
                continue
            proto = cells[3]
            host = cells[4]
            port_val = int(cells[5]) if cells[5].isdigit() else 0
            if has_legacy_user and len(cells) >= 8:
                user_val = cells[6]
                rpwd_val = cells[7]
            else:
                user_val = vault.get_target_username(host, port_val, proto)
                rpwd_val = cells[6] if len(cells) > 6 else ""
            targets.append({
                "slot": int(cells[0]),
                "alias": cells[1],
                "os": cells[2],
                "protocol": proto,
                "host": host,
                "hostname": host,
                "port": port_val,
                "user": user_val,
                "remote_pwd": rpwd_val,
            })

    llm_slots: list[dict] = []
    m_llm = re.search(r"<!-- HUB:LLM:START -->(.*?)<!-- HUB:LLM:END -->", text, flags=re.S)
    if m_llm:
        for ln in m_llm.group(1).splitlines():
            s = ln.strip()
            if not s.startswith("|") or s.startswith("| ---") or s.startswith("| :---") or "| Slot |" in s:
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) >= 7 and cells[0].isdigit():
                llm_slots.append({
                    "slot": int(cells[0]),
                    "name": cells[1],
                    "tier": cells[2],
                    "provider": cells[3].lower() or "openai",
                    "model": cells[4],
                    "base_url": cells[5],
                    "enabled": cells[6].lower() in ("yes", "true", "1", "enabled"),
                })

    def _extract_section(heading: str) -> str:
        pat = re.compile(rf"^##\s+{re.escape(heading)}\s*\n(.*?)(?=^##\s+|^<!-- HUB:|\Z)", flags=re.M | re.S)
        m = pat.search(text)
        return m.group(1).strip() if m else ""

    return {
        "exists": True,
        "project_dir": str(root),
        "project_md": str(root / PROJECT_MD_NAME),
        "name": name,
        "platform": platform,
        "description": description,
        "cline_session_id": cline_session_id,
        "web_server": web_server,
        "database": database,
        "folders": folders,
        "extra_folders": folders[1:],
        "targets": targets,
        "llm_slots": llm_slots,
        "context_prompt": _extract_section("Context Restoration Prompt"),
        "specifications": _extract_section("Specifications"),
    }


def load_project(project_dir: str) -> dict:
    """Load Project.md from project_dir if present; otherwise return exists=False descriptor."""
    root = Path(project_dir)
    md_path = root / PROJECT_MD_NAME
    if not md_path.is_file():
        return {
            "exists": False,
            "project_dir": str(root),
            "project_md": str(md_path),
            "name": root.name or "Project",
            "platform": "",
            "description": "",
            "cline_session_id": "",
            "web_server": "",
            "database": "",
            "folders": normalize_folders(str(root), []),
            "extra_folders": [],
            "targets": [],
            "llm_slots": [],
            "context_prompt": "",
            "specifications": "",
        }
    text = md_path.read_text(encoding="utf-8", errors="ignore")
    return parse_project_md(text, str(root))


def sanitize_task_name(name: str) -> str:
    """Turn a user-provided Task name into a safe Windows/POSIX folder component."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:80] or "Untitled Task"


def _render_task_md(
    task_name: str,
    platform: str,
    updated_at: str,
    turns: list[tuple[str, str]],
    agent: str = "",
    llm_provider: str = "",
    llm_model: str = "",
    draft_prompt: str = "",
) -> str:
    lines = [
        f"# Task: {task_name}",
        "",
        f"- **Platform:** {platform or 'unspecified'}",
        f"- **Updated:** {updated_at}",
    ]
    if agent:
        lines.append(f"- **Agent:** {agent}")
    if llm_provider or llm_model:
        lines.append(f"- **LLM:** {llm_provider or 'unknown'} / {llm_model or 'unknown'}")
    lines.extend(["", "## Task Transcript", ""])
    if not turns:
        lines.append("*(No entries yet.)*")
    else:
        for role, body in turns:
            who = "User" if role == "user" else "Agent"
            lines.append(f"### {who}")
            lines.append("")
            lines.append(body.strip())
            lines.append("")
    if draft_prompt.strip():
        lines.extend(["", "## Saved Draft Input", "", draft_prompt.strip(), ""])
    return "\n".join(lines).rstrip() + "\n"


def create_task(
    project_dir: str,
    task_name: str,
    platform: str = "",
    agent: str = "",
    llm_provider: str = "",
    llm_model: str = "",
    llm_base_url: str = "",
) -> dict:
    """Create a new Task subfolder under <project_dir>\\Tasks\\YYYY-MM-DD - <Name>\\."""
    root = Path(project_dir)
    tasks_root = root / TASKS_DIR_NAME
    tasks_root.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_task_name(task_name)
    today = _dt.date.today().isoformat()
    base = f"{today} - {safe_name}"
    tdir = tasks_root / base
    idx = 2
    while tdir.exists():
        tdir = tasks_root / f"{base} ({idx})"
        idx += 1
    tdir.mkdir(parents=True, exist_ok=True)
    (root / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    (tdir / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    return save_task(
        str(root), safe_name, [], session_id=None, platform=platform, task_dir=str(tdir),
        agent=agent, llm_provider=llm_provider, llm_model=llm_model, llm_base_url=llm_base_url,
    )


def save_task(
    project_dir: str,
    task_name: str,
    turns: list[tuple[str, str]],
    session_id: str | None = None,
    platform: str = "",
    task_dir: str | None = None,
    agent: str = "",
    llm_provider: str = "",
    llm_model: str = "",
    llm_base_url: str = "",
    draft_prompt: str = "",
) -> dict:
    """Save Task state cleanly to task.md (human/AI) and task.json (exact session, draft, Agent & LLM)."""
    root = Path(project_dir)
    tasks_root = root / TASKS_DIR_NAME
    tasks_root.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_task_name(task_name)
    if task_dir:
        tdir = Path(task_dir)
        tdir.mkdir(parents=True, exist_ok=True)
    else:
        today = _dt.date.today().isoformat()
        tdir = tasks_root / f"{today} - {safe_name}"
        tdir.mkdir(parents=True, exist_ok=True)
    (root / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    (tdir / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)

    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    norm_turns = [
        (str(r), vault.redact_secrets(str(t)))
        for r, t in (turns or []) if str(t).strip()
    ]
    clean_draft = vault.redact_secrets(draft_prompt or "").strip()
    meta = {
        "name": safe_name,
        "platform": platform,
        "session_id": session_id or "",
        "agent": agent or "",
        "llm_provider": llm_provider or "",
        "llm_model": llm_model or "",
        "llm_base_url": llm_base_url or "",
        "draft_prompt": clean_draft,
        "updated_at": now_iso,
        "turns": [{"role": r, "text": t} for r, t in norm_turns],
    }
    (tdir / TASK_JSON_NAME).write_text(json.dumps(meta, indent=2), encoding="utf-8", newline="\n")
    (tdir / TASK_MD_NAME).write_text(
        _render_task_md(
            safe_name, platform, now_iso, norm_turns,
            agent=agent, llm_provider=llm_provider, llm_model=llm_model, draft_prompt=clean_draft,
        ),
        encoding="utf-8", newline="\n",
    )
    return {
        "name": safe_name,
        "folder_name": tdir.name,
        "task_dir": str(tdir),
        "task_md": str(tdir / TASK_MD_NAME),
        "task_json": str(tdir / TASK_JSON_NAME),
        "platform": platform,
        "session_id": session_id or "",
        "agent": agent or "",
        "llm_provider": llm_provider or "",
        "llm_model": llm_model or "",
        "llm_base_url": llm_base_url or "",
        "draft_prompt": clean_draft,
        "updated_at": now_iso,
        "turns": norm_turns,
    }


def list_tasks(project_dir: str) -> list[dict]:
    """List saved Tasks under <project_dir>\\Tasks\\ sorted newest-first."""
    tasks_root = Path(project_dir) / TASKS_DIR_NAME
    if not tasks_root.is_dir():
        return []
    out: list[dict] = []
    for child in tasks_root.iterdir():
        if not child.is_dir():
            continue
        has_std = (child / TASK_JSON_NAME).is_file() or (child / TASK_MD_NAME).is_file()
        has_legacy = any(child.glob("*.md"))
        if not (has_std or has_legacy):
            continue
        rec = load_task(str(child))
        if rec:
            out.append(rec)
    out.sort(key=lambda x: (x.get("updated_at") or "", x.get("folder_name") or ""), reverse=True)
    return out


def load_task(task_dir: str) -> dict | None:
    """Load a Task from task.json (or fall back to task.md / legacy *.md)."""
    tdir = Path(task_dir)
    if not tdir.is_dir():
        return None
    jpath = tdir / TASK_JSON_NAME
    mpath = tdir / TASK_MD_NAME
    if jpath.is_file():
        try:
            doc = json.loads(jpath.read_text(encoding="utf-8", errors="ignore"))
            turns = [
                (str(t.get("role", "user")), str(t.get("text", "")))
                for t in (doc.get("turns") or [])
                if isinstance(t, dict) and str(t.get("text", "")).strip()
            ]
            return {
                "name": str(doc.get("name") or tdir.name),
                "folder_name": tdir.name,
                "task_dir": str(tdir),
                "task_md": str(mpath),
                "task_json": str(jpath),
                "platform": str(doc.get("platform") or doc.get("topic") or ""),
                "session_id": str(doc.get("session_id") or ""),
                "agent": str(doc.get("agent") or ""),
                "llm_provider": str(doc.get("llm_provider") or ""),
                "llm_model": str(doc.get("llm_model") or ""),
                "llm_base_url": str(doc.get("llm_base_url") or ""),
                "draft_prompt": str(doc.get("draft_prompt") or ""),
                "updated_at": str(doc.get("updated_at") or ""),
                "turns": turns,
            }
        except Exception:
            pass
    md_cand = mpath if mpath.is_file() else next(iter(sorted(tdir.glob("*.md"))), None)
    if md_cand and md_cand.is_file():
        raw = md_cand.read_text(encoding="utf-8", errors="ignore")
        m_title = re.search(r"^#\s+(?:Task:\s*)?(.+)$", raw, flags=re.M)
        name = m_title.group(1).strip() if m_title else tdir.name
        turns: list[tuple[str, str]] = []
        for m in re.finditer(r"^###\s+(User|Agent)\s*\n(.*?)(?=^###\s+|\Z)", raw, flags=re.M | re.S):
            role = "user" if m.group(1) == "User" else "assistant"
            body = m.group(2).strip()
            if body:
                turns.append((role, body))
        if not turns and raw.strip():
            turns.append(("assistant", raw.strip()))
        return {
            "name": name,
            "folder_name": tdir.name,
            "task_dir": str(tdir),
            "task_md": str(mpath),
            "task_json": str(jpath),
            "platform": "",
            "session_id": "",
            "agent": "",
            "llm_provider": "",
            "llm_model": "",
            "llm_base_url": "",
            "draft_prompt": "",
            "updated_at": _dt.datetime.fromtimestamp(md_cand.stat().st_mtime).isoformat(timespec="seconds"),
            "turns": turns,
        }
    return None


def load_reusable_task_packs(
    platform: str = "",
    project_dir: str = "",
    templates_root: Path | None = None,
) -> list[dict]:
    """Load reusable Task Packs from <project_dir>\\task_packs.json or merged _Common + <Platform> templates."""
    if project_dir:
        pfile = Path(project_dir) / TASK_PACKS_JSON_NAME
        if pfile.is_file():
            try:
                doc = json.loads(pfile.read_text(encoding="utf-8", errors="ignore"))
                packs = doc.get("packs")
                if isinstance(packs, list) and packs:
                    return packs
            except Exception:
                pass
    eff_platform = platform
    proj_name = Path(project_dir).name if project_dir else "Project"
    if project_dir and not eff_platform:
        info = load_project(project_dir)
        eff_platform = info.get("platform") or "Python"
        proj_name = info.get("name") or proj_name
    tpl_vars = {
        "PROJECT_NAME": proj_name,
        "PLATFORM": eff_platform or "Python",
        "PROJECT_DIR": project_dir or "",
        "DATE": _dt.date.today().isoformat(),
        "WEB_SERVER": "unspecified",
        "DATABASE": "unspecified",
    }
    return list(build_merged_task_packs(eff_platform or "Python", tpl_vars, templates_root=templates_root).get("packs") or [])


def create_task_from_pack(
    project_dir: str,
    pack_id: str,
    platform: str = "",
    db_path: Path | None = None,
    templates_root: Path | None = None,
) -> dict:
    """Instantiate a reusable Task Pack into <project_dir>\\Tasks\\ + SQLite tasks & planned task_actions."""
    import storage as hdb

    info = load_project(project_dir)
    eff_platform = platform or info.get("platform") or "Python"
    proj_name = info.get("name") or Path(project_dir).name or "Project"
    packs = load_reusable_task_packs(eff_platform, project_dir=project_dir, templates_root=templates_root)
    pack = next((p for p in packs if str(p.get("pack_id") or "").lower() == str(pack_id).strip().lower()), None)
    if pack is None:
        raise ValueError(f"Unknown reusable Task Pack ID: {pack_id!r}")

    title = str(pack.get("title") or pack_id).strip()
    steps = list(pack.get("steps") or [])
    steps_md = "\n".join(
        f"{s.get('seq_no', i + 1)}. **{s.get('title', 'Step')}** (`{s.get('action_type', 'command')}`): "
        f"{s.get('command_hint', '')} — *Expected:* {s.get('expected', '')}"
        for i, s in enumerate(steps)
    ) or "*(No steps defined)*"

    task_rec = create_task(project_dir, f"{pack['pack_id']} {title}", platform=eff_platform)
    tdir = Path(task_rec["task_dir"])
    tpl_vars = {
        "TASK_NAME": task_rec["name"],
        "DATE": _dt.date.today().isoformat(),
        "PROJECT_NAME": proj_name,
        "PROJECT_DIR": str(Path(project_dir)),
        "PLATFORM": eff_platform,
        "PACK_ID": str(pack["pack_id"]),
        "SAFETY_MODE": str(pack.get("safety_mode") or "readonly"),
        "LINKED_REQ": str(pack.get("linked_req") or "REQ-001"),
        "LINKED_SPEC": str(pack.get("linked_spec") or "SPEC-01"),
        "DESCRIPTION": str(pack.get("description") or title),
        "STEPS_MD": steps_md,
    }
    tpl_md = _render_template_file(get_common_template_dir(templates_root) / "task_template.md", tpl_vars)
    if tpl_md:
        (tdir / TASK_MD_NAME).write_text(tpl_md, encoding="utf-8", newline="\n")
    jpath = tdir / TASK_JSON_NAME
    if jpath.is_file():
        try:
            jdoc = json.loads(jpath.read_text(encoding="utf-8", errors="ignore"))
            jdoc["pack_id"] = pack["pack_id"]
            jdoc["linked_req"] = pack.get("linked_req", "")
            jdoc["linked_spec"] = pack.get("linked_spec", "")
            jdoc["safety_mode"] = pack.get("safety_mode", "readonly")
            jdoc["steps"] = steps
            jpath.write_text(json.dumps(jdoc, indent=2) + "\n", encoding="utf-8", newline="\n")
        except Exception:
            pass

    db_task = hdb.upsert_task(
        project_dir, str(tdir), task_rec["name"], platform=eff_platform,
        description=str(pack.get("description") or title),
        status="Scheduled", db_path=db_path,
    )
    task_rec["db_task"] = db_task
    task_rec["pack"] = pack
    task_rec["actions"] = list(steps or [])
    return task_rec


# ===========================================================================
# Onboarding Profile & Child App Builder (absorbed from hub_child_builder.py)
# ===========================================================================

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import storage as _hp
import cline as hsk

APP_PROFILE_FILENAME = "app_profile.json"

CORE_CHILD_SKILLS: tuple[str, ...] = (
    "app-owner-onboarding", "github-repo-ops", "debugging-wizard",
    "verification-before-completion", "python-pro",
)
REMOTE_ACCESS_SKILLS: tuple[str, ...] = (
    "cross-os-target-admin", "sysadmin-it-discovery", "sysadmin-incident-diagnosis",
)

_STACK_DETECTORS: tuple[tuple[str, tuple[str, ...], tuple[str, ...], tuple[str, ...], str], ...] = (
    ("Docker / Compose", ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", "Dockerfile"),
     ("devops-engineer", "monitoring-expert", "bash-scripting"), ("Docker",), "IT Services"),
    ("Proxmox VE", ("proxmox.yml", "proxmox.yaml", "pve.conf", "*.tf"),
     ("bash-scripting", "devops-engineer", "monitoring-expert", "sysadmin-it-discovery"), ("OpenSSH", "Proxmox CLI"), "IT Services"),
    ("WordPress", ("wp-config.php", "wp-config-sample.php", "wp-content"),
     ("wp-project-triage", "wp-plugin-development", "wp-wpcli-and-ops", "php-pro"), ("XAMPP", "WP-CLI", "Novamira"), "WordPress & Websites"),
    ("Python", ("pyproject.toml", "requirements.txt", "setup.py", "*.py"), ("python-pro",), ("Python", "Thonny"), "Python"),
    ("PowerShell", ("*.ps1", "*.psm1", "*.psd1"), ("powershell-scripting",), ("PowerShell",), "PowerShell"),
    ("Bash / Linux", ("*.sh",), ("bash-scripting",), ("OpenSSH",), ""),
    ("PHP", ("composer.json", "*.php"), ("php-pro", "sql-pro"), ("XAMPP",), "PHP"),
    (".NET / C#", ("*.csproj", "*.sln", "*.vbproj"), ("csharp-expert", "msbuild"), (".NET SDK",), "C# / VB.NET"),
    ("C / C++", ("CMakeLists.txt", "*.cpp", "*.hpp"), ("cpp-pro",), ("CMake",), "C / C++"),
    ("Excel VBA", ("*.xlsm", "*.xlsb", "*.xlam", "vba-config.toml"), ("excel-vba-ops", "xlsx"), ("ExcelCLI",), "Excel VBA"),
    ("Open Interpreter", ("open_interpreter.md", "deploy_open_interpreter.ps1", "oi_core.py"), ("open-interpreter-ops",), ("Open Interpreter",), ""),
)


def safe_project_slug(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', "_", (name or "").strip()).strip(" .")[:64] or "New_Project"


def analyze_project_onboarding_needs(
    source_dir: str | Path, project_type: str = "IT Services", *,
    subcategories: list[str] | tuple[str, ...] | None = None,
    scope_description: str = "",
    extra_project_types: list[str] | tuple[str, ...] | None = None,
    include_remote_access: bool = True, include_open_interpreter: bool = False,
    remote_os_families: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Scan an opened user folder + high-level Type/Sub-Categories/Scope to identify baseline Skills, Tools & MCPs."""

    root = Path(source_dir) if source_dir else Path()
    hi_type, norm_subs = normalize_project_type_and_subcategories(project_type, subcategories)
    detected_stacks: list[str] = []
    rec_skills: list[str] = list(CORE_CHILD_SKILLS)
    rec_tools: list[str] = ["Python", "NodeJS", "Cline", "Git", "GitHubCLI"]
    rec_mcps: list[str] = ["docs-hub", "web-search", "mcp-debugger"]
    suggested_types: list[str] = []

    def _add(lst: list[str], items: Any) -> None:
        for it in (items or ()):
            s = str(it or "").strip()
            if s and s not in lst:
                lst.append(s)

    # 1) Sub-category taxonomy baseline (e.g., Proxmox VE, Docker, Windows AD/Entra, Python, WordPress/Novamira)
    bundle = resolve_subcategory_bundle(hi_type, norm_subs)
    _add(rec_skills, bundle.get("skills"))
    _add(rec_tools, bundle.get("tools"))
    _add(rec_mcps, bundle.get("mcps"))

    all_types = [hi_type, project_type] + [str(t) for t in (extra_project_types or ()) if str(t) not in (hi_type, project_type)]
    for pt in all_types:
        _add(rec_skills, hsk.PLATFORM_SKILLS.get(pt, ()))
        _add(rec_mcps, hsk.PLATFORM_MCPS.get(pt, ()))

    # 2) Scope / description keyword signals (matches SERVICE_SKILL_RULES including Proxmox, AD/Entra, Novamira, Infosec)
    scope_low = (scope_description or "").strip().lower()
    if scope_low:
        for kws, sks, _lbl in hsk.SERVICE_SKILL_RULES:
            if any(kw in scope_low for kw in kws):
                _add(rec_skills, sks)

    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", ".build_venv", "Software", "LocalLLM", "Data"}
    names_seen: list[str] = []
    if root.is_dir():
        try:
            for ent in root.iterdir():
                names_seen.append(ent.name)
                if ent.is_dir() and ent.name not in skip_dirs and not ent.name.startswith("."):
                    try:
                        names_seen.extend(sub.name for sub in list(ent.iterdir())[:40])
                    except OSError:
                        pass
        except OSError:
            pass

    for label, patterns, sks, tls, extra_pt in _STACK_DETECTORS:
        matched = any(
            (any(n.lower().endswith(pat[1:].lower()) for n in names_seen) if pat.startswith("*.") else any(n.lower() == pat.lower() for n in names_seen))
            for pat in patterns
        )
        if matched:
            detected_stacks.append(label)
            _add(rec_skills, sks)
            _add(rec_tools, tls)
            if extra_pt and extra_pt not in all_types and extra_pt not in suggested_types:
                suggested_types.append(extra_pt)

    if include_remote_access:
        _add(rec_skills, REMOTE_ACCESS_SKILLS)
        _add(rec_mcps, ("remote-ops",))
        _add(rec_tools, ("OpenSSH",))
        os_fams = [str(o).lower() for o in (remote_os_families or ("windows", "linux"))]
        if any("win" in o for o in os_fams):
            _add(rec_skills, ("powershell-scripting",))
        if any(any(k in o for k in ("linux", "mac", "unix", "network")) for o in os_fams):
            _add(rec_skills, ("bash-scripting",))

    if include_open_interpreter:
        _add(rec_skills, ("open-interpreter-ops",))
        _add(rec_mcps, ("open-interpreter",))
        _add(rec_tools, ("Open Interpreter",))

    catalog = hsk.list_installed_skills()
    return {
        "source_dir": str(root), "detected_stacks": detected_stacks,
        "recommended_skills": [s for s in rec_skills if not catalog or s in catalog],
        "missing_skills": [s for s in rec_skills if catalog and s not in catalog],
        "recommended_tools": rec_tools, "recommended_mcps": rec_mcps,
        "suggested_extra_types": suggested_types,
    }



def build_app_profile(
    project_name: str, project_type: str, source_dir: str | Path, *,
    subcategories: list[str] | tuple[str, ...] | None = None,
    scope_description: str = "",
    is_standalone_app: bool = False,
    preferred_ide: str = "",
    managed_project_dir: str | Path = "", extra_project_types: list[str] | tuple[str, ...] | None = None,
    include_remote_access: bool = True, remote_transports: list[str] | tuple[str, ...] | None = None,
    include_local_llm: bool = False, include_open_interpreter: bool = False,
    onboarding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a declarative app_profile.json scoping a managed Project or Standalone Child Application."""

    clean_name = (project_name or Path(source_dir).name or "Child Project").strip()
    hi_type, norm_subs = normalize_project_type_and_subcategories(project_type, subcategories)
    ob = onboarding or analyze_project_onboarding_needs(
        source_dir, hi_type, subcategories=norm_subs, scope_description=scope_description,
        extra_project_types=extra_project_types,
        include_remote_access=include_remote_access, include_open_interpreter=include_open_interpreter,
    )
    ptypes = [hi_type] + [str(t) for t in (extra_project_types or ()) if t and str(t) != hi_type]
    if "Python" not in ptypes:
        ptypes.append("Python")
    return {
        "schema_version": 2, "app_name": clean_name, "exe_name": safe_project_slug(clean_name),
        "project_name": clean_name, "project_type": hi_type, "subcategories": norm_subs,
        "scope_description": (scope_description or "").strip(),
        "is_standalone_app": bool(is_standalone_app),
        "preferred_ide": (preferred_ide or "").strip(),
        "project_types": ptypes,
        "source_dir": str(source_dir), "managed_project_dir": str(managed_project_dir or ""),
        "include_python_core": True, "include_remote_access": bool(include_remote_access),
        "remote_transports": list(remote_transports or (["ssh", "rdp", "powershell"] if include_remote_access else [])),
        "include_local_llm": bool(include_local_llm), "include_open_interpreter": bool(include_open_interpreter),
        "detected_stacks": list(ob.get("detected_stacks") or []), "skills": list(ob.get("recommended_skills") or []),
        "missing_skills": list(ob.get("missing_skills") or []), "tools": list(ob.get("recommended_tools") or []),
        "mcps": list(ob.get("recommended_mcps") or []),
        "ai_dynamic_provisioning": True,
    }


def build_ai_provisioning_brief(profile: dict[str, Any]) -> str:
    """Build a focused AI lifecycle provisioning prompt for Cline + Web Search + MCPs to fill project skill/tool/template gaps."""
    pname = str(profile.get("project_name") or "Project")
    ptype = str(profile.get("project_type") or "IT Services")
    subs = ", ".join(profile.get("subcategories") or []) or "(none selected)"
    scope = str(profile.get("scope_description") or "").strip() or "(infer from project folder & living docs)"
    ide = str(profile.get("preferred_ide") or "").strip()
    standalone = "Yes (Core AI Primer Agent Standalone App)" if profile.get("is_standalone_app") else "No (Managed Project)"
    skills = ", ".join(profile.get("skills") or []) or "(core baseline)"
    tools = ", ".join(profile.get("tools") or []) or "(core baseline)"
    mcps = ", ".join(profile.get("mcps") or []) or "(core baseline)"
    lines = [
        f"Run Scope-Driven Dynamic Provisioning (app-owner-onboarding Workflow C) for Project '{pname}'.",
        f"- High-Level Project Type: {ptype}",
        f"- Sub-Categories: {subs}",
        f"- Standalone Application: {standalone}",
    ]
    if ide:
        lines.append(f"- Preferred IDE: {ide}")
    lines.extend([
        f"- Project Scope / Description: {scope}",
        f"- Current Baseline Skills: {skills}",
        f"- Current Baseline Tools: {tools}",
        f"- Current Baseline MCPs: {mcps}",
        "- Action: Use Web Search, docs-hub MCP, and folder inspection to identify any additional domain-specific Skills (.cline/skills/), Tools/CLIs/MCPs, IDE integrations, or User-Input Templates (Templates/) required for this scope, present a concise plan, and deploy them non-destructively.",
    ])
    return "\n".join(lines)


def save_app_profile(target_dir: str | Path, profile: dict[str, Any]) -> Path:
    dst = Path(target_dir)
    dst.mkdir(parents=True, exist_ok=True)
    p = dst / APP_PROFILE_FILENAME
    p.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def load_app_profile(search_dir: str | Path) -> dict[str, Any] | None:
    p = Path(search_dir) / APP_PROFILE_FILENAME
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
        return doc if isinstance(doc, dict) else None
    except Exception:
        return None


def get_active_app_profile() -> dict[str, Any] | None:
    """Return active Child .exe profile only when a bundled/root app_profile.json marks is_standalone_app=True."""
    for base in (_hp.get_app_root(), _hp.get_bundle_root()):
        prof = load_app_profile(base)
        if prof and prof.get("project_type") and bool(prof.get("is_standalone_app", False)):
            return prof
    return None



def provision_managed_project_workspace(
    project_name: str,
    project_type: str,
    source_dir: str | Path,
    *,
    projects_root: Path | None = None,
    extra_project_types: list[str] | tuple[str, ...] | None = None,
    include_remote_access: bool = True,
    include_local_llm: bool = False,
    include_open_interpreter: bool = False,
    description: str = "",
) -> dict[str, Any]:
    """Create <APP_ROOT>\\Projects\\<Project Name>\\, run onboarding analysis, sync skills, and write app_profile.json."""

    proot = Path(projects_root) if projects_root is not None else (_hp.get_app_root() / "Projects")
    proot.mkdir(parents=True, exist_ok=True)
    src = Path(source_dir).resolve()
    slug = safe_project_slug(project_name or src.name)
    managed_dir = proot / slug
    if is_reparse_or_symlink(managed_dir):
        managed_dir = proot / f"{slug}_Workspace"
    managed_dir.mkdir(parents=True, exist_ok=True)
    (managed_dir / "Tasks").mkdir(exist_ok=True)

    ob = analyze_project_onboarding_needs(
        src, project_type, extra_project_types=extra_project_types,
        include_remote_access=include_remote_access, include_open_interpreter=include_open_interpreter,
    )
    profile = build_app_profile(
        project_name or src.name, project_type, src,
        managed_project_dir=managed_dir, extra_project_types=extra_project_types,
        include_remote_access=include_remote_access, include_local_llm=include_local_llm,
        include_open_interpreter=include_open_interpreter, onboarding=ob,
    )
    prof_path = save_app_profile(managed_dir, profile)

    create_project(
        str(managed_dir), project_type, project_name=project_name or src.name,
        extra_folders=[str(src)] if src != managed_dir.resolve() else [],
        description=description or f"Managed workspace for '{project_name or src.name}' (source: {src}).",
    )
    sk_names = list(profile.get("skills") or [])
    if sk_names:
        hsk.sync_workspace_skills(managed_dir, sk_names)
        if src.is_dir() and src != managed_dir.resolve():
            hsk.sync_workspace_skills(src, sk_names)

    return {
        "ok": True, "managed_dir": str(managed_dir), "source_dir": str(src),
        "profile_path": str(prof_path), "profile": profile, "onboarding": ob,
    }


def _parse_git_origin_url(folder: Path) -> str:
    """Safely extract origin remote URL from .git/config (stripping any embedded user:pass credentials)."""
    cfg = folder / ".git" / "config"
    if not cfg.is_file():
        return ""
    try:
        txt = cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    in_origin = False
    for raw in txt.splitlines():
        s = raw.strip()
        if s.startswith("["):
            in_origin = (s.lower() == '[remote "origin"]')
            continue
        if in_origin and s.lower().startswith("url"):
            parts = s.split("=", 1)
            if len(parts) == 2:
                return re.sub(r"^(https?://)[^/@]+@", r"\1", parts[1].strip())
    return ""


def inspect_folder_for_project_details(
    folder_path: str | Path,
    project_type: str = "",
    *,
    summary: str = "",
    is_standalone_app: bool = False,
) -> dict[str, Any]:
    """Read-only fast pre-scan of a target folder to pre-fill Project Details and detect existing content."""

    p = Path(folder_path) if str(folder_path or "").strip() else Path()
    exists = bool(str(folder_path or "").strip()) and p.is_dir()
    skip = {".git", "node_modules", "__pycache__", ".venv", "venv", ".build_venv", "Software", "LocalLLM", "Data"}
    sample_entries: list[str] = []
    file_count = 0
    if exists:
        try:
            for ent in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                if ent.name in skip:
                    continue
                if len(sample_entries) < 24:
                    sample_entries.append(ent.name + ("/" if ent.is_dir() else ""))
                file_count += 1
                if file_count >= 200:
                    break
        except OSError:
            pass

    val = validate_project_folder(p) if exists else {"valid": False, "missing": ["Project.md", ".clinerules", ".clineignore"]}
    git_url = _parse_git_origin_url(p) if exists else ""
    names_low = {e.rstrip("/").lower() for e in sample_entries}
    if ".vscode" in names_low:
        pref_ide = "VS Code"
    elif ".idea" in names_low:
        pref_ide = "JetBrains IDE"
    elif any(n.endswith((".sln", ".csproj", ".vbproj")) for n in names_low):
        pref_ide = "Visual Studio"
    else:
        pref_ide = "Embedded Cline / CLI"

    raw_pt = (project_type or "").strip()
    builtin_types = set(HIGH_LEVEL_PROJECT_TYPES) | set(PLATFORM_TEMPLATE_DIRS.keys())
    is_builtin = (not raw_pt) or (raw_pt in builtin_types)

    ob = analyze_project_onboarding_needs(
        p if exists else Path(),
        raw_pt or "Software Application",
        scope_description=summary,
        include_remote_access=(raw_pt in ("IT Services", "WordPress & Websites")),
    )
    stacks = list(ob.get("detected_stacks") or [])
    suggested_type = raw_pt
    if not suggested_type:
        if "WordPress" in stacks:
            suggested_type = "WordPress & Websites"
        elif any(s in stacks for s in ("Proxmox VE", "Docker / Compose")):
            suggested_type = "IT Services"
        elif stacks:
            suggested_type = "Software Application"
        else:
            suggested_type = "Software Application" if is_standalone_app else "IT Services"

    hi_type, rec_subs = normalize_project_type_and_subcategories(suggested_type, [])
    stack_to_sub = {
        "Python": "Python", "PowerShell": "PowerShell", "PHP": "PHP", ".NET / C#": "C# / VB.NET",
        "C / C++": "C / C++", "Excel VBA": "Excel VBA",
        "Docker / Compose": "Docker & Docker Compose", "Proxmox VE": "Proxmox VE & Virtualization",
        "WordPress": "WordPress Core / Plugins / Themes",
    }
    valid_subs = set(list_subcategories_for_type(hi_type))
    for st in stacks:
        mapped = stack_to_sub.get(st, "")
        if mapped and mapped in valid_subs and mapped not in rec_subs:
            rec_subs.append(mapped)

    return {
        "folder": str(p) if str(folder_path or "").strip() else "",
        "exists": exists, "has_content": exists and file_count > 0,
        "file_count": file_count, "sample_entries": sample_entries,
        "already_initialized": bool(val.get("valid", False)),
        "detected_stacks": stacks, "suggested_project_type": suggested_type,
        "recommended_subcategories": rec_subs,
        "github_repo_url": git_url, "github_local_dir": str(p) if git_url else "",
        "preferred_ide": pref_ide,
        "is_builtin_type": is_builtin, "custom_type_needs_provisioning": not is_builtin,
        "recommended_skills": list(ob.get("recommended_skills") or []),
        "missing_skills": list(ob.get("missing_skills") or []),
        "recommended_tools": list(ob.get("recommended_tools") or []),
        "recommended_mcps": list(ob.get("recommended_mcps") or []),
    }


def build_new_project_onboarding_prompt(
    project_name: str,
    project_type: str,
    project_dir: str | Path,
    *,
    summary: str = "",
    is_standalone_app: bool = False,
    scan: dict[str, Any] | None = None,
) -> str:
    """Build a tailored Plan-mode onboarding brief for Cline when creating/onboarding a new Project or Standalone App."""
    sc = scan or inspect_folder_for_project_details(project_dir, project_type, summary=summary, is_standalone_app=is_standalone_app)
    kind_lbl = "Standalone Application (own app folder + Child .exe eligible)" if is_standalone_app else "Managed Project in AI Primer Agent Portfolio"
    has_existing = bool(sc.get("has_content"))
    is_custom = bool(sc.get("custom_type_needs_provisioning"))
    stacks_s = ", ".join(sc.get("detected_stacks") or []) or "(none detected yet)"
    subs_s = ", ".join(sc.get("recommended_subcategories") or []) or "(to be determined)"
    skills_s = ", ".join(sc.get("recommended_skills") or []) or "(core baseline)"
    tools_s = ", ".join(sc.get("recommended_tools") or []) or "(core baseline)"

    lines = [
        f"New Project Onboarding Request (Plan Mode): '{project_name}'",
        f"- Kind: {kind_lbl}",
        f"- Project Type: {project_type} ({'New Custom Type — FOSS Skills/Tools Provisioning Required' if is_custom else 'Built-in Project Type'})",
        f"- Project Folder: {project_dir}",
        f"- Folder State: {'Existing content detected (' + str(sc.get('file_count', 0)) + ' top-level entries; stacks: ' + stacks_s + ')' if has_existing else 'New / empty folder'}",
        f"- Pre-Detected Sub-Categories: {subs_s}",
        f"- Pre-Detected IDE: {sc.get('preferred_ide') or 'Embedded Cline / CLI'}",
    ]
    if sc.get("github_repo_url"):
        lines.append(f"- Pre-Detected Git Remote: {sc['github_repo_url']}")
    lines.extend([
        f"- Baseline Skills Attached: {skills_s}",
        f"- Baseline Tools Attached: {tools_s}",
        "",
        "## User High-Level Summary",
        (summary or "(No summary entered — ask the user for project goals after scanning the folder.)").strip(),
        "",
        "## Required Steps (Follow app-owner-onboarding Skill)",
    ])
    if has_existing:
        lines.append("1. **Scan Existing Functionality (Read-Only First):** Inspect pre-existing files in the Project Folder to understand architecture, languages, frameworks, build/test commands, services, and entry points.")
    else:
        lines.append("1. **Design Baseline Structure:** Based on the user's summary, propose the initial folder structure, tech stack, and living documentation.")
    lines.append(
        "2. **Auto-Determine `Project Details` & Ask Only for Gaps:** Populate all discoverable fields in `app_profile.json` (`subcategories`, `scope_description`, `preferred_ide`, `is_standalone_app`, `github_repo_url`, `skills`, `tools`, `mcps`) — these auto-sync into AI Primer Agent's `Project Details` form. Ask the user concise follow-up questions ONLY for information you cannot determine from the folder or summary."
    )
    if is_custom:
        lines.append(
            f"3. **New Project Type Provisioning (Workflow C — FOSS Only):** Because '{project_type}' is a new custom Project Type, use Web Search and `docs-hub` MCP to research and propose required Free & Open Source (FOSS) Skills (`.cline/skills/<skill>/SKILL.md`), Tools/CLIs/MCPs, and User-Input Templates (`Templates/`). Present the deployment plan before installing."
        )
    else:
        lines.append(
            "3. **Confirm Pre-Configured Skills & Tools:** Verify the built-in baseline Skills, Tools, and Templates cover the user's summary; flag any optional additions."
        )
    lines.append(
        "4. **Establish Living Ownership Docs (After User Confirmation):** Update `Project.md` (with `## Quick State`), `Specifications.md`, `Testing.md`, `.clinerules`, `.clineignore`, and `app_profile.json` non-destructively (zero plaintext secrets)."
    )
    return "\n".join(lines)


def sync_project_details_from_profile(project_dir: str | Path, *, db_path: Path | None = None) -> dict[str, Any]:
    """Sync AI-discovered fields from <project_dir>/app_profile.json back into SQLite Project Details."""
    prof = load_app_profile(project_dir)
    if not prof:
        return {"synced": False, "reason": "no_profile"}
    try:
        import storage as db
        pdir = str(Path(project_dir))
        subs = [str(x).strip() for x in (prof.get("subcategories") or []) if str(x).strip()]
        scope = str(prof.get("scope_description") or "").strip()
        pref_ide = str(prof.get("preferred_ide") or "").strip()
        is_sa = prof.get("is_standalone_app")
        kwargs: dict[str, Any] = {"db_path": db_path}
        if subs:
            kwargs["subcategories"] = subs
        if scope:
            kwargs["scope_description"] = scope
        if pref_ide:
            kwargs["preferred_ide"] = pref_ide
        if is_sa is not None:
            kwargs["is_standalone_app"] = bool(is_sa)
        db.set_project_properties(pdir, **kwargs)
        gh_url = str(prof.get("github_repo_url") or "").strip()
        gh_dir = str(prof.get("github_local_dir") or "").strip()
        if gh_url or gh_dir:
            norm_p = pdir.lower().rstrip("\\/")
            pr = next(
                (p for p in db.query_projects_and_tasks(db_path=db_path) if str(p.get("folder_path") or p.get("project_dir") or "").lower().rstrip("\\/") == norm_p),
                None,
            )
            if pr and pr.get("id"):
                upd: dict[str, Any] = {}
                if gh_url and not str(pr.get("github_repo_url") or "").strip():
                    upd["github_repo_url"] = gh_url
                if gh_dir and not str(pr.get("github_local_dir") or "").strip():
                    upd["github_local_dir"] = gh_dir
                if upd:
                    db.update_project_fields(int(pr["id"]), upd, db_path=db_path)
        # Auto-sync AI-deployed project skills (.cline/skills/*), templates (Templates/*), and profile skills/tools into UI dropdowns
        synced_caps: dict[str, list[str]] = {"skills": [], "tools": [], "templates": []}
        try:
            import cline as hcap
            disk_skills: list[str] = []
            sk_dir = Path(project_dir) / ".cline" / "skills"
            if sk_dir.is_dir():
                for ent in sorted(sk_dir.iterdir(), key=lambda x: x.name.lower()):
                    if ent.is_dir() and (ent / "SKILL.md").is_file():
                        disk_skills.append(ent.name)
            for sname in list(prof.get("skills") or []) + disk_skills:
                sn = str(sname or "").strip()
                if sn and sn not in synced_caps["skills"]:
                    hcap.save_attached_capability("project", pdir, "Skill", sn, db_path=db_path)
                    synced_caps["skills"].append(sn)
            for tname in list(prof.get("tools") or []) + [f"{m} MCP" for m in (prof.get("mcps") or []) if m]:
                tn = str(tname or "").strip()
                if tn and tn not in synced_caps["tools"]:
                    hcap.save_attached_capability("project", pdir, "Tool", tn, db_path=db_path)
                    synced_caps["tools"].append(tn)
            tpl_names = [str(x).strip() for x in (prof.get("templates") or []) if str(x).strip()]
            tpl_dir = Path(project_dir) / "Templates"
            if tpl_dir.is_dir():
                for ent in sorted(tpl_dir.iterdir(), key=lambda x: x.name.lower()):
                    if ent.is_file() and ent.stem not in tpl_names:
                        tpl_names.append(ent.stem)
            for tpl_n in tpl_names:
                if tpl_n not in synced_caps["templates"]:
                    hcap.save_attached_capability("project", pdir, "Template", tpl_n, db_path=db_path)
                    synced_caps["templates"].append(tpl_n)
        except Exception:
            pass
        return {"synced": True, "subcategories": subs, "preferred_ide": pref_ide, "is_standalone_app": bool(is_sa), "capabilities": synced_caps}
    except Exception as ex:
        return {"synced": False, "error": str(ex)}


def build_child_exe_from_profile(
    profile_path: str | Path, *, output_dir: str | Path = "",
    app_root: Path | None = None, skip_smoke_test: bool = False, timeout: float = 240.0,
) -> dict[str, Any]:
    """Invoke Scripts\\build_child_exe.ps1 to compile a stripped Child .exe into the project folder."""
    root = Path(app_root) if app_root else _hp.get_app_root()
    script = root / "Scripts" / "build_child_exe.ps1"
    if not script.is_file():
        return {"ok": False, "error": f"Child builder script not found: {script}"}
    args = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-File", str(script), "-ProfilePath", str(profile_path), "-WorkspaceRoot", str(root),
    ]
    if output_dir:
        args.extend(["-OutputDir", str(output_dir)])
    if skip_smoke_test:
        args.append("-SkipSmokeTest")
    try:
        with _hp.isolated_child_dll_dir():
            proc = subprocess.run(
                args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, creationflags=_NO_WIN,
            )
        return {"ok": proc.returncode == 0, "returncode": int(proc.returncode), "stdout": (proc.stdout or "")[-4000:], "stderr": (proc.stderr or "")[-2000:]}
    except Exception as ex:
        return {"ok": False, "returncode": -1, "error": str(ex)}


# ===========================================================================
# Unified Workspace Backend Facade (absorbed from hub_backend.py)
# ===========================================================================

import concurrent.futures
import ctypes
import datetime as _dt
import getpass
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import storage as _hp

if str(SYSADMIN_BIN) not in sys.path:
    sys.path.insert(0, str(SYSADMIN_BIN))

import sysadmin_backend as sb  # noqa: E402
import llm as gr  # noqa: E402
import storage as vault  # noqa: E402
import storage as db  # noqa: E402
import storage as hdt  # noqa: E402
import storage as hlog  # noqa: E402
import cline as hpb  # noqa: E402
import cline as hsk  # noqa: E402
import mcp as hws  # noqa: E402
import mcp as hdocs  # noqa: E402
import mcp as hrem  # noqa: E402
import mcp as hoi  # noqa: E402
import mcp as hsr  # noqa: E402

get_github_repo_status = get_repo_status
scan_github_folder = scan_for_secrets_and_large_files
test_remote_connectivity = hrem.test_remote_connectivity
open_remote_session = hrem.open_remote_session
run_remote_command = hrem.run_remote_command
register_portable_remote_ops_mcp = hrem.register_portable_remote_ops_mcp
register_portable_self_repair_mcp = hsr.register_portable_self_repair_mcp
run_declarative_regression_cases = hsr.run_declarative_regression_cases
add_self_repair_regression_case = hsr.add_regression_case
find_local_open_interpreter = hoi.find_local_open_interpreter
read_oi_config = hoi.read_oi_config
set_oi_instance_llm = hoi.set_oi_instance_llm
probe_oi_workspace = hoi.probe_oi_workspace
deploy_oi_to_workspace = hoi.deploy_oi_to_workspace
talk_to_open_interpreter = hoi.talk_to_open_interpreter
save_target_credential = vault.save_target_credential
get_target_credential = vault.get_target_credential
has_target_credential = vault.has_target_credential
delete_target_credential = vault.delete_target_credential
register_portable_open_interpreter_mcp = hoi.register_portable_open_interpreter_mcp

detect_host_os_label = hdt.detect_host_os_label

ENHANCEMENT_TYPES = db.ENHANCEMENT_TYPES
ENHANCEMENT_PRIORITIES = db.ENHANCEMENT_PRIORITIES
ENHANCEMENT_STATUSES = db.ENHANCEMENT_STATUSES
ENHANCEMENT_AREA_ELEMENTS = db.ENHANCEMENT_AREA_ELEMENTS
list_enhancements = db.list_enhancements
get_enhancement = db.get_enhancement
upsert_enhancement = db.upsert_enhancement
close_enhancement = db.close_enhancement
reopen_enhancement = db.reopen_enhancement
delete_enhancement = db.delete_enhancement
export_enhancements_for_cline = db.export_enhancements_for_cline
export_work_item_for_cline = db.export_work_item_for_cline
soft_delete_entity = db.soft_delete_entity
restore_deleted_entity = db.restore_deleted_entity
hard_delete_entity = db.hard_delete_entity
list_deleted_entities = db.list_deleted_entities

search_web = hws.search_web
fetch_url_text = hws.fetch_url_text
format_search_results_for_llm = hws.format_search_results_for_llm
probe_web_search_backend = hws.probe_web_search_backend
register_portable_web_search_mcp = hws.register_portable_web_search_mcp
register_portable_docs_mcp = hdocs.register_portable_docs_mcp
is_query_safe_for_web_search = hws.is_query_safe_for_web_search


def _ensure_tests_on_path() -> None:
    tdir = str(_hp.get_tests_dir())
    if tdir not in sys.path:
        sys.path.insert(0, tdir)


def build_regression_suite(*args, **kwargs):
    _ensure_tests_on_path()
    import hub_regression_runner as _hreg
    return _hreg.build_regression_suite(*args, **kwargs)


def run_regression_pack(*args, **kwargs):
    _ensure_tests_on_path()
    import hub_regression_runner as _hreg
    return _hreg.run_regression_pack(*args, **kwargs)


AUTO_ROUTER_MODEL_ID = "auto-router"


def start_auto_router(*args, **kwargs):
    import llm as _har
    return _har.start_auto_router(*args, **kwargs)


def get_auto_router():
    import llm as _har
    return _har.get_auto_router()


def stop_auto_router() -> None:
    import llm as _har
    _har.stop_auto_router()


def activate_auto_router_for_cline(
    router_base_url: str,
    data_dir: Path | None = None,
    *,
    context_window: int = 65536,
    max_tokens: int = 16384,
) -> dict:
    """Point isolated portable <APP_ROOT>\\Cline\\data at the Hub's in-process Auto-Router loopback proxy."""
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return set_active_llm(
        "openai",
        AUTO_ROUTER_MODEL_ID,
        base_url=(router_base_url or "").strip().rstrip("/"),
        api_key="auto-router-local",
        context_window=max(8192, int(context_window or 65536)),
        max_tokens=max(2048, int(max_tokens or 16384)),
        data_dir=eff_dd,
    )

log_event = hlog.log_event
log_error = hlog.log_error
mirror_error_to_workspace_logs = hlog.mirror_error_to_workspace_logs
read_recent_logs = hlog.read_recent_events
clear_logs = hlog.clear_logs
export_regression_cases = hlog.export_regression_cases
register_sensitive_usernames = hlog.register_sensitive_usernames

PROJECT_STATUSES = db.STATUSES
PROJECT_BRAGS = db.BRAGS
TEST_LEVELS = db.TEST_LEVELS
TEST_SCOPES = db.TEST_SCOPES
SAFETY_MODES = db.SAFETY_MODES
RELEASE_GATES = db.RELEASE_GATES
init_db = db.init_db
upsert_project_db = db.upsert_project
update_project_db = db.update_project_fields
upsert_task_db = db.upsert_task
update_task_db = db.update_task_fields
split_task_date_prefix = db.split_task_date_prefix
clean_task_titles_db = db.clean_task_titles_db
sync_project_db = db.sync_project_from_disk
query_projects_db = db.query_projects_and_tasks
get_project_db = db.get_project_by_id
get_task_db = db.get_task_by_id
delete_project_db = db.delete_project
set_project_parent_db = db.set_project_parent
get_project_warnings_db = db.get_project_warnings
clear_project_warnings_db = db.clear_project_warnings
get_project_config_db = db.get_project_config
set_project_config_db = db.set_project_config
get_effective_task_config_db = db.get_effective_task_config
set_task_config_db = db.set_task_config
lock_entity_for_testing_db = db.lock_entity_for_testing
get_entity_history_db = db.get_entity_history
get_closed_projects = db.get_closed_projects
mark_project_closed = db.mark_project_closed
upsert_project_test = db.upsert_project_test
get_project_test = db.get_project_test
record_project_test_run = db.record_project_test_run
load_llm_slots = db.load_llm_slots
save_llm_slot = db.save_llm_slot
delete_llm_slot = db.delete_llm_slot
list_llm_servers = db.list_llm_servers
upsert_llm_server = db.upsert_llm_server
list_cloud_llm_providers = db.list_cloud_llm_providers
upsert_cloud_llm_provider = db.upsert_cloud_llm_provider
get_project_brag = db.get_project_brag
get_task_brags_for_project = db.get_task_brags_for_project
set_app_kv = db.set_kv
get_app_kv = db.get_kv

BASE_DEFAULT_SKILLS = hsk.BASE_DEFAULT_SKILLS
PLATFORM_MCPS = hsk.PLATFORM_MCPS
resolve_mcps_for_platforms = hsk.resolve_mcps_for_platforms
supplement_project_connectors = hsk.supplement_project_connectors

AGENTS = sb.AGENTS
MAX_SLOTS = sb.MAX_SLOTS
LLM_PRESETS = sb.LLM_PRESETS
_LOCAL_URL_RE = sb._LOCAL_URL_RE


def local_os_name() -> str:
    sys_name = platform.system()
    if sys_name == "Darwin":
        return "macOS"
    if sys_name == "Linux":
        return "Linux"
    return "Windows"


def _build_protocols_by_os() -> dict[str, list[tuple[str, str]]]:
    cur_os = local_os_name()
    out: dict[str, list[tuple[str, str]]] = {
        "localhost": [(f"Local ({cur_os})", "local")],
    }
    for k, v in sb.PROTOCOLS_BY_OS.items():
        out[k] = list(v)
    return out


PROTOCOLS_BY_OS = _build_protocols_by_os()

def get_active_llm(data_dir: Path | None = None) -> dict:
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return sb.get_active_llm(data_dir=eff_dd)


def get_saved_llm_profiles(data_dir: Path | None = None) -> dict:
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return sb.get_saved_llm_profiles(data_dir=eff_dd)


fetch_openai_models = sb.fetch_openai_models
sanitize_alias = sb.sanitize_alias


def set_active_llm(
    provider: str,
    model: str,
    base_url: str = "",
    api_key: str = "",
    context_window: int = 32768,
    max_tokens: int = 16384,
    data_dir: Path | None = None,
) -> dict:
    """Update Cline LLM settings and mirror non-empty API keys into the per-user DPAPI vault."""
    eff_key = (api_key or "").strip()
    if data_dir is None and not eff_key:
        eff_key = vault.get_api_key(provider)
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    info = sb.set_active_llm(provider, model, base_url, eff_key, context_window, max_tokens, data_dir=eff_dd)
    if data_dir is None and eff_key:
        vault.save_api_key(provider, eff_key)
    return info


def get_web_search_enabled(data_dir: Path | None = None) -> bool:
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return sb.get_web_search_enabled(data_dir=eff_dd)


def set_web_search_enabled(enabled: bool, data_dir: Path | None = None) -> bool:
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return sb.set_web_search_enabled(enabled, data_dir=eff_dd)


def get_show_thinking_enabled(db_path: Path | None = None) -> bool:
    """Return True when detailed LLM thinking blocks should be shown in Cline (default True = On)."""
    try:
        raw = db.get_kv("show_detailed_thinking", "1", db_path=db_path)
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    except Exception:
        return True


def set_show_thinking_enabled(enabled: bool, db_path: Path | None = None) -> bool:
    """Persist Show Detailed Thinking preference in SQLite settings."""
    val = bool(enabled)
    try:
        db.set_kv("show_detailed_thinking", "1" if val else "0", db_path=db_path)
    except Exception:
        pass
    return val


def _cline_global_settings_path(data_dir: Path | None = None) -> Path:
    base = Path(data_dir) if data_dir is not None else _hp.get_portable_cline_data_dir(IDE_ROOT)
    return base / "settings" / "global-settings.json"


def read_cline_global_mode(data_dir: Path | None = None) -> tuple[str | None, float]:
    """Read Cline CLI's authoritative Plan/Act mode ('Plan' | 'Act' | None) and file mtime from settings/global-settings.json."""
    gs_path = _cline_global_settings_path(data_dir)
    try:
        if not gs_path.is_file():
            return None, 0.0
        mtime = float(gs_path.stat().st_mtime)
        doc = json.loads(gs_path.read_text(encoding="utf-8-sig"))
        if isinstance(doc, dict):
            raw = str(doc.get("planActMode") or "").strip().lower()
            if raw == "plan":
                return "Plan", mtime
            if raw == "act":
                return "Act", mtime
        return None, mtime
    except Exception:
        return None, 0.0


def write_cline_global_mode(mode: str, data_dir: Path | None = None) -> float:
    """Persist Cline CLI's authoritative 'planActMode' ('plan' | 'act') in settings/global-settings.json cleanly."""
    norm = "plan" if str(mode or "").strip().lower() == "plan" else "act"
    gs_path = _cline_global_settings_path(data_dir)
    try:
        gs_path.parent.mkdir(parents=True, exist_ok=True)
        doc: dict = {}
        if gs_path.is_file():
            try:
                loaded = json.loads(gs_path.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    doc = loaded
            except Exception:
                doc = {}
        if str(doc.get("planActMode") or "").strip().lower() != norm:
            doc["planActMode"] = norm
            tmp = gs_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            tmp.replace(gs_path)
        return float(gs_path.stat().st_mtime) if gs_path.is_file() else 0.0
    except Exception:
        return 0.0


def get_cline_mode(db_path: Path | None = None, data_dir: Path | None = None) -> str:
    """Return Cline's actual Plan/Act mode ('Plan' or 'Act').

    Reads Cline CLI's authoritative `<Cline\\data>\\settings\\global-settings.json` (`planActMode`)
    first so the UI always matches Cline's real startup/live mode, falling back to SQLite `cline_mode`
    (default 'Plan') when unset or when an isolated test DB is queried without `data_dir`.
    """
    use_disk = (data_dir is not None) or (db_path is None)
    if use_disk:
        disk_mode, _mt = read_cline_global_mode(data_dir=data_dir)
        if disk_mode in ("Plan", "Act"):
            return disk_mode
    try:
        raw = str(db.get_kv("cline_mode", "Plan", db_path=db_path) or "Plan").strip().lower()
        return "Act" if raw == "act" else "Plan"
    except Exception:
        return "Plan"


def set_cline_mode(mode: str, db_path: Path | None = None, data_dir: Path | None = None) -> str:
    """Persist Cline Plan/Act mode ('Plan' or 'Act') in both Cline's global-settings.json and SQLite."""
    norm = "Plan" if str(mode or "").strip().lower() == "plan" else "Act"
    if (data_dir is not None) or (db_path is None):
        write_cline_global_mode(norm, data_dir=data_dir)
    try:
        db.set_kv("cline_mode", norm, db_path=db_path)
    except Exception:
        pass
    return norm
find_agent_cli = sb.find_agent_cli
list_recent_sessions = sb.list_recent_sessions
load_targets = sb.load_targets
save_targets = sb.save_targets
disconnect_slot = sb.disconnect_slot
disconnect_all = sb.disconnect_all

DEV_ROOT = IDE_ROOT.parent

PLATFORMS: dict[str, dict] = {
    "IT Services": {"dir": str(IDE_ROOT / "SysAdmin"), "desc": "Localhost & remote Windows (WinRM/RDP), Linux & macOS (SSH) logs, diagnosis, repair & deployment"},
    "WordPress & Websites": {"dir": str(DEV_ROOT / "WordPress"), "desc": "WordPress, PHP, HTML, CSS, JavaScript, Local WP / XAMPP"},
    "Python": {"dir": str(DEV_ROOT / "Python IDE"), "desc": "Python scripting, Thonny, virtualenvs & automation"},
    "PowerShell": {"dir": str(DEV_ROOT / "PowerShell"), "desc": "Windows PowerShell 5.1 & PowerShell 7 (pwsh) scripting, modules, remoting & Pester testing"},
    "PHP": {"dir": str(DEV_ROOT / "PHP"), "desc": "Modern PHP 8.x, Composer, XAMPP/Apache & Xdebug debugging"},
    "C / C++": {"dir": str(DEV_ROOT / "CPP"), "desc": "Modern C / C++17-23, CMake, MSVC/GCC/Clang & LLDB debugging"},
    "Excel VBA": {"dir": str(DEV_ROOT / "Excel_VBA"), "desc": "Excel VBA macros, vba-edit (excel-vba CLI) & workbooks"},
    "C# / VB.NET": {"dir": str(DEV_ROOT / "ASP.NET"), "desc": "C#, VB.NET, .NET SDK & Visual Studio Community projects"},
}


def normalize_project_type(platform: str | None) -> str:
    """Normalize legacy/case-variant project type names (e.g. 'SysAdmin' -> 'IT Services', 'powershell' -> 'PowerShell')."""
    raw = str(platform or "").strip()
    if not raw or raw.lower() in ("sysadmin", "sysops"):
        return "IT Services"
    if raw in PLATFORMS:
        return raw
    low = raw.lower()
    for name in PLATFORMS:
        if name.lower() == low:
            return name
    return "IT Services"


SERVICE_APPS = hdt.SERVICE_APPS
TARGET_PROTOCOLS = hdt.TARGET_PROTOCOLS
TARGET_TYPES = hdt.TARGET_TYPES
TARGET_OS_TYPES = hdt.TARGET_OS_TYPES
normalize_short_name = hdt.normalize_short_name
upsert_target_db = hdt.upsert_target
upsert_child_service_db = hdt.upsert_child_service
upsert_child_folder_db = hdt.upsert_child_folder
delete_target_db = hdt.delete_target
list_targets = hdt.list_targets
list_project_targets = hdt.list_project_targets
attach_target_to_project = hdt.attach_target_to_project
attach_targets_to_entity = hdt.attach_targets_to_entity
list_target_hierarchy_db = hdt.list_target_hierarchy
format_target_short_summary = hdt.format_target_short_summary
format_target_lookup_options = hdt.format_target_lookup_options
expand_shorthand_references = hdt.expand_shorthand_references
list_installed_skills = hsk.list_installed_skills
resolve_skills_for_context = hsk.resolve_skills_for_context
sync_workspace_skills = hsk.sync_workspace_skills
build_skills_directive = hsk.build_skills_directive
PLAYBOOKS = hpb.PLAYBOOKS
ENTITY_TYPES = hpb.ENTITY_TYPES
ENTITY_LABELS = hpb.ENTITY_LABELS
list_playbooks = hpb.list_playbooks
get_playbook_fields = hpb.get_playbook_fields
validate_playbook_values = hpb.validate_playbook_values
compile_llm_optimal_brief = hpb.compile_llm_optimal_brief

WEB_SERVERS = ("Local WP", "XAMPP", "Apache", "Nginx", "IIS")
DATABASES = ("MySQL", "MariaDB", "SQLite", "PostgreSQL", "SQL Server")


def local_machine_name() -> str:
    try:
        return socket.gethostname()
    except Exception:
        return "localhost"


def local_username() -> str:
    try:
        u = getpass.getuser()
        if u:
            return u
    except Exception:
        pass
    return os.environ.get("USERNAME") or os.environ.get("USER") or ""


def local_default_alias(existing: set[str] | None = None) -> str:
    return sb.generate_alias(local_machine_name(), local_os_name(), "127.0.0.1", existing or set())


def is_localhost_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if not h:
        return False
    return h in ("localhost", "127.0.0.1", "::1", ".", local_machine_name().lower())


def _is_local_admin() -> bool:
    try:
        if sb.IS_WINDOWS:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return hasattr(os, "geteuid") and os.geteuid() == 0
    except Exception:
        return False


def connect_target_with_pwd(cfg: dict, log) -> dict:
    """Connect & verify a local or remote target, capturing its working directory."""
    if cfg.get("protocol") == "local":
        host = local_machine_name()
        user = (cfg.get("user") or "").strip() or local_username()
        os_name = local_os_name()
        targets = [t for t in sb.load_targets() if t.get("slot") != cfg["slot"]]
        existing = {t["alias"] for t in targets}
        alias = sb.sanitize_alias(cfg.get("alias", "")) or local_default_alias(existing)
        if alias in existing:
            alias = sb.generate_alias(alias, os_name, "127.0.0.1", existing)
        is_admin = _is_local_admin()
        det_os = f"{os_name} ({platform.release()})"
        work_dir = cfg.get("local_dir") or str(IDE_ROOT)
        if not Path(work_dir).is_dir():
            work_dir = str(IDE_ROOT)
        entry = {
            "slot": int(cfg["slot"]),
            "alias": alias,
            "os": os_name,
            "protocol": "local",
            "host": host,
            "hostname": host,
            "port": 0,
            "user": user,
            "detected_os": det_os,
            "admin": "Yes" if is_admin else "No",
            "remote_pwd": work_dir,
            "use_current_user": True,
        }
        sb.save_targets(targets + [entry])
        vault.tighten_file_acl(sb.sessions_file())
        vault.save_target_username(host, 0, "local", user)
        log(f"[PASS] Connected local computer '{host}' as '{user}' (alias='{alias}', Admin={entry['admin']}).")
        return entry

    entry = sb.connect_target(cfg, log)
    pwd_cmd = "(Get-Location).Path" if entry["os"] == "Windows" else "pwd"
    shell = "powershell" if entry["os"] == "Windows" else "default"
    rc, out, _ = sb._run_probe(entry["alias"], pwd_cmd, shell)
    if rc == 0 and out.strip():
        entry["remote_pwd"] = out.strip().splitlines()[0].strip()
        targets = [t for t in sb.load_targets() if t.get("slot") != entry["slot"]]
        sb.save_targets(targets + [entry])
    vault.tighten_file_acl(sb.sessions_file())
    if entry.get("user") and entry.get("host"):
        vault.save_target_username(entry["host"], entry.get("port", 0), entry.get("protocol", ""), entry["user"])
    return entry


def format_context_summary(platform: str, local_dir: str, targets: list[dict] | None = None) -> str:
    """Human-readable strip showing local machine/folder + connected remote target names."""
    targets = load_targets() if targets is None else targets
    local_part = f"Local [{local_machine_name()}]: {local_dir}"
    if not targets:
        return f"{local_part}  |  Remote Targets: none"
    rem = []
    for t in sorted(targets, key=lambda x: x.get("slot", 0)):
        rpwd = t.get("remote_pwd") or ""
        detail = f"{t.get('hostname') or t.get('host', '')}" + (f" | {rpwd}" if rpwd else "")
        rem.append(f"{t['alias']} ({detail})")
    return f"{local_part}  |  Targets: " + ", ".join(rem)


def build_session_context(
    platform: str,
    local_dir: str,
    targets: list[dict] | None = None,
    web_server: str = "",
    database: str = "",
    extra_folders: list[str] | None = None,
    project_name: str = "",
    task_name: str = "",
    task_dir: str = "",
    canonical_targets: list[dict] | None = None,
    active_skills: list[dict] | None = None,
    prompt_text: str = "",
) -> str:
    """Build explicit, unambiguous project/task/folder/machine/services/skills context preamble for the AI agent."""
    targets = load_targets() if targets is None else targets
    folders = normalize_folders(local_dir, extra_folders)
    primary_dir = folders[0] if folders else local_dir
    proj_md = Path(primary_dir) / PROJECT_MD_NAME if primary_dir else None
    lines = []
    if project_name:
        lines.append(f"Active Project: {project_name}")
    if task_name:
        lines.append(f"Active Task: {task_name}" + (f" ({task_dir})" if task_dir else ""))
    lines.append(f"Active Platform: {platform}")
    skills = list(active_skills) if active_skills is not None else hsk.resolve_skills_for_context(
        platform, canonical_targets or [],
    )
    sk_dir = hsk.build_skills_directive(skills)
    if sk_dir:
        lines.append(sk_dir)
    lines.append(f"Local Workstation: {local_machine_name()} | Project Folder: {primary_dir}")
    if len(folders) > 1:
        lines.append("Additional Active Folders:")
        for fld in folders[1:]:
            lines.append(f"  - {fld}")
    if proj_md and proj_md.is_file():
        lines.append(
            f"Project Contract: {proj_md} (read at start of task; keep Context Restoration Prompt, "
            "Specifications, .clinerules, and .clineignore up to date whenever new information is added)."
        )
    if platform == "WordPress & Websites" and (web_server or database):
        lines.append(f"Selected Web Stack: Web Server={web_server or 'unspecified'}, Database={database or 'unspecified'}")
    if canonical_targets:
        lines.append("Registered Targets, Services & Folders (use @short_name shorthands):")
        for ct in canonical_targets[:20]:
            sn = str(ct.get("short_name") or "").strip()
            pfx = f"@{sn}" if sn else f"#{ct.get('id', '')}"
            lines.append(f"  - {pfx} => {hdt.format_target_short_summary(ct)}")
    if prompt_text and canonical_targets:
        exp = hdt.expand_shorthand_references(prompt_text, canonical_targets)
        if exp["context_block"]:
            lines.append(exp["context_block"])
    if targets:
        run_ps1 = str(SYSADMIN_BIN / "sysadmin-run.ps1")
        has_remote = any(t.get("protocol") != "local" for t in targets)
        lines.append("Connected Computers (reference explicitly by alias; zero passwords in CLI):")
        for t in sorted(targets, key=lambda x: x.get("slot", 0)):
            rpwd = t.get("remote_pwd") or "(default)"
            scope = "Local computer - run commands directly in local shell" if t.get("protocol") == "local" else f"Proto={t['protocol']}"
            lines.append(
                f"  - {t['alias']} | Hostname={t.get('hostname') or t.get('host', '')} | User={t.get('user', '')} | OS={t['os']} ({t.get('detected_os', t['os'])}) "
                f"| Folder={rpwd} | {scope} | Admin={t.get('admin', '?')}"
            )
        if has_remote:
            lines.append(f"Run remote commands via: powershell.exe -NoProfile -ExecutionPolicy Bypass -File '{run_ps1}' -Target <alias> [-Shell powershell|cmd] -Command '<cmd>'")
    return "\n".join(lines)


def portable_cline_home(portable_root: Path | None = None) -> Path:
    """Return the isolated portable Cline config directory (<APP_ROOT>\\ClineData)."""
    return _hp.ensure_portable_cline_home(portable_root)


def portable_cline_data_dir(portable_root: Path | None = None) -> Path:
    """Return the isolated portable Cline data directory (<APP_ROOT>\\ClineData\\data)."""
    return _hp.get_portable_cline_data_dir(portable_root)


def portable_cline_cli_args(portable_root: Path | None = None) -> list[str]:
    """Return mandatory CLI isolation flags (--config, --data-dir) for bundled portable Cline."""
    chome = portable_cline_home(portable_root)
    return ["--config", str(chome), "--data-dir", str(chome / "data")]


def build_portable_cline_env(portable_root: Path | None = None) -> dict[str, str]:
    """Return subprocess environment forcing bundled Cline to use <APP_ROOT>\\ClineData exclusively."""
    env = os.environ.copy()
    chome = portable_cline_home(portable_root)
    env["CLINE_DIR"] = str(chome)
    return env


def bootstrap_portable_cline_config(
    slots: list[dict] | None = None,
    *,
    preferred_slot: dict | None = None,
    vault_path: Path | None = None,
    portable_root: Path | None = None,
) -> dict:
    """Ensure <APP_ROOT>\\ClineData has portable MCPs, bundled Skills, and the Hub's active LLM configured."""
    root = Path(portable_root) if portable_root else IDE_ROOT
    chome = portable_cline_home(root)
    cdata = chome / "data"
    # Wire portable MCP servers into isolated ClineData (never touching ~/.cline)
    try:
        hws.register_portable_web_search_mcp(root, data_dir=cdata)
    except Exception:
        pass
    try:
        hdocs.register_portable_docs_mcp(root, data_dir=cdata)
    except Exception:
        pass
    try:
        import llm as pllm
        if pllm.ddg_mcp_exe(root).is_file() or pllm.ddg_venv_python(root).is_file():
            pllm.register_portable_ddg_mcp(root, data_dir=cdata)
    except Exception:
        pass
    try:
        import cline as dbg_tools
        dbg_tools.register_portable_debug_mcps(root, data_dir=cdata)
    except Exception:
        pass

    target_slot = preferred_slot
    if target_slot is None:
        all_slots = list(slots) if slots is not None else load_llm_slots()
        enabled = [s for s in sorted(all_slots, key=lambda x: int(x.get("slot", 9))) if s.get("enabled")]
        # Prefer Slot 1 (LLM 1), else first enabled slot with a model/URL
        target_slot = next((s for s in enabled if int(s.get("slot", 0)) == 1 and (s.get("model") or s.get("base_url"))), None)
        if target_slot is None:
            target_slot = next((s for s in enabled if s.get("model") or s.get("base_url") or s.get("provider") == "gemini"), None)
    if target_slot is not None:
        try:
            return activate_llm_slot(target_slot, vault_path=vault_path, data_dir=cdata)
        except Exception:
            pass
    return get_active_llm(data_dir=cdata)


def open_native_agent_tui(agent: str, cwd: str, conv_id: str | None = None, llm: dict | None = None) -> None:
    """Open bundled portable Cline TUI in an isolated window using <APP_ROOT>\\ClineData."""
    bin_path = find_agent_cli(agent)
    if not bin_path:
        raise RuntimeError(f"{agent} CLI not found. Install it on the Software tab.")
    work_dir = cwd if Path(cwd).is_dir() else str(IDE_ROOT)
    env = build_portable_cline_env()
    if agent == "Cline":
        eff_llm = llm if llm is not None else get_active_llm(data_dir=portable_cline_data_dir())
        args = resolve_cline_invocation(bin_path) + portable_cline_cli_args() + ["--tui", "-c", work_dir]
        if eff_llm:
            cli_prov = cline_cli_provider_id(eff_llm)
            mdl = (eff_llm.get("model") or "").strip()
            if cli_prov and cli_prov != "unknown":
                args.extend(["-P", cli_prov])
            if mdl and mdl != "unknown":
                args.extend(["-m", mdl])
        if conv_id:
            args.extend(["--id", conv_id])
    else:
        args = [bin_path]
    with _hp.isolated_child_dll_dir():
        if sb.IS_WINDOWS:
            wt = shutil.which("wt")
            if wt:
                subprocess.Popen([wt, "-d", work_dir, "cmd", "/k"] + args, env=env)
            else:
                subprocess.Popen(["cmd.exe", "/k"] + args, cwd=work_dir, env=env,
                                 creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        else:
            subprocess.Popen(args, cwd=work_dir, env=env)


def _ping_host(host: str) -> bool:
    flag = "-n" if sb.IS_WINDOWS else "-c"
    wflag = "-w" if sb.IS_WINDOWS else "-W"
    wval = "800" if sb.IS_WINDOWS else "1"
    try:
        res = subprocess.run(
            ["ping", flag, "1", wflag, wval, host],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2.5, creationflags=_NO_WIN,
        )
        return res.returncode == 0
    except Exception:
        return False


def _session_auth_ready(entry: dict) -> bool:
    proto = entry.get("protocol", "")
    if proto == "local":
        return True
    if proto == "winrm":
        if entry.get("use_current_user"):
            return True
        return sb._cred_file("winrm", entry["host"], int(entry["port"]), entry.get("user", "")).is_file()
    if proto == "ssh-dpapi":
        return sb._cred_file("ssh-dpapi", entry["host"], int(entry["port"]), entry.get("user", "")).is_file()
    return False


def probe_target_led(entry: dict, is_connected: bool = True) -> tuple[str, str]:
    """Return (led_color, status_text): 'green' (online+ready), 'amber' (online, not logged in), 'red' (offline)."""
    if entry.get("protocol") == "local":
        if is_connected:
            return "green", f"Local Computer Connected ({entry.get('user') or local_username()})"
        return "amber", "Local Computer - Not Connected (Click Connect)"
    host = (entry.get("host") or "").strip()
    port = int(entry.get("port") or 0)
    if not host:
        return "red", "No host configured"
    tcp_ok = (port > 0) and sb._test_tcp(host, port, timeout=1.2)
    if tcp_ok:
        if is_connected and _session_auth_ready(entry):
            return "green", "Online & Connected (Ready)"
        return "amber", "Online - Not Logged In"
    if _ping_host(host):
        return "amber", f"Online (Ping OK, port {port} closed)"
    return "red", "Offline / Unreachable"


def _server_friendly_name(host: str, port: int) -> str:
    hp = f"{host}:{port}"
    if host in ("127.0.0.1", "localhost") and port in (11438, 8088):
        return f"Portable llama-server ({hp})"
    if host in ("127.0.0.1", "localhost") and port == 1337:
        return f"Jan Local LLM Server ({hp})"
    if host in ("127.0.0.1", "localhost") and port == 3001:
        return f"AnythingLLM Desktop ({hp})"
    if host in ("127.0.0.1", "localhost") and port == 8080:
        return f"Open WebUI ({hp})"
    if host == "192.168.0.16" and port == 11434:
        return f"Dell-XEON Ollama Server ({hp})"
    return f"Local/LAN LLM server ({hp})"


def _cloud_host_port(provider: str, base_url: str = "") -> tuple[str, int]:
    """Return (host, port) to test TCP internet reachability for a Cloud LLM."""
    prov = (provider or "").strip().lower()
    url = (base_url or "").strip()
    if prov == "gemini":
        if url and not _LOCAL_URL_RE.match(url):
            parsed = urllib.parse.urlparse(url)
            if parsed.hostname:
                return parsed.hostname, (parsed.port or (443 if parsed.scheme == "https" else 80))
        return "generativelanguage.googleapis.com", 443
    if url:
        parsed = urllib.parse.urlparse(url)
        if parsed.hostname:
            return parsed.hostname, (parsed.port or (443 if parsed.scheme == "https" else 80))
    return "", 0


def check_llm_reachable(llm: dict | None = None, data_dir: Path | None = None) -> tuple[bool, str]:
    """Verify active LLM is configured and reachable over TCP (Local, LAN, and Cloud)."""
    llm = get_active_llm(data_dir) if llm is None else llm
    prov = llm.get("provider", "unknown")
    model = llm.get("model", "unknown")
    if prov == "unknown" or model == "unknown":
        return False, "No LLM configured — configure an LLM on the LLMs tab."
    if llm.get("is_local"):
        url = (llm.get("base_url") or "").strip()
        if not url:
            return False, "Local LLM Base URL is blank — configure it on the LLMs tab."
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not sb._test_tcp(host, port, timeout=1.0):
            label = _server_friendly_name(host, port)
            return False, f"{label} is offline — start it on the Software tab (or power on the server) or select another LLM."
        return True, f"Local LLM ready ({prov}/{model})"
    prof = get_saved_llm_profiles(data_dir)
    if prov == "gemini" and not prof.get("has_gemini_key"):
        return False, "Gemini API key missing — configure your key on the LLMs tab."
    chost, cport = _cloud_host_port(prov, llm.get("base_url", ""))
    if chost and cport and not sb._test_tcp(chost, cport, timeout=1.5):
        return False, f"Offline: Cloud LLM ({chost}:{cport}) unreachable — check your internet connection."
    return True, f"Cloud LLM ready ({prov}/{model})"


def _slot_vault_key(slot_num: int) -> str:
    return f"llm_slot_{int(slot_num)}"


def _server_vault_key(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")
    return f"llm_server_{slug}" if slug else ""


def save_llm_slot_api_key(
    slot_num: int,
    provider: str,
    api_key: str,
    vault_path: Path | None = None,
    server_name: str = "",
) -> None:
    k = (api_key or "").strip()
    if not k:
        return
    vault.save_api_key(_slot_vault_key(slot_num), k, vault_path=vault_path)
    vault.save_api_key(provider, k, vault_path=vault_path)
    skey = _server_vault_key(server_name)
    if skey:
        vault.save_api_key(skey, k, vault_path=vault_path)


def get_llm_slot_api_key(
    slot_num: int,
    provider: str,
    vault_path: Path | None = None,
    server_name: str = "",
) -> str:
    def _lookup(vp: Path | None) -> str:
        skey = _server_vault_key(server_name)
        if skey:
            val = vault.get_api_key(skey, vault_path=vp)
            if val:
                return val
        return vault.get_api_key(_slot_vault_key(slot_num), vault_path=vp) or vault.get_api_key(provider, vault_path=vp)

    found = _lookup(vault_path)
    if found or vault_path is not None:
        return found
    try:
        inst_root = _hp.get_install_root().resolve()
        if inst_root != _hp.get_app_root().resolve():
            inst_vp = _hp.get_default_vault_path(inst_root)
            if inst_vp.is_file():
                return _lookup(inst_vp)
    except Exception:
        pass
    return ""


def _cline_saved_api_key(provider: str, data_dir: Path | None = None) -> str:
    """Read saved API key from Cline secrets.json/providers.json (never logged)."""
    d = sb.cline_data_dir(data_dir)
    sec = sb._read_json(d / "secrets.json")
    prov = sb._read_json(d / "settings" / "providers.json").get("providers") or {}
    if provider == "gemini":
        return str(sec.get("geminiApiKey") or ((prov.get("gemini") or {}).get("settings") or {}).get("apiKey") or "").strip()
    return str(sec.get("openAiApiKey") or ((prov.get("openai-compatible") or {}).get("settings") or {}).get("apiKey") or "").strip()


def _fetch_models_via_node(url: str, api_key: str = "", timeout: float = 8.0) -> list[str]:
    """Fetch OpenAI-compatible /models via node.exe TLS (avoids pythonw.exe AV socket resets on HTTPS)."""
    node = shutil.which("node")
    if not node:
        return []
    script = (
        "const u = process.env.HUB_M_URL, k = process.env.HUB_M_KEY || '';"
        "const h = {'Accept':'application/json','User-Agent':'DevHub'};"
        "if (k && k.toLowerCase() !== 'none') h['Authorization'] = 'Bearer ' + k;"
        "fetch(u, {headers: h}).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })"
        ".then(j => { const arr = Array.isArray(j) ? j : (j.data || j.models || []);"
        "const ids = [...new Set(arr.map(x => String((x && (x.id || x.name)) || '').replace(/^models\\//, '')).filter(Boolean))].sort();"
        "console.log(JSON.stringify(ids)); }).catch(e => { console.error(String(e)); process.exit(2); });"
    )
    env = os.environ.copy()
    env["HUB_M_URL"] = url
    env["HUB_M_KEY"] = api_key or ""
    res = subprocess.run(
        [node, "-e", script], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, env=env, creationflags=_NO_WIN,
    )
    if res.returncode == 0 and res.stdout.strip():
        data = json.loads(res.stdout.strip())
        if isinstance(data, list):
            return [str(x) for x in data if str(x).strip()]
    return []


_HOST_WEBUI_CACHE: dict[str, tuple[float, str]] = {}
_CLOUD_CHAT_URLS: tuple[tuple[str, str], ...] = (
    ("generativelanguage.googleapis.com", "https://gemini.google.com/"),
    ("api.openai.com", "https://chatgpt.com/"),
    ("api.anthropic.com", "https://claude.ai/"),
    ("api.deepseek.com", "https://chat.deepseek.com/"),
    ("api.x.ai", "https://grok.com/"),
    ("api.perplexity.ai", "https://www.perplexity.ai/"),
    ("openrouter.ai", "https://openrouter.ai/chat"),
    ("api.groq.com", "https://console.groq.com/playground"),
    ("api.mistral.ai", "https://chat.mistral.ai/"),
)


def _detect_host_webui_url(host: str, *, timeout: float = 0.7) -> str:
    """Detect a companion web chat UI (e.g. Open WebUI on :8080/:3000 or AnythingLLM on :3001) on host (cached 5m)."""
    h = (host or "").strip().lower()
    if not h:
        return ""
    now = time.monotonic()
    cached = _HOST_WEBUI_CACHE.get(h)
    if cached is not None and (now - cached[0]) < 300.0:
        return cached[1]
    found = ""
    for port in (8080, 3000, 3001):
        if not sb._test_tcp(h, port, timeout=min(0.5, timeout)):
            continue
        cand = f"http://{host}:{port}/"
        try:
            req = urllib.request.Request(cand, headers={"Accept": "text/html", "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ctype = str(resp.headers.get("Content-Type") or "").lower()
                if int(getattr(resp, "status", 200)) == 200 and ("html" in ctype or not ctype):
                    found = cand
                    break
        except Exception:
            continue
    _HOST_WEBUI_CACHE[h] = (now, found)
    return found


def resolve_llm_chat_url(slot: dict | None, *, probe_webui: bool = False) -> str:
    """Return the browser Chat UI URL for an LLM Server/Model if available, else ''."""
    if not isinstance(slot, dict):
        return ""
    prov = str(slot.get("provider") or "").strip().lower()
    name = str(slot.get("name") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip()
    low_url = url.lower()

    if prov == "gemini" or "generativelanguage.googleapis.com" in low_url or "gemini" in name:
        return "https://gemini.google.com/"
    if prov == "anthropic" or "api.anthropic.com" in low_url or "claude" in name:
        return "https://claude.ai/"
    for host_key, chat_u in _CLOUD_CHAT_URLS:
        if host_key in low_url:
            return chat_u

    if not url:
        return ""
    try:
        parsed = urllib.parse.urlparse(url)
        scheme = parsed.scheme or "http"
        host = (parsed.hostname or "").strip()
        port = parsed.port
    except Exception:
        return ""
    if not host:
        return ""
    origin = f"{scheme}://{host}:{port}/" if port else f"{scheme}://{host}/"

    # llama.cpp / LocalLLM, Open WebUI, AnythingLLM expose their browser Chat UI directly at origin '/'
    try:
        import llm as pllm
        if pllm.is_portable_llm_slot(slot, IDE_ROOT):
            return origin
    except Exception:
        pass
    if any(k in name for k in ("llama.cpp", "llama-server", "open webui", "openwebui", "anythingllm")):
        return origin
    if port in (8080, 11438, 3000, 3001) and _LOCAL_URL_RE.match(url):
        return origin

    # Ollama (:11434) has no web UI on :11434 itself; return companion Open WebUI / AnythingLLM on the same host if present
    if is_ollama_slot(slot) or port == 11434:
        cached = _HOST_WEBUI_CACHE.get(host.lower())
        if cached is not None and (time.monotonic() - cached[0]) < 300.0:
            return cached[1]
        if probe_webui:
            return _detect_host_webui_url(host)
        return ""
    return ""


def is_localhost_url(base_url: str) -> bool:
    """Return True if base_url points strictly to localhost (127.0.0.1 / localhost / ::1)."""
    raw = (base_url or "").strip()
    if not raw:
        return False
    try:
        host = (urllib.parse.urlparse(raw).hostname or "").strip().lower()
        return host in ("127.0.0.1", "localhost", "::1")
    except Exception:
        return False


def is_slot_model_changeable(slot: dict | None) -> tuple[bool, str]:
    """Allow model changes ONLY on localhost or Cloud LLM servers; lock LAN servers to protect other users."""
    if not isinstance(slot, dict):
        return False, "No LLM slot configured."
    tier = str(slot.get("tier") or "").strip().lower()
    prov = str(slot.get("provider") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip()

    if url:
        if is_localhost_url(url):
            return True, ""
        # Any non-loopback private/LAN IP or .local host is strictly a shared LAN server
        try:
            host = (urllib.parse.urlparse(url).hostname or "").strip().lower()
            if host.endswith(".local") or host.endswith(".lan"):
                return False, "Model changes are disabled for LAN LLM servers to avoid interrupting other users."
            try:
                ip_obj = ipaddress.ip_address(host)
                if ip_obj.is_private or ip_obj.is_link_local:
                    return False, "Model changes are disabled for LAN LLM servers to avoid interrupting other users."
            except ValueError:
                pass
        except Exception:
            pass

    if tier == "lan":
        return False, "Model changes are disabled for LAN LLM servers to avoid interrupting other users."
    if tier == "cloud" or prov in ("gemini", "anthropic"):
        return True, ""
    if tier == "local" and (not url or is_localhost_url(url)):
        return True, ""
    # Public internet OpenAI-compatible URL -> Cloud
    if url and not _LOCAL_URL_RE.match(url):
        return True, ""
    return False, "Model changes are only allowed on localhost or Cloud LLM servers."


def unload_localhost_llm_models(
    slot: dict | None,
    *,
    exclude_model: str = "",
    portable_root: Path | None = None,
) -> list[str]:
    """Unload any currently running model(s) on a localhost LLM server (llama-server or Ollama) before loading a new one."""
    if not isinstance(slot, dict):
        return []
    url = str(slot.get("base_url") or "").strip()
    if url and not is_localhost_url(url):
        return []
    root = Path(portable_root) if portable_root else IDE_ROOT
    unloaded: list[str] = []
    if is_ollama_slot(slot):
        try:
            parsed = urllib.parse.urlparse(url)
            origin = f"{parsed.scheme or 'http'}://{parsed.hostname or '127.0.0.1'}:{parsed.port or 11434}"
            code, raw = _http_json_request(f"{origin}/api/ps", headers={"Accept": "application/json"}, timeout=2.0)
            if 200 <= code < 300 and raw.strip():
                excl = (exclude_model or "").strip().lower()
                for m in (json.loads(raw).get("models") or []):
                    mname = str((m or {}).get("name") or (m or {}).get("model") or "").strip()
                    if mname and (not excl or mname.lower() != excl):
                        try:
                            _http_json_request(
                                f"{origin}/api/generate",
                                payload={"model": mname, "keep_alive": 0},
                                headers={"Content-Type": "application/json"},
                                timeout=6.0,
                            )
                            unloaded.append(mname)
                        except Exception:
                            pass
        except Exception:
            pass
        return unloaded

    try:
        import llm as pllm
        if pllm.is_portable_llm_slot(slot, root):
            _mf, m_port = pllm.resolve_slot_local_llm_target(slot, root)
            eff_port = int(m_port or pllm.load_manifest(root).get("port") or pllm.DEFAULT_PORT)
            if pllm.is_portable_llm_running(root, port=eff_port):
                return pllm.unload_loaded_llama_models(eff_port, exclude_model=exclude_model)
    except Exception:
        pass
    return unloaded


def fetch_slot_models(
    slot: dict,
    api_key: str = "",
    data_dir: Path | None = None,
    vault_path: Path | None = None,
    timeout: float = 4.0,
) -> list[str]:
    """Fetch available models for any LLM slot (Local Jan, LAN Ollama, Custom OpenAI, or Google Gemini)."""
    prov = (slot.get("provider") or "openai").strip().lower()
    slot_num = int(slot.get("slot") or 0)
    sname = str(slot.get("name") or "")
    key = (api_key or "").strip() or get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=sname) or _cline_saved_api_key(prov, data_dir=data_dir)
    if prov == "gemini":
        if not key:
            return []
        url = "https://generativelanguage.googleapis.com/v1beta/openai/models"
        models = _fetch_models_via_node(url, key, timeout=max(timeout, 8.0))
        if models:
            return models
        raw = fetch_openai_models("https://generativelanguage.googleapis.com/v1beta/openai", key, timeout=timeout)
        return sorted({re.sub(r"^models/", "", m) for m in raw if m})

    base_url = (slot.get("base_url") or "").strip().rstrip("/")
    is_local_pllm = False
    local_disk_models: list[str] = []
    try:
        import llm as pllm
        is_local_pllm = pllm.is_portable_llm_slot(slot, IDE_ROOT)
        if is_local_pllm:
            local_disk_models = [
                str(m.get("alias") or "").strip()
                for m in pllm.list_downloaded_models(IDE_ROOT)
                if str(m.get("alias") or "").strip()
            ]
    except Exception:
        pass

    live_models: list[str] = []
    if base_url:
        parsed = urllib.parse.urlparse(base_url)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if host:
            # Fast TCP pre-check so offline local/LAN servers return instantly (<1s)
            if (not _LOCAL_URL_RE.match(base_url)) or sb._test_tcp(host, port, timeout=1.0):
                if base_url.lower().startswith("https://"):
                    live_models = _fetch_models_via_node(base_url + "/models", key, timeout=max(timeout, 6.0))
                if not live_models:
                    live_models = fetch_openai_models(base_url, key, timeout=timeout)

    if is_local_pllm and local_disk_models:
        merged: list[str] = []
        seen_low: set[str] = set()
        for m in list(live_models) + local_disk_models:
            ms = str(m or "").strip()
            if ms and ms.lower() not in seen_low:
                seen_low.add(ms.lower())
                merged.append(ms)
        return merged
    return live_models


def _find_system_curl_bin() -> str:
    if sys.platform == "win32":
        cand = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
        if cand.is_file():
            return str(cand)
        w = shutil.which("curl.exe")
        if w:
            return w
    return shutil.which("curl") or ""


def _should_curl_fallback(exc: Exception) -> bool:
    """Return True when urllib failed with a socket reset / AV TLS block (e.g. WinError 10054)."""
    msg = str(exc or "").lower()
    if isinstance(exc, ConnectionResetError):
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, ConnectionResetError):
        return True
    return any(tok in msg for tok in ("10054", "connectionreseterror", "forcibly closed", "eof occurred", "ssl", "unexpected eof"))


def _curl_json_request(
    url: str,
    body_bytes: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    cancel_event=None,
) -> tuple[int, str]:
    """Execute an HTTP/HTTPS GET or POST via Windows Schannel curl.exe (AV-safe, zero secrets in CLI args)."""
    import tempfile

    curl_exe = _find_system_curl_bin()
    if not curl_exe:
        raise RuntimeError("System curl.exe not available for AV-safe HTTP fallback.")
    args = [
        curl_exe, "-sS",
        "--connect-timeout", str(min(15, max(2, int(timeout)))),
        "--max-time", str(max(3, int(timeout))),
        "-w", "\n%{http_code}",
    ]
    if sys.platform == "win32" and url.lower().startswith("https://"):
        args.append("--ssl-no-revoke")
    if body_bytes is not None:
        args.extend(["-X", "POST", "--data-binary", "@-"])

    hdr_cfg: Path | None = None
    try:
        secret_lines: list[str] = []
        for k, v in (headers or {}).items():
            if k.lower() in ("authorization", "x-api-key", "api-key"):
                esc = str(v).replace("\\", "\\\\").replace('"', '\\"')
                secret_lines.append(f'header = "{k}: {esc}"')
            else:
                args.extend(["-H", f"{k}: {v}"])
        if secret_lines:
            fd, tmp_p = tempfile.mkstemp(prefix="devhub_ch_", suffix=".cfg")
            os.close(fd)
            hdr_cfg = Path(tmp_p)
            hdr_cfg.write_text("\n".join(secret_lines) + "\n", encoding="utf-8")
            args.extend(["-K", str(hdr_cfg)])
        args.append(url)

        if cancel_event is None:
            run_kw: dict[str, Any] = {
                "capture_output": True,
                "timeout": max(5, int(timeout) + 5),
                "creationflags": _NO_WIN,
            }
            if body_bytes is not None:
                run_kw["input"] = body_bytes
            else:
                run_kw["stdin"] = subprocess.DEVNULL
            res = subprocess.run(args, **run_kw)
            rc, out_b, err_b = res.returncode, res.stdout or b"", res.stderr or b""
        else:
            proc = subprocess.Popen(
                args, stdin=subprocess.PIPE if body_bytes is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WIN,
            )
            if body_bytes is not None and proc.stdin is not None:
                try:
                    proc.stdin.write(body_bytes)
                    proc.stdin.close()
                except OSError:
                    pass
            deadline = time.monotonic() + max(5.0, float(timeout) + 5.0)
            while proc.poll() is None:
                if cancel_event.is_set():
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    raise RuntimeError("Cancelled by user.")
                if time.monotonic() > deadline:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    raise TimeoutError(f"Request timed out after {timeout}s")
                time.sleep(0.1)
            out_b = proc.stdout.read() if proc.stdout else b""
            err_b = proc.stderr.read() if proc.stderr else b""
            rc = proc.returncode or 0

        if rc != 0:
            err_txt = err_b.decode("utf-8", errors="replace").strip()
            raise RuntimeError(err_txt or f"curl failed with exit code {rc}")
        txt = out_b.decode("utf-8", errors="replace")
        body_txt, _, code_str = txt.rpartition("\n")
        status_code = int(code_str.strip()) if code_str.strip().isdigit() else 200
        return status_code, body_txt
    finally:
        if hdr_cfg is not None:
            try:
                hdr_cfg.unlink(missing_ok=True)
            except OSError:
                pass


def _http_json_request(
    url: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    cancel_event=None,
) -> tuple[int, str]:
    """Perform an HTTP/HTTPS JSON GET or POST with automatic AV-safe curl.exe fallback on WinError 10054."""
    import urllib.error
    import urllib.request

    hdrs = dict(headers or {})
    body_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body_bytes, headers=hdrs, method="POST" if body_bytes is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Cancelled by user.")
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as ex:
        raw_err = ""
        try:
            raw_err = ex.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        return int(ex.code), raw_err
    except Exception as ex:
        if _should_curl_fallback(ex) and _find_system_curl_bin():
            return _curl_json_request(url, body_bytes=body_bytes, headers=hdrs, timeout=timeout, cancel_event=cancel_event)
        raise


def _probe_openai_inference(
    base_url: str, model: str, api_key: str = "", timeout: float = 12.0,
) -> tuple[bool, str]:
    """Minimal 1-token /chat/completions probe to confirm model loads & runs cleanly."""
    url = base_url.rstrip("/") + "/chat/completions"
    req_body = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply OK"}],
        "max_tokens": 1,
        "temperature": 0,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        code, raw = _http_json_request(url, payload=req_body, headers=headers, timeout=timeout)
        if 200 <= code < 300:
            try:
                j2 = json.loads(raw) if raw.strip() else {}
            except Exception:
                j2 = {}
            if isinstance(j2, dict) and j2.get("error"):
                e2 = j2["error"]
                em = (e2.get("message") if isinstance(e2, dict) else str(e2 or "")) or "Server returned error payload"
                return False, re.sub(r"\s+", " ", em).strip()[:180]
            return True, f"HTTP {code}"
        msg = raw.strip()
        if msg:
            try:
                j = json.loads(msg)
                err = j.get("error")
                msg = (err.get("message") if isinstance(err, dict) else str(err or "")) or msg
            except Exception:
                pass
        msg = re.sub(r"\s+", " ", msg).strip()
        return False, (f"HTTP {code}: {msg[:180]}" if msg else f"HTTP {code}")
    except Exception as ex:
        return False, str(ex)[:180]


_LIVE_INFERENCE_CACHE: dict[tuple[int, str, str], tuple[bool, str, float]] = {}
_MODEL_LOAD_MEM_RE = re.compile(
    r"(?i)(?:failed to load model|model will not load|unable to load model|out of memory|not enough memory|"
    r"insufficient memory|cuda.*oom|vulkan.*out of|vk::outofdevicememory|ggml_backend.*alloc|cannot allocate|"
    r"too large|model failed to load|error loading model|bad_alloc|http 500.*load)"
)


def invalidate_slot_inference_cache(slot_num: int | None = None) -> None:
    """Clear cached 1-token inference verification for a slot (or all slots) after restart/model change/error."""
    if slot_num is None:
        _LIVE_INFERENCE_CACHE.clear()
        return
    sn = int(slot_num)
    for k in [k for k in _LIVE_INFERENCE_CACHE if k[0] == sn]:
        _LIVE_INFERENCE_CACHE.pop(k, None)


_TIMEOUT_LOAD_RE = re.compile(
    r"(?i)(?:timed?\s*out|read\s+operation\s+timed\s+out|still\s+loading|warming\s+up|loading\s+model)"
)
_HARD_OOM_RE = re.compile(
    r"(?i)(?:out of memory|not enough memory|insufficient memory|cuda.*oom|vulkan.*out of|"
    r"vk::outofdevicememory|ggml_backend.*alloc|cannot allocate|bad_alloc|too large)"
)


def is_model_load_memory_error(msg: str) -> bool:
    """Return True when an error indicates a genuine model load / memory failure (never a slow-load timeout)."""
    text = str(msg or "").strip()
    if not text:
        return False
    if _TIMEOUT_LOAD_RE.search(text) and not _HARD_OOM_RE.search(text):
        return False
    return bool(_MODEL_LOAD_MEM_RE.search(text))


def _probe_gemini_live(model: str, api_key: str, timeout: float = 10.0) -> tuple[bool, str]:
    """Verify Gemini model reachability via hidden node.exe TLS (with stdin=DEVNULL & AV-safe curl.exe fallback)."""
    if not api_key:
        return False, "Missing Gemini API key"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
    node = ""
    try:
        cand_node = _hp.resolve_software_path(IDE_ROOT, r"NodeJS\node.exe")
        if cand_node.is_file():
            node = str(cand_node)
    except Exception:
        pass
    if not node:
        node = shutil.which("node") or ""
    if node:
        env = _hp.clean_subprocess_env()
        env["HUB_G_URL"] = url
        env["HUB_G_KEY"] = api_key
        script = (
            "fetch(process.env.HUB_G_URL + '?key=' + encodeURIComponent(process.env.HUB_G_KEY))"
            ".then(async r => { const t = await r.text(); if (!r.ok) { console.error('HTTP ' + r.status + ': ' + t.slice(0,180)); process.exit(2); } console.log('OK'); })"
            ".catch(e => { console.error(String(e)); process.exit(3); });"
        )
        try:
            with _hp.isolated_child_dll_dir():
                res = subprocess.run(
                    [node, "-e", script], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=timeout, env=env, creationflags=_NO_WIN,
                )
            return (res.returncode == 0), ("Gemini online" if res.returncode == 0 else (res.stderr or res.stdout or f"exit {res.returncode}").strip()[:180])
        except OSError:
            pass
        except Exception as ex:
            return False, str(ex)[:180]
    try:
        code, raw = _curl_json_request(url, body_bytes=None, headers={"x-goog-api-key": api_key, "Accept": "application/json"}, timeout=timeout)
        if 200 <= code < 300:
            return True, "Gemini online"
        return False, f"HTTP {code}: {raw.strip()[:160]}" if raw.strip() else f"HTTP {code}"
    except Exception as ex:
        return False, str(ex)[:180]


CLINE_MIN_CONTEXT_TOKENS = 24576
CLINE_COMPACT_MIN_CONTEXT_TOKENS = 6144
_LIVE_CTX_CACHE: dict[int, int] = {}


def estimate_request_context_tokens(prompt: str, is_cline: bool = True, history_chars: int = 0) -> int:
    """Estimate realistic context tokens needed for a request so 8k Local LLM 1 handles short prompts via compact -s."""
    prompt_toks = max(1, len((prompt or "").strip()) // 3)
    hist_toks = min(max(0, int(history_chars or 0)), 6000) // 3
    if is_cline:
        # Compact -s Cline uses ~3,331-3,800 base tokens + prompt + reply headroom (~5,000 total for 'Hi' -> fits 8,192!)
        return 3800 + prompt_toks + hist_toks + 1200
    return 512 + prompt_toks + min(hist_toks, 1500) + 512
_CTX_OVERFLOW_RE = re.compile(
    r"request\s*\(\s*(\d+)\s*tokens?\s*\)\s*exceeds\s+the\s+available\s+context\s+size\s*\(\s*(\d+)\s*tokens?\s*\)",
    re.I,
)
_CTX_MAX_LEN_RE = re.compile(
    r"maximum\s+context\s+length\s+is\s+(\d+)\s*tokens?.*?(?:requested|resulted\s+in)\s+(\d+)\s*tokens?",
    re.I | re.S,
)


def set_live_slot_context(slot_num: int, ctx_tokens: int) -> None:
    """Update cached live server context window for a slot (e.g., after managed LocalLLM auto-expansion)."""
    if int(slot_num or 0) > 0 and int(ctx_tokens or 0) > 0:
        _LIVE_CTX_CACHE[int(slot_num)] = int(ctx_tokens)


def get_live_slot_context(slot_num: int) -> int:
    """Return the most recently detected live server context window for a slot (0 if unknown)."""
    return int(_LIVE_CTX_CACHE.get(int(slot_num), 0) or 0)


def resolve_cline_invocation(agent_bin: str) -> list[str]:
    """Resolve Windows npm cline.cmd shim directly to [node.exe, .../node_modules/cline/bin/cline]."""
    raw = (agent_bin or "").strip()
    if not raw:
        return []
    p = Path(raw)
    if sb.IS_WINDOWS and p.suffix.lower() in (".cmd", ".bat"):
        candidates = [
            p.parent / "node_modules" / "cline" / "bin" / "cline",
            p.parent / "node_modules" / "cline" / "bin" / "cline.js",
        ]
        if p.is_file():
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'"%dp0%[\\/]+([^"\r\n]+cline[^"\r\n]*)"', txt, re.I)
                if m:
                    rel = m.group(1).replace("\\", os.sep).replace("/", os.sep).lstrip(os.sep)
                    candidates.insert(0, p.parent / rel)
            except OSError:
                pass
        entry = next((c for c in candidates if c.is_file()), None)
        if entry is not None:
            sib_node = p.parent / "node.exe"
            port_node = _hp.find_portable_node(IDE_ROOT)
            node_exe = str(sib_node) if sib_node.is_file() else (port_node or shutil.which("node") or "")
            if node_exe:
                return [node_exe, str(entry)]
    return [raw]


def estimate_session_tokens(messages_path: str) -> int:
    """Conservatively estimate prompt tokens in a Cline .messages.json file (~1 token per 3 bytes)."""
    p = Path(messages_path) if messages_path else None
    if not p or not p.is_file():
        return 0
    try:
        sz = p.stat().st_size
    except OSError:
        return 0
    return max(1, sz // 3) if sz > 0 else 0


def should_reset_oversized_session(
    messages_path: str,
    effective_ctx: int,
    ratio: float = 0.70,
) -> tuple[bool, int]:
    """Return (True, est_tokens) when an existing Cline session would overflow the active model context."""
    est = estimate_session_tokens(messages_path)
    if effective_ctx > 0 and est > int(effective_ctx * ratio):
        return True, est
    return False, est


def parse_context_overflow_error(raw: str) -> tuple[int, int] | None:
    """Extract (requested_tokens, available_tokens) from context-window overflow errors, or None."""
    text = (raw or "").strip()
    if not text:
        return None
    m = _CTX_OVERFLOW_RE.search(text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m2 = _CTX_MAX_LEN_RE.search(text)
    if m2:
        return int(m2.group(2)), int(m2.group(1))
    low = text.lower()
    if any(k in low for k in (
        "exceeds the available context size",
        "context_length_exceeded",
        "maximum context length",
        "context window exceeded",
        "prompt is too long",
    )):
        return (0, 0)
    return None


def _jan_local_context_window(model: str = "") -> int:
    """Best-effort read of Jan's configured per-model llama.cpp ctx_len on localhost:1337."""
    jan_data = Path.home() / "AppData" / "Roaming" / "Jan" / "data"
    if not jan_data.is_dir():
        return 0
    # 1. Jan's primary per-model settings live in Jan/data/settings.json -> model-provider JSON
    main_cfg = jan_data / "settings.json"
    if main_cfg.is_file():
        try:
            doc = json.loads(main_cfg.read_text(encoding="utf-8", errors="ignore"))
            raw_mp = doc.get("model-provider") if isinstance(doc, dict) else None
            mp = json.loads(raw_mp) if isinstance(raw_mp, str) else (raw_mp if isinstance(raw_mp, dict) else {})
            want = (model or "").strip().lower()
            for prov in ((mp.get("state") or {}).get("providers") or []):
                if not isinstance(prov, dict) or str(prov.get("provider") or "").lower() != "llamacpp":
                    continue
                for m in (prov.get("models") or []):
                    if not isinstance(m, dict):
                        continue
                    ids = {str(m.get("id") or "").lower(), str(m.get("model") or "").lower()}
                    if want and want not in ids:
                        continue
                    st = m.get("settings") or {}
                    cl = st.get("ctx_len") or st.get("n_ctx") or {}
                    cp = cl.get("controller_props") or cl.get("controllerProps") or {}
                    val = cp.get("value") if isinstance(cp, dict) else cl.get("value")
                    if str(val).strip().isdigit() and int(val) > 0:
                        return int(val)
        except Exception:
            pass
    # 2. Fallback to model.yml ctx_size
    jan_root = jan_data / "llamacpp"
    if model and jan_root.is_dir():
        m_yml = jan_root / "models" / model / "model.yml"
        if m_yml.is_file():
            try:
                m = re.search(r"^\s*ctx_size\s*:\s*(\d+)", m_yml.read_text(encoding="utf-8", errors="ignore"), re.M)
                if m and int(m.group(1)) > 0:
                    return int(m.group(1))
            except OSError:
                pass
    return 0


def is_ollama_slot(slot: dict | None) -> bool:
    """Return True if slot targets an Ollama server (provider='ollama', port 11434, or 'ollama' in URL/name)."""
    if not isinstance(slot, dict):
        return False
    prov = str(slot.get("provider") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip().lower()
    name = str(slot.get("name") or "").strip().lower()
    if prov == "ollama" or "ollama" in url or "ollama" in name:
        return True
    if url:
        try:
            parsed = urllib.parse.urlparse(url)
            if parsed.port == 11434:
                return True
        except Exception:
            pass
    return False


def get_ollama_model_ctx_meta(base_url: str, model: str = "", timeout: float = 1.5) -> tuple[int, int]:
    """Query an Ollama server for (live_context_length from /api/ps, max_context_length from /api/show)."""
    url = (base_url or "").strip()
    if not url:
        return 0, 0
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return 0, 0
    origin = f"{parsed.scheme or 'http'}://{host}:{port}"
    want = (model or "").strip().lower()
    live_ctx, max_ctx = 0, 0
    try:
        code, raw = _http_json_request(f"{origin}/api/ps", headers={"Accept": "application/json"}, timeout=timeout)
        doc = json.loads(raw) if (200 <= code < 300 and raw.strip()) else None
        models = doc.get("models") if isinstance(doc, dict) else None
        if isinstance(models, list) and models:
            for m in models:
                if not isinstance(m, dict):
                    continue
                names = {str(m.get("name") or "").lower(), str(m.get("model") or "").lower()}
                if want and want in names and int(m.get("context_length") or 0) > 0:
                    live_ctx = int(m["context_length"])
                    break
            if live_ctx <= 0 and isinstance(models[0], dict):
                live_ctx = int(models[0].get("context_length") or 0)
    except Exception:
        pass
    if model:
        try:
            code_s, raw_s = _http_json_request(
                f"{origin}/api/show",
                payload={"name": model},
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=timeout,
            )
            sdoc = json.loads(raw_s) if (200 <= code_s < 300 and raw_s.strip()) else None
            if isinstance(sdoc, dict):
                minfo = sdoc.get("model_info")
                if isinstance(minfo, dict):
                    for k, v in minfo.items():
                        if str(k).lower().endswith(".context_length") and int(v or 0) > 0:
                            max_ctx = int(v)
                            break
        except Exception:
            pass
    return live_ctx, max_ctx


def _model_id_matches(candidate: str, want: str) -> bool:
    """Case-insensitive model ID match tolerating Ollama ':latest' or GGUF path prefix."""
    c, w = (candidate or "").strip().lower(), (want or "").strip().lower()
    if not c or not w:
        return False
    if c == w:
        return True
    cb = c[:-7] if c.endswith(":latest") else c
    wb = w[:-7] if w.endswith(":latest") else w
    return cb == wb or c.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] == w.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _probe_llama_health_loading(origin: str, hdrs: dict[str, str], timeout: float) -> bool:
    try:
        ch, rh = _http_json_request(f"{origin}/health", headers=hdrs, timeout=min(timeout, 0.8))
        return ch == 503 and "loading" in (rh or "").lower()
    except Exception:
        return False


def _probe_ollama_load_state(origin: str, want: str, hdrs: dict[str, str], timeout: float) -> dict[str, Any]:
    try:
        c_ps, r_ps = _http_json_request(f"{origin}/api/ps", headers=hdrs, timeout=timeout)
        if not (200 <= c_ps < 300 and r_ps.strip()):
            return {"online": False, "available": False, "state": "unknown", "backend": "ollama"}
        for m in (json.loads(r_ps).get("models") or []):
            if isinstance(m, dict) and (_model_id_matches(str(m.get("name") or ""), want) or _model_id_matches(str(m.get("model") or ""), want)):
                return {"online": True, "available": True, "state": "loaded", "backend": "ollama"}
        c_t, r_t = _http_json_request(f"{origin}/api/tags", headers=hdrs, timeout=timeout)
        if 200 <= c_t < 300 and r_t.strip():
            for m in (json.loads(r_t).get("models") or []):
                if isinstance(m, dict) and (_model_id_matches(str(m.get("name") or ""), want) or _model_id_matches(str(m.get("model") or ""), want)):
                    return {"online": True, "available": True, "state": "unloaded", "backend": "ollama"}
        return {"online": True, "available": False, "state": "unknown", "backend": "ollama"}
    except Exception:
        return {"online": False, "available": False, "state": "unknown", "backend": "ollama"}


def get_running_models_on_server(
    slot: dict | None, *, api_key: str = "", timeout: float = 2.0,
) -> dict[str, Any]:
    """Pure read-only query returning currently running/loaded and loading model IDs on an LLM server (never loads/changes models)."""
    out: dict[str, Any] = {"online": False, "running": [], "loading": [], "all_models": [], "backend": "openai"}
    if not isinstance(slot, dict):
        return out
    url = str(slot.get("base_url") or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(url) if url else None
    host = (parsed.hostname or "") if parsed else ""
    if not host or parsed is None:
        return out
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    origin = f"{parsed.scheme or 'http'}://{host}:{port}"
    hdrs: dict[str, str] = {"Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        hdrs["Authorization"] = f"Bearer {api_key}"

    if is_ollama_slot(slot):
        out["backend"] = "ollama"
        try:
            c_ps, r_ps = _http_json_request(f"{origin}/api/ps", headers=hdrs, timeout=timeout)
            if 200 <= c_ps < 300 and r_ps.strip():
                out["online"] = True
                for m in (json.loads(r_ps).get("models") or []):
                    nm = str((m or {}).get("name") or (m or {}).get("model") or "").strip()
                    if nm and nm not in out["running"]:
                        out["running"].append(nm)
        except Exception:
            pass
        try:
            c_t, r_t = _http_json_request(f"{origin}/api/tags", headers=hdrs, timeout=timeout)
            if 200 <= c_t < 300 and r_t.strip():
                out["online"] = True
                for m in (json.loads(r_t).get("models") or []):
                    nm = str((m or {}).get("name") or (m or {}).get("model") or "").strip()
                    if nm and nm not in out["all_models"]:
                        out["all_models"].append(nm)
        except Exception:
            pass
        return out

    if port == 1234 or "lm studio" in str(slot.get("name") or "").lower():
        try:
            c0, r0 = _http_json_request(f"{origin}/api/v0/models", headers=hdrs, timeout=min(timeout, 2.0))
            if 200 <= c0 < 300 and r0.strip():
                out["online"] = True
                out["backend"] = "lmstudio"
                for m0 in (json.loads(r0).get("data") or []):
                    if not isinstance(m0, dict):
                        continue
                    mid = str(m0.get("id") or "").strip()
                    st0 = str(m0.get("state") or "").strip().lower()
                    if mid:
                        if mid not in out["all_models"]:
                            out["all_models"].append(mid)
                        if st0 == "loaded" and mid not in out["running"]:
                            out["running"].append(mid)
                        elif st0 == "loading" and mid not in out["loading"]:
                            out["loading"].append(mid)
                return out
        except Exception:
            pass

    models_url = url if url.endswith("/models") else f"{url}/models"
    try:
        c_m, r_m = _http_json_request(models_url, headers=hdrs, timeout=timeout)
        if 200 <= c_m < 300 and r_m.strip():
            out["online"] = True
            doc_m = json.loads(r_m)
            items = doc_m.get("data") if isinstance(doc_m, dict) else (doc_m if isinstance(doc_m, list) else [])
            has_explicit_status = False
            for item in (items if isinstance(items, list) else []):
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("id") or item.get("name") or "").strip()
                if not mid:
                    continue
                if mid not in out["all_models"]:
                    out["all_models"].append(mid)
                sv = str(((item.get("status") or {}).get("value") if isinstance(item.get("status"), dict) else "") or "").strip().lower()
                st_raw = str(item.get("state") or "").strip().lower()
                if sv in ("loaded", "loading", "unloaded"):
                    has_explicit_status = True
                    out["backend"] = "llama-server"
                    if sv == "loaded" and mid not in out["running"]:
                        out["running"].append(mid)
                    elif sv == "loading" and mid not in out["loading"]:
                        out["loading"].append(mid)
                elif st_raw in ("loaded", "loading", "unloaded", "not-loaded"):
                    has_explicit_status = True
                    out["backend"] = "lmstudio"
                    if st_raw == "loaded" and mid not in out["running"]:
                        out["running"].append(mid)
                    elif st_raw == "loading" and mid not in out["loading"]:
                        out["loading"].append(mid)
            if not has_explicit_status:
                if _probe_llama_health_loading(origin, hdrs, min(timeout, 1.5)):
                    out["loading"] = list(out["all_models"])
                else:
                    out["running"] = list(out["all_models"])
            return out
        if c_m == 503 and "loading" in (r_m or "").lower():
            out["online"] = True
            out["backend"] = "llama-server"
            want_m = str(slot.get("model") or "").strip()
            out["loading"] = [want_m] if want_m else ["model"]
            return out
    except Exception:
        pass
    if _probe_llama_health_loading(origin, hdrs, min(timeout, 1.5)):
        out["online"] = True
        out["backend"] = "llama-server"
        want_m = str(slot.get("model") or "").strip()
        out["loading"] = [want_m] if want_m else ["model"]
    return out


def get_model_load_state(
    slot: dict | None, model: str = "", *, api_key: str = "", timeout: float = 1.5,
) -> dict[str, Any]:
    """Return {online, available, state ('loaded'|'loading'|'unloaded'|'unknown'), backend}."""
    if not isinstance(slot, dict):
        return {"online": False, "available": False, "state": "unknown", "backend": "unknown"}
    tier, prov = str(slot.get("tier") or "Local").strip(), str(slot.get("provider") or "openai").strip().lower()
    if tier == "Cloud" or prov in ("gemini", "anthropic"):
        return {"online": True, "available": True, "state": "loaded", "backend": "cloud"}
    url = str(slot.get("base_url") or "").strip().rstrip("/")
    want = (model or str(slot.get("model") or "")).strip()
    parsed = urllib.parse.urlparse(url) if url else None
    host = (parsed.hostname or "") if parsed else ""
    if not host or parsed is None:
        return {"online": False, "available": False, "state": "unknown", "backend": "openai"}
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    origin = f"{parsed.scheme or 'http'}://{host}:{port}"
    hdrs: dict[str, str] = {"Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        hdrs["Authorization"] = f"Bearer {api_key}"
    if is_ollama_slot(slot):
        return _probe_ollama_load_state(origin, want, hdrs, timeout)

    models_url = url if url.endswith("/models") else f"{url}/models"
    try:
        c_m, r_m = _http_json_request(models_url, headers=hdrs, timeout=timeout)
        if 200 <= c_m < 300 and r_m.strip():
            doc_m = json.loads(r_m)
            items = doc_m.get("data") if isinstance(doc_m, dict) else (doc_m if isinstance(doc_m, list) else [])
            for item in (items if isinstance(items, list) else []):
                if not isinstance(item, dict) or not _model_id_matches(str(item.get("id") or item.get("name") or ""), want):
                    continue
                sv = str(((item.get("status") or {}).get("value") if isinstance(item.get("status"), dict) else "") or "").strip().lower()
                if sv in ("loaded", "loading", "unloaded"):
                    return {"online": True, "available": True, "state": sv, "backend": "llama-server"}
                st_raw = str(item.get("state") or "").strip().lower()
                if st_raw in ("loaded", "loading", "unloaded", "not-loaded"):
                    return {"online": True, "available": True, "state": ("unloaded" if st_raw == "not-loaded" else st_raw), "backend": "lmstudio"}
                if port == 1234 or "lm studio" in str(slot.get("name") or "").lower():
                    try:
                        c0, r0 = _http_json_request(f"{origin}/api/v0/models", headers=hdrs, timeout=min(timeout, 1.0))
                        if 200 <= c0 < 300 and r0.strip():
                            for m0 in (json.loads(r0).get("data") or []):
                                if isinstance(m0, dict) and _model_id_matches(str(m0.get("id") or ""), want):
                                    s0 = str(m0.get("state") or "").strip().lower()
                                    if s0 in ("loaded", "loading", "unloaded", "not-loaded"):
                                        return {"online": True, "available": True, "state": ("unloaded" if s0 == "not-loaded" else s0), "backend": "lmstudio"}
                    except Exception:
                        pass
                if _probe_llama_health_loading(origin, hdrs, timeout):
                    return {"online": True, "available": True, "state": "loading", "backend": "llama-server"}
                return {"online": True, "available": True, "state": "unknown", "backend": "openai"}
            return {"online": True, "available": False, "state": "unknown", "backend": "openai"}
        if c_m == 503 and "loading" in (r_m or "").lower():
            return {"online": True, "available": True, "state": "loading", "backend": "llama-server"}
    except Exception:
        pass
    if _probe_llama_health_loading(origin, hdrs, timeout):
        return {"online": True, "available": True, "state": "loading", "backend": "llama-server"}
    return {"online": False, "available": False, "state": "unknown", "backend": "openai"}


def detect_server_context_window(base_url: str, model: str = "", timeout: float = 1.2) -> int:
    """Detect live context length exposed by Ollama (/api/ps), llama.cpp (/props), or local Jan."""
    url = (base_url or "").strip()
    if not url:
        return 0
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return 0
    origin = f"{parsed.scheme or 'http'}://{host}:{port}"

    if port == 11434 or "ollama" in url.lower():
        live_o, _max_o = get_ollama_model_ctx_meta(url, model, timeout=timeout)
        if live_o > 0:
            return live_o

    try:
        code, raw = _http_json_request(f"{origin}/props", headers={"Accept": "application/json"}, timeout=timeout)
        doc = json.loads(raw) if (200 <= code < 300 and raw.strip()) else None
        if isinstance(doc, dict):
            dgs = doc.get("default_generation_settings") or {}
            n_ctx = int(dgs.get("n_ctx") or doc.get("n_ctx") or 0)
            if n_ctx > 0:
                return n_ctx
    except Exception:
        pass

    if host in ("127.0.0.1", "localhost", "::1"):
        try:
            import llm as pllm
            live_m, _tr = pllm.get_running_model_ctx_meta(port, model_id=model, timeout=timeout)
            if live_m > 0:
                return live_m
        except Exception:
            pass

    if host in ("127.0.0.1", "localhost") and port == 1337:
        return _jan_local_context_window(model)
    return 0


def probe_llm_slot(
    slot: dict,
    web_search_on: bool,
    data_dir: Path | None = None,
    vault_path: Path | None = None,
    deep_check: bool = False,
    verify_inference: bool = True,
) -> tuple[str, str]:
    """Probe an LLM slot: (1) Server+Model online (Red if not), (2) Web Search matches toggle (Amber if wrong), (3) Green if all OK."""
    prov = (slot.get("provider") or "").strip().lower()
    model = (slot.get("model") or "").strip()
    base_url = (slot.get("base_url") or "").strip()
    tier = (slot.get("tier") or "Local").strip()
    slot_num = int(slot.get("slot") or 0)
    enabled = bool(slot.get("enabled", 1))
    is_local = (prov != "gemini") and (tier in ("Local", "LAN") or bool(_LOCAL_URL_RE.match(base_url)))
    if not enabled:
        # Check server reachability AND model availability so offline / model-missing slots show Red/Amber Offline
        if prov == "gemini":
            chost, cport = _cloud_host_port("gemini", base_url)
            if not sb._test_tcp(chost, cport, timeout=1.0):
                return "red", "Offline: Google Gemini unreachable (no internet connection)"
            prof = get_saved_llm_profiles(data_dir)
            key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or "")) or _cline_saved_api_key(prov, data_dir=data_dir)
            if not model:
                return "amber", "Model unavailable: no model configured"
            if not (key or prof.get("has_gemini_key")):
                return "amber", "Model unavailable: missing Gemini API key"
        elif is_local:
            if not base_url:
                return "red", "Offline: Base URL blank"
            parsed = urllib.parse.urlparse(base_url)
            host = parsed.hostname or ""
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if not host or not sb._test_tcp(host, port, timeout=2.0):
                return "red", f"Offline: {_server_friendly_name(host or '127.0.0.1', port)} unreachable"
            if not model:
                return "amber", "Model unavailable: no model configured"
            key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or ""))
            load_st_dis = get_model_load_state(slot, model, api_key=key, timeout=1.5)
            if str((load_st_dis or {}).get("state") or "").strip().lower() == "loading":
                return "amber", "Loading model..."
            if not is_slot_model_changeable(slot)[0]:
                rm_dis = get_running_models_on_server(slot, api_key=key, timeout=2.0)
                if rm_dis.get("loading") and not any(_model_id_matches(m, model) for m in (rm_dis.get("running") or [])):
                    return "amber", f"Loading model ({', '.join(rm_dis['loading'][:2])})..."
                run_dis = list(rm_dis.get("running") or [])
                if not any(_model_id_matches(m, model) for m in run_dis):
                    if run_dis:
                        return "amber", f"LAN running: {', '.join(run_dis)} (configured: {model})"
                    if rm_dis.get("online"):
                        return "amber", f"No model currently running on LAN server (configured: {model})"
                    return "amber", "Loading model..."
            else:
                try:
                    models = fetch_openai_models(base_url, key, timeout=2.0)
                    if not models or not any(_model_id_matches(m, model) for m in models):
                        return "amber", f"Model unavailable: '{model}' not loaded on server"
                except Exception:
                    if sb._test_tcp(host, port, timeout=1.0):
                        return "amber", "Loading model..."
                    return "amber", f"Model unavailable: could not verify '{model}' on server"
        elif base_url:
            parsed = urllib.parse.urlparse(base_url)
            host = parsed.hostname or ""
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if host and not sb._test_tcp(host, port, timeout=1.0):
                return "red", f"Offline: {_server_friendly_name(host, port)} unreachable"
            if not model:
                return "amber", "Model unavailable: no model configured"
        return "gray", "Disabled"
    if not prov:
        return "red", "Offline: Provider not configured"

    live_ctx = 0
    if is_local:
        if not base_url:
            return "red", "Offline: Base URL blank — configure on LLMs tab"
        parsed = urllib.parse.urlparse(base_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not sb._test_tcp(host, port, timeout=2.0):
            return "red", f"Offline: {_server_friendly_name(host, port)} unreachable"
        if not model:
            return "amber", "Model unavailable: set Model ID on LLMs tab"
        key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or ""))
        is_lan_locked = not is_slot_model_changeable(slot)[0]

        # Check live load / running state FIRST so actively loading servers NEVER report Offline/unavailable,
        # and LAN servers NEVER receive a /chat/completions probe that would swap their running model!
        load_st = get_model_load_state(slot, model, api_key=key, timeout=2.0)
        if str((load_st or {}).get("state") or "").strip().lower() == "loading":
            return "amber", "Loading model..."

        if is_lan_locked:
            rm = get_running_models_on_server(slot, api_key=key, timeout=2.5)
            if rm.get("loading") and not any(_model_id_matches(m, model) for m in (rm.get("running") or [])):
                return "amber", f"Loading model ({', '.join(rm['loading'][:2])})..."
            running_lan = list(rm.get("running") or [])
            if not any(_model_id_matches(m, model) for m in running_lan):
                if running_lan:
                    return "amber", f"LAN running: {', '.join(running_lan)} (configured: {model})"
                if rm.get("online"):
                    return "amber", f"No model currently running on LAN server (configured: {model})"
                return "amber", "Loading model..."
        else:
            try:
                models = fetch_openai_models(base_url, key, timeout=2.5)
                if not models or not any(_model_id_matches(m, model) for m in models):
                    load_st2 = get_model_load_state(slot, model, api_key=key, timeout=1.5)
                    if str((load_st2 or {}).get("state") or "").strip().lower() == "loading":
                        return "amber", "Loading model..."
                    return "amber", f"Model unavailable: '{model}' not loaded on server"
            except Exception:
                load_st2 = get_model_load_state(slot, model, api_key=key, timeout=1.5)
                if str((load_st2 or {}).get("state") or "").strip().lower() == "loading":
                    return "amber", "Loading model..."
                if sb._test_tcp(host, port, timeout=1.0):
                    return "amber", "Loading model..."
                return "amber", f"Model unavailable: could not verify '{model}' on server"

        live_ctx = detect_server_context_window(base_url, model, timeout=1.0)
        cfg_ctx = int(slot.get("context_window") or 0)
        eff_live_ctx = min(live_ctx, cfg_ctx) if (live_ctx > 0 and cfg_ctx > 0) else live_ctx
        if slot_num:
            if eff_live_ctx > 0:
                _LIVE_CTX_CACHE[slot_num] = eff_live_ctx
            else:
                _LIVE_CTX_CACHE.pop(slot_num, None)
        cache_k = (int(slot_num or 0), base_url.rstrip("/").lower(), model.lower())
        cached = _LIVE_INFERENCE_CACHE.get(cache_k)
        now_t = time.monotonic()
        need_inf = bool(deep_check) or (
            bool(verify_inference) and (
                cached is None
                or (not cached[0] and (now_t - cached[2]) > 20.0)
            )
        )
        if need_inf:
            ok_inf, inf_msg = _probe_openai_inference(base_url, model, key, timeout=(180.0 if is_local else 15.0))
            if not ok_inf and _TIMEOUT_LOAD_RE.search(str(inf_msg or "")) and not _HARD_OOM_RE.search(str(inf_msg or "")):
                if sb._test_tcp(host, port, timeout=1.0):
                    return "amber", "Loading model (warming up)..."
            _LIVE_INFERENCE_CACHE[cache_k] = (ok_inf, inf_msg, now_t)
            if not ok_inf:
                return "red", f"Model failed to load: {inf_msg}"
        elif cached is not None and not cached[0]:
            return "red", f"Model failed to load: {cached[1]}"
    else:
        prof = get_saved_llm_profiles(data_dir)
        key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or "")) or _cline_saved_api_key(prov, data_dir=data_dir)
        if prov == "gemini":
            chost, cport = _cloud_host_port("gemini", base_url)
            if not sb._test_tcp(chost, cport, timeout=1.5):
                return "red", "Offline: Google Gemini unreachable (no internet connection)"
            if not model:
                return "amber", "Model unavailable: set Gemini Model ID on LLMs tab"
            if not (key or prof.get("has_gemini_key")):
                return "amber", "Model unavailable: missing Gemini API key — enter on LLMs tab"
            cache_k = (int(slot_num or 0), "gemini", model.lower())
            cached = _LIVE_INFERENCE_CACHE.get(cache_k)
            now_t = time.monotonic()
            need_g = bool(deep_check) or (bool(verify_inference) and bool(key) and (cached is None or (not cached[0] and (now_t - cached[2]) > 20.0)))
            if need_g and key:
                ok_g, g_msg = _probe_gemini_live(model, key, timeout=10.0)
                _LIVE_INFERENCE_CACHE[cache_k] = (ok_g, g_msg, now_t)
                if not ok_g:
                    return "red", f"Gemini check failed: {g_msg}"
            elif cached is not None and not cached[0]:
                return "red", f"Gemini check failed: {cached[1]}"
        else:
            if not base_url:
                return "red", "Offline: Cloud Base URL blank — configure on LLMs tab"
            chost, cport = _cloud_host_port(prov, base_url)
            if not chost or not sb._test_tcp(chost, cport, timeout=1.5):
                return "red", f"Offline: Cloud server ({chost or base_url}) unreachable (no internet connection)"
            if not model:
                return "amber", "Model unavailable: set Cloud Model ID on LLMs tab"
            if not (key or prof.get("has_openai_key")):
                return "amber", "Model unavailable: missing Cloud API key — enter on LLMs tab"
            cache_k = (int(slot_num or 0), base_url.rstrip("/").lower(), model.lower())
            cached = _LIVE_INFERENCE_CACHE.get(cache_k)
            now_t = time.monotonic()
            need_c = bool(deep_check) or (bool(verify_inference) and (cached is None or (not cached[0] and (now_t - cached[2]) > 20.0)))
            if need_c:
                ok_inf, inf_msg = _probe_openai_inference(base_url, model, key, timeout=12.0)
                _LIVE_INFERENCE_CACHE[cache_k] = (ok_inf, inf_msg, now_t)
                if not ok_inf:
                    return "red", f"Cloud inference failed: {inf_msg}"
            elif cached is not None and not cached[0]:
                return "red", f"Cloud inference failed: {cached[1]}"
        if slot_num and int(slot.get("context_window") or 0) > 0:
            _LIVE_CTX_CACHE[slot_num] = int(slot["context_window"])

    actual_web = get_web_search_enabled(data_dir)
    if bool(web_search_on) and not actual_web:
        return "amber", "Online, but Web Search is ON while search MCP is disabled"
    if (not bool(web_search_on)) and actual_web:
        return "amber", "Online, but Web Search is OFF while search MCP is still enabled"
    if bool(web_search_on):
        ws_ok, ws_msg = hws.probe_web_search_backend()
        if not ws_ok:
            return "amber", f"Online, but Web Search is ON while no search backend is reachable ({ws_msg})"
    if live_ctx and live_ctx < CLINE_MIN_CONTEXT_TOKENS:
        return (
            "green",
            f"Ready ({prov}/{model}; live ctx {live_ctx:,} — Direct Chat & compact Cline OK; "
            f"Web Search {'ON' if web_search_on else 'OFF'})",
        )
    return "green", f"Ready ({prov}/{model}; Web Search {'ON' if web_search_on else 'OFF'})"


def activate_llm_slot(
    slot: dict,
    data_dir: Path | None = None,
    vault_path: Path | None = None,
) -> dict:
    """Apply a configured LLM slot to Cline config using its DPAPI-stored API key."""
    slot_num = int(slot.get("slot") or 0)
    prov = (slot.get("provider") or "openai").strip().lower()
    model = (slot.get("model") or "").strip()
    base_url = (slot.get("base_url") or "").strip()
    key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or ""))
    return set_active_llm(
        prov, model, base_url, key,
        int(slot.get("context_window") or 32768),
        int(slot.get("max_tokens") or 16384),
        data_dir=data_dir,
    )


_SOFTWARE_LLM_DEFAULTS: dict[str, dict] = {
    "portable_llm": {
        "name": "Portable LLM (llama-server :11438)",
        "tier": "Local",
        "provider": "openai",
        "base_url": "http://127.0.0.1:11438/v1",
        "model": "",
        "context_window": 32768,
        "max_tokens": 8192,
    },
    "jan": {
        "name": "Local Workstation (Jan)",
        "tier": "Local",
        "provider": "openai",
        "base_url": "http://127.0.0.1:1337/v1",
        "model": "",
        "context_window": 32768,
        "max_tokens": 8192,
    },
    "anythingllm": {
        "name": "AnythingLLM Desktop (:3001)",
        "tier": "Local",
        "provider": "openai",
        "base_url": "http://127.0.0.1:3001/api/v1/openai",
        "model": "",
        "context_window": 32768,
        "max_tokens": 8192,
    },
}


def is_llm_server_active(
    server: dict,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    timeout: float = 2.0,
) -> tuple[bool, str]:
    """Check whether a Local/LAN/Cloud LLM server endpoint is currently active/reachable."""
    prov = (server.get("provider") or "openai").strip().lower()
    base_url = (server.get("base_url") or "").strip()
    sname = str(server.get("name") or "")
    snum = int(server.get("slot") or 0)
    if prov == "gemini":
        key = get_llm_slot_api_key(snum, "gemini", vault_path=vault_path, server_name=sname) or _cline_saved_api_key("gemini", data_dir=data_dir)
        if not key:
            return False, "No API key"
        try:
            with socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=timeout):
                return True, "Cloud API reachable"
        except OSError as ex:
            return False, f"Unreachable ({ex})"
    if not base_url:
        return False, "No Base URL"
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname or ""
    if not host:
        return False, "Invalid Base URL"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, f"Reachable ({host}:{port})"
    except OSError:
        return False, f"Offline ({host}:{port})"


def get_registered_server_api_key(
    server: dict,
    slot_num: int = 0,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
) -> str:
    """Return DPAPI-stored API key for an already-registered LLM server (never for unconfigured Cloud catalog presets)."""
    if server.get("source") == "cloud_catalog" and not server.get("registered"):
        return ""
    sname = str(server.get("name") or "").strip()
    prov = str(server.get("provider") or "openai").strip().lower()
    skey = _server_vault_key(sname)
    if skey:
        val = vault.get_api_key(skey, vault_path=vault_path)
        if val:
            return val
    src_slot = int(server.get("slot") or slot_num or 0)
    if src_slot:
        val = vault.get_api_key(_slot_vault_key(src_slot), vault_path=vault_path)
        if val:
            return val
    if prov == "gemini":
        return vault.get_api_key("gemini", vault_path=vault_path) or _cline_saved_api_key("gemini", data_dir=data_dir)
    return ""


_LOCAL_DISCOVERY_PORTS: tuple[tuple[int, str, str], ...] = (
    (11438, "/v1", "Portable LLM (llama-server :11438)"),
    (1337, "/v1", "Local Workstation (Jan)"),
    (3001, "/api/v1/openai", "AnythingLLM Desktop (:3001)"),
    (11434, "/v1", "Local Ollama (:11434)"),
    (1234, "/v1", "LM Studio (:1234)"),
    (8080, "/v1", "Local llama.cpp (:8080)"),
    (5000, "/v1", "Local OpenAI Server (:5000)"),
)

_LAN_DISCOVERY_PORTS: tuple[tuple[int, str, str], ...] = (
    (11434, "/v1", "Ollama"),
    (11438, "/v1", "llama-server"),
    (1234, "/v1", "LM Studio"),
    (1337, "/v1", "Jan"),
    (8088, "/v1", "llama-server"),
    (3001, "/api/v1/openai", "AnythingLLM"),
    (8000, "/v1", "vLLM"),
)


def _probe_http_llm_endpoint(
    host: str,
    port: int,
    path_prefix: str = "/v1",
    timeout: float = 0.55,
) -> tuple[bool, list[str], str]:
    """Verify host:port actually serves an OpenAI-compatible or Ollama LLM API (rejecting HTML web servers)."""
    import urllib.error
    import urllib.request

    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            pass
    except OSError:
        return False, [], ""

    urls = [f"http://{host}:{int(port)}{path_prefix.rstrip('/')}/models"]
    if int(port) == 11434:
        urls.append(f"http://{host}:{int(port)}/api/tags")

    for url in urls:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "AIDevOpsAgent/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=max(timeout, 0.8)) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                raw = resp.read(65536).decode("utf-8", errors="ignore").strip()
                if raw.lstrip().lower().startswith(("<!doctype", "<html")):
                    continue
                if "json" in ctype or raw.startswith(("{", "[")):
                    doc = json.loads(raw)
                    arr = doc if isinstance(doc, list) else (doc.get("data") or doc.get("models") or [])
                    if isinstance(arr, list) or (isinstance(doc, dict) and ("object" in doc or "models" in doc or "data" in doc)):
                        models = [
                            str((m.get("id") or m.get("name")) if isinstance(m, dict) else m).strip()
                            for m in (arr if isinstance(arr, list) else [])
                            if m
                        ]
                        models = [m for m in models if m]
                        return True, models, f"Active ({len(models)} model(s))"
        except urllib.error.HTTPError as ex:
            if ex.code in (401, 403):
                ctype = (ex.headers.get("Content-Type") or "").lower() if ex.headers else ""
                if "json" in ctype or int(port) in (1337, 3001, 11438, 8088, 1234, 11434):
                    return True, [], f"Active (API key required, HTTP {ex.code})"
        except Exception:
            continue
    return False, [], ""


def _local_ipv4_addrs() -> set[str]:
    ips = {"127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if info and info[4]:
                ips.add(str(info[4][0]))
    except Exception:
        pass
    return ips


def _discover_lan_arp_hosts(extra_hosts: list[str] | None = None, max_hosts: int = 32) -> list[str]:
    """Harvest active private-LAN IPv4 neighbors from OS ARP cache + remembered LAN hosts (fast, zero-admin)."""
    own_ips = _local_ipv4_addrs()
    found: list[str] = []
    seen: set[str] = set()

    def _add_ip(raw_ip: str) -> None:
        s = (raw_ip or "").strip()
        if not s or s in seen or s in own_ips:
            return
        try:
            addr = ipaddress.IPv4Address(s)
        except ValueError:
            return
        if not addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast:
            return
        if int(s.split(".")[-1]) in (0, 255):
            return
        seen.add(s)
        found.append(s)

    for h in (extra_hosts or []):
        _add_ip(h)
    try:
        res = subprocess.run(
            ["arp", "-a"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=2.0, creationflags=_NO_WIN,
        )
        for m in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", res.stdout or ""):
            _add_ip(m)
            if len(found) >= max_hosts:
                break
    except Exception:
        pass
    return found[:max_hosts]


def _friendly_lan_host(ip: str) -> str:
    try:
        host, _, _ = socket.gethostbyaddr(ip)
        short = host.split(".")[0].strip()
        if short and short.lower() != ip.lower():
            return short
    except Exception:
        pass
    return ip


def auto_discover_local_and_lan_llm_servers(
    portable_root: Path | None = None,
    db_path: Path | None = None,
    slots: list[dict] | None = None,
    scan_lan: bool = True,
    tcp_timeout: float = 0.30,
    arp_hosts_fn=None,
    endpoint_prober=None,
) -> list[dict]:
    """Auto-discover active LLM servers running on localhost and on local network (LAN) hosts."""
    import llm as pllm

    root = portable_root or IDE_ROOT
    prober = endpoint_prober or (lambda h, p, pfx: _probe_http_llm_endpoint(h, p, pfx, timeout=tcp_timeout))
    out: list[dict] = []

    local_ports = list(_LOCAL_DISCOVERY_PORTS)
    try:
        man = pllm.load_manifest(root)
        p_port = int(man.get("port") or pllm.DEFAULT_PORT)
        if not any(p == p_port for p, _, _ in local_ports):
            local_ports.insert(0, (p_port, "/v1", f"Portable LLM (llama-server :{p_port})"))
    except Exception:
        pass

    def _check_local(spec: tuple[int, str, str]) -> dict | None:
        port, pfx, label = spec
        ok, models, detail = prober("127.0.0.1", port, pfx)
        if not ok:
            return None
        return {
            "name": label, "tier": "Local", "provider": "openai",
            "base_url": f"http://127.0.0.1:{port}{pfx}", "model": models[0] if models else "",
            "context_window": 32768, "max_tokens": 8192,
            "source": "discovered_local", "registered": False, "active": True,
            "status_detail": detail or f"Discovered localhost:{port}",
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(_check_local, local_ports):
            if res:
                out.append(res)

    if not scan_lan:
        return out

    extra_ips: list[str] = []
    for rec in list(slots or []):
        u = str(rec.get("base_url") or "")
        h = (urllib.parse.urlparse(u).hostname or "").strip() if u else ""
        if h:
            extra_ips.append(h)
    try:
        for rec in db.list_llm_servers(db_path=db_path, active_only=False):
            u = str(rec.get("base_url") or "")
            h = (urllib.parse.urlparse(u).hostname or "").strip() if u else ""
            if h:
                extra_ips.append(h)
    except Exception:
        pass

    lan_ips = arp_hosts_fn() if arp_hosts_fn else _discover_lan_arp_hosts(extra_hosts=extra_ips)
    if not lan_ips:
        return out

    tasks = [(ip, port, pfx, kind) for ip in lan_ips for (port, pfx, kind) in _LAN_DISCOVERY_PORTS]

    def _check_lan(spec: tuple[str, int, str, str]) -> dict | None:
        ip, port, pfx, kind = spec
        ok, models, detail = prober(ip, port, pfx)
        if not ok:
            return None
        host_lbl = _friendly_lan_host(ip)
        return {
            "name": f"{host_lbl} ({kind} :{port})", "tier": "LAN", "provider": "openai",
            "base_url": f"http://{ip}:{port}{pfx}", "model": models[0] if models else "",
            "context_window": 32768, "max_tokens": 16384,
            "source": "discovered_lan", "registered": False, "active": True,
            "status_detail": detail or f"Discovered {ip}:{port}",
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(48, max(8, len(tasks)))) as ex:
        for res in ex.map(_check_lan, tasks):
            if res:
                out.append(res)
    return out


def discover_active_llm_servers(
    portable_root: Path | None = None,
    db_path: Path | None = None,
    slots: list[dict] | None = None,
    probe_live: bool = True,
    software_checker=None,
    server_prober=None,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    include_cloud_catalog: bool = True,
    scan_network: bool | None = None,
    network_discoverer=None,
) -> list[dict]:
    """Return deduplicated active/selectable LLM servers the Hub is aware of:
    1. Active Local LLM Servers listed on the Software Tab.
    2. Previously registered LAN & Cloud servers from SQLite llm_servers / llm_slots that are active.
    3. Auto-discovered Localhost & LAN LLM servers.
    4. Popular Cloud LLM Providers from SQLite cloud_llm_providers (manual API key entry).
    """
    import llm as pllm

    root = portable_root or IDE_ROOT
    check_fn = software_checker or check_item
    probe_fn = server_prober or (lambda srv: is_llm_server_active(srv, vault_path=vault_path, data_dir=data_dir))
    do_scan = (probe_live and software_checker is None and server_prober is None) if scan_network is None else bool(scan_network)
    results: list[dict] = []
    seen_names: set[str] = set()
    seen_endpoints: set[tuple[str, str]] = set()

    def _add(entry: dict, *, dedup_endpoint: bool = True) -> None:
        nm = (entry.get("name") or "").strip()
        if not nm:
            return
        ep = ((entry.get("provider") or "openai").strip().lower(), (entry.get("base_url") or "").strip().rstrip("/").lower())
        if nm.lower() in seen_names or (dedup_endpoint and ep[1] and ep in seen_endpoints):
            return
        seen_names.add(nm.lower())
        if ep[1]:
            seen_endpoints.add(ep)
        results.append(entry)

    try:
        saved_rows = db.list_llm_servers(db_path=db_path, active_only=False)
    except Exception:
        saved_rows = []
    saved_by_ep = {
        ((r.get("provider") or "openai").strip().lower(), (r.get("base_url") or "").strip().rstrip("/").lower()): r
        for r in saved_rows if (r.get("base_url") or "").strip()
    }

    # 1. Active Software Tab Local LLM Servers
    for item in CATALOG:
        if not item.get("port"):
            continue
        iid = item.get("id", "")
        meta = dict(_SOFTWARE_LLM_DEFAULTS.get(iid, {}))
        if not meta:
            continue
        try:
            state, label = check_fn(item, root)
        except Exception:
            state, label = "missing", ""
        if state != "ok":
            continue
        if iid == "portable_llm":
            try:
                man = pllm.load_manifest(root)
                port = int(man.get("port") or pllm.DEFAULT_PORT)
                meta["name"] = f"Portable LLM (llama-server :{port})"
                meta["base_url"] = f"http://127.0.0.1:{port}/v1"
                meta["model"] = str(man.get("active_alias") or "")
                meta["context_window"] = int(man.get("ctx_size") or 32768)
            except Exception:
                pass
        reg_row = saved_by_ep.get((meta["provider"].lower(), meta["base_url"].rstrip("/").lower()))
        if reg_row and not meta.get("model"):
            meta["model"] = str(reg_row.get("default_model") or "")
        meta["source"] = "software"
        meta["registered"] = bool(reg_row)
        meta["active"] = True
        meta["status_detail"] = label or "Active"
        _add(meta)

    # 2. Previously registered LAN & Cloud servers from SQLite (+ current slots)
    candidates: list[dict] = list(saved_rows)
    for s in (slots or []):
        nm = (s.get("name") or "").strip()
        if nm and (s.get("base_url") or s.get("provider") == "gemini"):
            candidates.append({
                "name": nm,
                "tier": s.get("tier") or "Local",
                "provider": s.get("provider") or "openai",
                "base_url": s.get("base_url") or "",
                "default_model": s.get("model") or "",
                "context_window": int(s.get("context_window") or 32768),
                "max_tokens": int(s.get("max_tokens") or 16384),
                "source": "user",
                "active": 1 if s.get("enabled", 1) else 0,
                "slot": int(s.get("slot") or 0),
            })

    for cand in candidates:
        tier = str(cand.get("tier") or "LAN")
        prov = str(cand.get("provider") or "openai").strip().lower()
        url = str(cand.get("base_url") or "").strip()
        host = (urllib.parse.urlparse(url).hostname or "").strip().lower() if url else ""
        is_loopback = host in ("127.0.0.1", "localhost", "::1")
        if tier == "Local" or is_loopback:
            continue
        if probe_live:
            try:
                ok, detail = probe_fn(cand)
            except Exception as ex:
                ok, detail = False, str(ex)
        else:
            ok, detail = bool(cand.get("active", 1)), "Saved"
        if not ok:
            continue
        _add({
            "name": str(cand.get("name") or "").strip(),
            "tier": "Cloud" if (tier == "Cloud" or prov == "gemini") else "LAN",
            "provider": prov,
            "base_url": url,
            "model": str(cand.get("default_model") or cand.get("model") or "").strip(),
            "context_window": int(cand.get("context_window") or 32768),
            "max_tokens": int(cand.get("max_tokens") or 16384),
            "source": "registered",
            "registered": True,
            "slot": int(cand.get("slot") or 0),
            "active": True,
            "status_detail": detail,
        })

    # 3. Auto-discovered Localhost & LAN LLM servers
    if do_scan:
        try:
            disc = (
                network_discoverer()
                if network_discoverer is not None
                else auto_discover_local_and_lan_llm_servers(portable_root=root, db_path=db_path, slots=slots, scan_lan=True)
            )
        except Exception:
            disc = []
        for d in disc:
            _add(dict(d))

    # 4. Popular Cloud LLM Providers from SQLite cloud_llm_providers (user enters API key manually)
    if include_cloud_catalog:
        try:
            cloud_rows = db.list_cloud_llm_providers(db_path=db_path, enabled_only=True)
        except Exception:
            cloud_rows = []
        for cp in cloud_rows:
            _add({
                "name": str(cp.get("name") or "").strip(),
                "tier": "Cloud",
                "provider": str(cp.get("provider") or "openai").strip().lower(),
                "base_url": str(cp.get("base_url") or "").strip(),
                "model": str(cp.get("default_model") or "").strip(),
                "context_window": int(cp.get("context_window") or 128000),
                "max_tokens": int(cp.get("max_tokens") or 16384),
                "api_key_url": str(cp.get("api_key_url") or "").strip(),
                "source": "cloud_catalog",
                "registered": False,
                "requires_manual_key": True,
                "active": True,
                "status_detail": "Cloud provider (enter API key)",
                "sort_order": int(cp.get("sort_order") or 100),
            }, dedup_endpoint=False)

    order = {"software": 0, "discovered_local": 1, "registered": 2, "discovered_lan": 3, "cloud_catalog": 4}
    tier_ord = {"Local": 0, "LAN": 1, "Cloud": 2}
    results.sort(key=lambda x: (
        order.get(x.get("source", "registered"), 9),
        tier_ord.get(x.get("tier", "LAN"), 9),
        int(x.get("sort_order", 100)),
        (x.get("name") or "").lower(),
    ))
    return results


_SENSITIVE_PROMPT_RE = re.compile(
    r"(?i)\b(password|passwd|secret|credential|api[_-]?key|private\s+key|dpapi|/etc/shadow|secrets\.json|vault\.dpapi|token)\b"
)
_COMPLEX_PROMPT_RE = re.compile(
    r"(?i)\b(architect|redesign|refactor\s+all|multi[- ]?file|migration|comprehensive|security\s+audit|root\s+cause\s+across|build\s+from\s+scratch)\b"
)
_MEDIUM_PROMPT_RE = re.compile(
    r"(?i)\b(debug|troubleshoot|diagnos|script|powershell|python|sql|wordpress|vba|dotnet|c#|test\s+suite|implement|fix\s+bug)\b"
)
_GREETING_ONLY_RE = re.compile(
    r"(?i)^\s*(hi|hello|hey|yo|hiya|howdy|good\s+(morning|afternoon|evening|day)|thanks|thank\s+you|cheers|ok|okay|ping|test|how\s+are\s+you\??)\s*[!.?]*\s*$"
)
_CONCEPTUAL_Q_RE = re.compile(
    r"(?i)^\s*(what\s+(is|are|does|do|was|were)|explain|define|describe|why\s+(is|are|does|do)|how\s+does|tell\s+me\s+(about|a)|summarize\s+what)\b"
)
_SHELL_CMD_RE = re.compile(
    r"(?i)(?:^|\b)(pwd|ls|dir|cd|cat|head|tail|grep|findstr|whoami|hostname|uname|ipconfig|ifconfig|ping|nslookup|netstat|df|du|tree|which|where|git\s+\w+|get-location|get-childitem|get-process|get-service|test-connection|env|stat|wc)(?:\b|$)"
)
_ACTION_VERB_RE = re.compile(
    r"(?i)\b(run|execute|exec|list\s+(files|dir|directory|folder|folders|processes|services)|show\s+(files|dir|directory|folder|current|working|my|the\s+files)|check\s+(the|my|this|current|disk|status|logs|port|ports|service|services|files)|inspect|read\s+(the|this|file)|open\s+(the|this|file)|scan|search\s+(the|this|in|for|files)|create|write|edit|update|modify|fix|debug|refactor|install|uninstall|start|stop|restart|connect|disconnect|login|log\s+in|sign\s+in|trigger\s+login|login\s+prompt|authenticate|deploy|build|compile|verify|audit|backup|copy|move|rename|delete|remove|clean|plan\s+(how|the|a|steps|to)|working\s+directory|current\s+directory|directory\s+listing|folder\s+contents)\b"
)
_FILE_OR_PATH_RE = re.compile(
    r"(?i)(?:[a-z]:\\|\./|~/|/\w+/|\b[\w.-]+\.(?:py|ps1|bat|cmd|sh|md|json|toml|yml|yaml|sql|js|cjs|ts|php|html|css|cs|vb|txt|log|csv)\b)"
)


def classify_prompt_intent(prompt: str) -> tuple[bool, str]:
    """Classify whether a Console prompt contains an actionable task (True -> Cline) or is conversational (False -> LLM reply)."""
    text = (prompt or "").strip()
    if not text:
        return False, "empty"
    if _GREETING_ONLY_RE.match(text):
        return False, "greeting/conversational"
    has_action = bool(_ACTION_VERB_RE.search(text))
    has_cmd = bool(_SHELL_CMD_RE.search(text))
    has_path = bool(_FILE_OR_PATH_RE.search(text))
    # Conceptual questions (e.g. 'What is DNS?' or 'Explain what pwd does') stay conversational unless asking to run/inspect
    if _CONCEPTUAL_Q_RE.match(text) and not has_action and not has_path:
        return False, "conceptual question (no actionable task)"
    if has_action:
        return True, "actionable task verb"
    if has_cmd:
        return True, "shell/OS command"
    if has_path:
        return True, "workspace/file path reference"
    return False, "conversational (no actionable task)"


def format_llm_response_caption(
    agent_name: str,
    slot: dict | None = None,
    llm: dict | None = None,
    *,
    is_actionable: bool = False,
    mode: str = "Act",
) -> str:
    """Format a clear Response panel caption naming the exact LLM (and Cline mode for actionable tasks)."""
    llm_info = llm or {}
    model = str((slot or {}).get("model") or llm_info.get("model") or "unknown").strip()
    prov = str((slot or {}).get("provider") or llm_info.get("provider") or "LLM").strip()
    if slot and slot.get("slot"):
        snum = int(slot["slot"])
        sname = str(slot.get("name") or f"LLM {snum}").strip()
        llm_ref = f"LLM {snum} — {sname} [{model}]"
    else:
        llm_ref = f"LLM [{prov} / {model}]"
    if not is_actionable:
        return f"Response from {llm_ref}:"
    ag = (agent_name or "Cline").strip()
    m = (mode or "Act").strip()
    return f"{ag} ({m} Mode) — {llm_ref}:"


def extract_cline_tool_action(ev: dict) -> str:
    """Extract a concise, sanitized human-readable action entry from a Cline JSON agent_event."""
    if not isinstance(ev, dict):
        return ""
    et = str(ev.get("type") or "").lower()
    if "tool" not in et:
        return ""
    if any(k in et for k in ("end", "result", "delta", "chunk", "progress")):
        return ""
    tool = str(ev.get("toolName") or ev.get("name") or ev.get("tool") or "").strip()
    if not tool:
        return ""
    inp = ev.get("input") or ev.get("args") or ev.get("arguments") or ev.get("params") or {}
    detail = ""
    if isinstance(inp, dict):
        for k in ("command", "cmd", "path", "file_path", "directory", "pattern", "query", "url"):
            val = inp.get(k)
            if val:
                detail = str(val).strip()
                break
    elif isinstance(inp, str) and inp.strip():
        detail = inp.strip()
    raw = f"{tool}: {detail[:120]}" if detail else tool
    return hlog.sanitize_text(raw)


def format_cline_action_response(
    final_text: str,
    actions_taken: list[str] | None = None,
    mode: str = "Act",
) -> str:
    """Ensure Cline actionable responses clearly present Actions Planned or Actions Taken alongside output."""
    body = (final_text or "").strip()
    acts = [a.strip() for a in (actions_taken or []) if a and a.strip()]
    has_actions_hdr = bool(re.search(r"(?i)(actions?\s+(planned|taken)|planned\s+actions?)", body))
    if acts and not has_actions_hdr:
        bullets = "\n".join(f"- {a}" for a in acts)
        hdr = "Actions Taken:"
        return f"{hdr}\n{bullets}\n\n{body}" if body else f"{hdr}\n{bullets}"
    if not has_actions_hdr:
        hdr = "Actions Planned:" if (mode or "").strip().lower() == "plan" else "Actions Planned / Taken:"
        return f"{hdr}\n{body}" if body else f"{hdr}\n- Completed."
    return body


def _local_classifier_pick(slot: dict, prompt: str, vault_path: Path | None = None) -> str:
    """Optional fast single-token semantic tie-breaker via Slot 1 Local model (1.5s timeout)."""
    import urllib.request

    base_url = (slot.get("base_url") or "").strip().rstrip("/")
    model = (slot.get("model") or "").strip()
    if not base_url or not model:
        return ""
    payload = json.dumps({
        "model": model,
        "max_tokens": 4,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Classify task complexity for LLM routing. Reply ONLY one word: "
                    "LOCAL (simple/short), LAN (medium coding/sysadmin), or CLOUD (large/complex architecture)."
                ),
            },
            {"role": "user", "content": prompt[:600]},
        ],
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    key = get_llm_slot_api_key(int(slot.get("slot") or 1), slot.get("provider", "openai"), vault_path=vault_path)
    if key and key.lower() != "none":
        headers["Authorization"] = f"Bearer {key}"
    try:
        code, raw = _http_json_request(f"{base_url}/chat/completions", payload=json.loads(payload.decode("utf-8")), headers=headers, timeout=1.5)
        if 200 <= code < 300:
            doc = json.loads(raw)
            txt = str((((doc.get("choices") or [{}])[0].get("message") or {}).get("content") or "")).strip().upper()
            for tok in ("LOCAL", "LAN", "CLOUD"):
                if tok in txt:
                    return tok
    except Exception:
        pass
    return ""


def _effective_slot_context(slot: dict, live_ctx_map: dict[int, int] | None = None) -> int:
    snum = int(slot.get("slot") or 0)
    if live_ctx_map is not None and snum in live_ctx_map and int(live_ctx_map[snum] or 0) > 0:
        return int(live_ctx_map[snum])
    if live_ctx_map is None and snum in _LIVE_CTX_CACHE and int(_LIVE_CTX_CACHE[snum] or 0) > 0:
        return int(_LIVE_CTX_CACHE[snum])
    return int(slot.get("context_window") or 0)


def select_auto_llm(
    prompt: str,
    slots: list[dict],
    slot_states: dict[int, tuple[str, str]],
    allow_local_classifier: bool = True,
    vault_path: Path | None = None,
    min_context_tokens: int = 0,
    live_ctx_map: dict[int, int] | None = None,
) -> tuple[dict | None, str]:
    """Built-in Hybrid Router: privacy guard -> online health -> context fit -> complexity rules -> optional Slot 1 tie-breaker."""
    text = (prompt or "").strip()
    ready = [
        s for s in sorted(slots, key=lambda x: int(x.get("slot") or 0))
        if s.get("enabled", 1) and (s.get("model") or "").strip()
        and (slot_states.get(int(s["slot"]), ("red", ""))[0] == "green")
    ]
    if not ready:
        amber = [s for s in slots if slot_states.get(int(s.get("slot") or 0), ("red", ""))[0] == "amber"]
        if amber:
            return None, "Auto Select blocked: online LLM has Web Search mismatch (Amber) — check Web Search toggle or LLMs tab."
        return None, "Auto Select blocked: no configured LLM slot is Green/online — check the LLMs tab."

    # Context-window filter: only skip slots whose effective context genuinely cannot fit this request
    ctx_note = ""
    if min_context_tokens > 0:
        is_sens = bool(_SENSITIVE_PROMPT_RE.search(text))
        eligible = [s for s in ready if not (is_sens and s.get("tier") == "Cloud")]
        fitting = [s for s in eligible if _effective_slot_context(s, live_ctx_map) >= min_context_tokens]
        if fitting and len(fitting) < len(eligible):
            ready = fitting
            ctx_note = f" (escalated: request ~{min_context_tokens:,} tok)"

    by_tier: dict[str, list[dict]] = {"Local": [], "LAN": [], "Cloud": []}
    for s in ready:
        t = s.get("tier") if s.get("tier") in by_tier else "Local"
        by_tier[t].append(s)

    if _SENSITIVE_PROMPT_RE.search(text):
        for t in ("Local", "LAN"):
            if by_tier[t]:
                pick = by_tier[t][0]
                return pick, f"Auto Select -> {pick['name']} ({t}): sensitive prompt kept local/private{ctx_note}"
        return None, "Auto Select blocked: sensitive prompt cannot auto-route to Cloud while Local/LAN LLMs are offline."

    n = len(text)
    if n >= 24000 or _COMPLEX_PROMPT_RE.search(text):
        pref = ("Cloud", "LAN", "Local")
        why = "complex/long task"
    elif n >= 240 or _MEDIUM_PROMPT_RE.search(text):
        pref = ("LAN", "Local", "Cloud")
        why = "coding/diagnostics task"
    else:
        pref = ("Local", "LAN", "Cloud")
        why = "fast local task"

    if allow_local_classifier and 180 <= n < 1400 and by_tier["Local"] and len(ready) > 1:
        verdict = _local_classifier_pick(by_tier["Local"][0], text, vault_path=vault_path)
        if verdict == "LOCAL" and by_tier["Local"]:
            pref, why = ("Local", "LAN", "Cloud"), "local classifier -> Local"
        elif verdict == "LAN" and by_tier["LAN"]:
            pref, why = ("LAN", "Local", "Cloud"), "local classifier -> LAN"
        elif verdict == "CLOUD" and by_tier["Cloud"]:
            pref, why = ("Cloud", "LAN", "Local"), "local classifier -> Cloud"

    for t in pref:
        if by_tier[t]:
            pick = by_tier[t][0]
            return pick, f"Auto Select -> {pick['name']} ({t} / {pick['model']}): {why}{ctx_note}"
    pick = ready[0]
    return pick, f"Auto Select -> {pick['name']} ({pick.get('tier', 'Local')}){ctx_note}"


def _call_llm_diagnostician(
    slot: dict, prompt: str, api_key: str = "", timeout: float = 20.0,
) -> tuple[bool, str]:
    """Send a short sanitized diagnostic prompt directly to an online LLM slot (never spawns cline.cmd)."""
    import urllib.request

    prov = (slot.get("provider") or "openai").strip().lower()
    model = (slot.get("model") or "").strip()
    base_url = (slot.get("base_url") or "").strip().rstrip("/")
    sys_msg = (
        "You are an AI DevOps diagnostics assistant. Given a sanitized error from a desktop LLM Hub, "
        "respond in 3 concise bullet points: (1) Likely root cause, (2) Why it happened, (3) Immediate fix."
    )
    if prov == "gemini":
        node = shutil.which("node")
        if not node or not api_key:
            return False, "Node.js or Gemini API key unavailable"
        env = os.environ.copy()
        env["HUB_D_URL"] = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        env["HUB_D_KEY"] = api_key
        env["HUB_D_BODY"] = json.dumps({
            "contents": [{"role": "user", "parts": [{"text": f"{sys_msg}\n\n{prompt}"}]}],
            "generationConfig": {"maxOutputTokens": 2048, "temperature": 0.2},
        })
        script = (
            "fetch(process.env.HUB_D_URL + '?key=' + encodeURIComponent(process.env.HUB_D_KEY), "
            "{method:'POST',headers:{'Content-Type':'application/json'},body:process.env.HUB_D_BODY})"
            ".then(async r => { const j = await r.json(); if (!r.ok) { console.error(JSON.stringify(j).slice(0,220)); process.exit(2); } "
            "const c = (j.candidates||[])[0]||{}; const parts = (c.content&&c.content.parts)||[]; "
            "const txt = parts.filter(p => !p.thought).map(p => p.text||'').join('').trim(); "
            "if (!txt) { console.error('Empty Gemini reply (finishReason=' + (c.finishReason||'unknown') + ')'); process.exit(4); } "
            "console.log(txt); }).catch(e => { console.error(String(e)); process.exit(3); });"
        )
        try:
            res = subprocess.run(
                [node, "-e", script], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, env=env, creationflags=_NO_WIN,
            )
            if res.returncode == 0 and res.stdout.strip():
                return True, res.stdout.strip()[:1400]
            err_txt = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
            return False, (err_txt[:220] if err_txt else f"Gemini exit {res.returncode}")
        except Exception as ex:
            return False, str(ex)[:220]

    if not base_url or not model:
        return False, "Missing base URL or model"
    eff_timeout = min(timeout, 12.0) if slot.get("tier") in ("Local", "LAN") else timeout
    payload = json.dumps({
        "model": model,
        "max_tokens": 1024,
        "temperature": 0.2,
        "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}],
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        code, raw = _http_json_request(f"{base_url}/chat/completions", payload=json.loads(payload.decode("utf-8")), headers=headers, timeout=eff_timeout)
        if not (200 <= code < 300):
            return False, f"HTTP {code}: {raw.strip()[:180]}"
        doc = json.loads(raw)
        msg_obj = ((doc.get("choices") or [{}])[0].get("message") or {})
        txt = (msg_obj.get("content") or msg_obj.get("reasoning_content") or "").strip()
        return (bool(txt), txt[:1400] if txt else "Empty model reply")
    except Exception as ex:
        return False, str(ex)[:220]


def diagnose_error_with_available_llms(
    error_text: str,
    failed_slot_num: int | None,
    slots: list[dict],
    slot_states: dict[int, tuple[str, str]],
    context_info: dict | None = None,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    llm_caller=None,
) -> dict:
    """Sanitize an error, pick a healthy available LLM (respecting privacy guardrail), and return a diagnosis."""
    raw_err = str(error_text or "").strip()
    is_sensitive = bool(_SENSITIVE_PROMPT_RE.search(raw_err))
    clean_err = hlog.sanitize_text(raw_err)
    clean_ctx = hlog.sanitize_value(context_info or {})

    # Non-sensitive errors prefer fast Cloud first (avoids 15-25s cold LAN loads); sensitive errors stay Local/LAN only
    tier_rank = {"Local": 0, "LAN": 1, "Cloud": 2} if is_sensitive else {"Cloud": 0, "Local": 1, "LAN": 2}
    candidates: list[dict] = []
    for s in sorted(
        slots,
        key=lambda x: (int(x["slot"]) == (failed_slot_num or -1), tier_rank.get(x.get("tier", "Local"), 9), int(x["slot"])),
    ):
        if not s.get("enabled", 1) or not (s.get("model") or "").strip():
            continue
        snum = int(s["slot"])
        st_col = (slot_states.get(snum) or ("red", ""))[0]
        if st_col not in ("green", "amber"):
            continue
        if is_sensitive and s.get("tier") == "Cloud":
            continue
        candidates.append(s)

    if not candidates:
        why = (
            "Privacy guardrail blocked Cloud diagnosis for a credential-bearing error (no Local/LAN LLM online)."
            if is_sensitive else "No healthy online LLM is currently available for auto-diagnosis."
        )
        return {"ok": False, "slot": None, "name": "", "model": "", "tier": "", "diagnosis": "", "reason": why}

    prompt = (
        f"Error encountered in Dev & SysAdmin Hub:\n{clean_err[:900]}\n\n"
        f"Context (sanitized): {json.dumps(clean_ctx, ensure_ascii=True)[:500]}"
    )
    caller = llm_caller or _call_llm_diagnostician
    errs: list[str] = []
    for cand in candidates:
        snum = int(cand["slot"])
        prov = (cand.get("provider") or "openai").strip().lower()
        key = get_llm_slot_api_key(snum, prov, vault_path=vault_path) or _cline_saved_api_key(prov, data_dir=data_dir)
        ok, reply = caller(cand, prompt, key)
        if ok and reply:
            return {
                "ok": True,
                "slot": snum,
                "name": cand.get("name") or f"LLM {snum}",
                "model": cand.get("model") or "",
                "tier": cand.get("tier") or "Local",
                "diagnosis": hlog.sanitize_text(reply),
                "reason": "ok",
            }
        errs.append(f"LLM {snum}: {(reply or 'empty response').strip()[:90]}")
    detail = "; ".join(errs) if errs else "no response from candidate LLMs"
    return {"ok": False, "slot": None, "name": "", "model": "", "tier": "", "diagnosis": "", "reason": f"Diagnosis attempt failed ({detail})"}


def cleanup_stale_gemini_relay(data_dir: Path | None = None) -> bool:
    return gr.cleanup_stale_relay_urls(data_dir=data_dir)


def sync_gemini_relay(llm: dict | None = None, data_dir: Path | None = None) -> str:
    """Ensure loopback HTTPS relay is active when Gemini is selected; clear otherwise."""
    active = get_active_llm(data_dir) if llm is None else llm
    if active.get("provider") == "gemini":
        return gr.ensure_gemini_relay(data_dir=data_dir)
    gr.apply_gemini_base_url(None, data_dir=data_dir)
    return ""


def stop_gemini_relay(data_dir: Path | None = None) -> None:
    gr.stop_gemini_relay(data_dir=data_dir)


def cline_cli_provider_id(llm: dict | None = None) -> str:
    """Map globalState provider name to Cline CLI `-P/--provider` identifier."""
    active = get_active_llm() if llm is None else llm
    prov = (active.get("provider") or "").strip().lower()
    if prov == "openai":
        return "openai-compatible"
    return prov


def build_llm_handoff_preamble(
    turns: list[tuple[str, str]],
    prev_llm: str,
    new_llm: str,
    max_turns: int = 12,
    max_chars: int = 8000,
) -> str:
    """Compact conversation handoff so a newly selected LLM continues where the previous LLM finished."""
    recent = turns[-max_turns:] if turns else []
    if not recent:
        return ""
    lines = [
        f"[LLM Switch Handoff: Continuing previous conversation from {prev_llm or 'previous LLM'} on {new_llm}.]",
        "Recent conversation history (pick up directly from where the previous assistant finished):",
    ]
    used = sum(len(x) for x in lines)
    for role, text in recent:
        who = "User" if role == "user" else "Assistant"
        snippet = text.strip()
        if len(snippet) > 1200:
            snippet = snippet[:1180] + " ...[truncated]"
        entry = f"  {who}: {snippet}"
        if used + len(entry) > max_chars:
            break
        lines.append(entry)
        used += len(entry)
    lines.append("[End of handoff history]")
    return "\n".join(lines)


def format_cli_error(raw: str, llm: dict | None = None) -> str:
    """Turn raw CLI/Bun/network errors into concise, user-friendly guidance."""
    active = llm or get_active_llm()
    prov = active.get("provider", "LLM")
    model = active.get("model", "")
    url = active.get("base_url", "")
    text = (raw or "").strip()
    low = text.lower()

    ov = parse_context_overflow_error(text)
    if ov is not None:
        req_tok, avail_tok = ov
        if req_tok and avail_tok:
            return (
                f"Context limit exceeded on {prov}/{model}: request needed {req_tok:,} tokens, "
                f"but the server only allows {avail_tok:,} tokens. "
                "Fix: (1) Increase the server's context length to >=32,768 (Jan: Settings -> Engines -> llama.cpp -> Context Per Slot; "
                "Ollama: OLLAMA_CONTEXT_LENGTH=32768), (2) switch Agent to 'Direct Chat' for fast 8k-friendly chat, "
                "or (3) select a larger-context LLM slot (e.g., Cloud Gemini or Portable 32k LLM)."
            )
        return (
            f"Context limit exceeded on {prov}/{model}. "
            "Click 'Clear Cline', increase the server's context window to >=32,768, or switch to 'Chat UI'."
        )

    if "requires a prompt argument or piped stdin" in low:
        return (
            "Cline CLI did not receive the prompt text (in Cline CLI v3.0.76, combining --id with --json or splitting arguments via cmd.exe triggers this error). "
            "Retry Send, or switch Agent to 'Direct Chat'."
        )

    if "unknown command or unquoted prompt" in low:
        return (
            "Cline CLI rejected a single-word prompt argument. Retry Send (the Hub wraps short prompts automatically) or switch Agent to 'Direct Chat'."
        )

    if any(k in low for k in ("econnrefused", "failed to connect", "unable to connect", "is offline", "not running")):
        if url:
            parsed = urllib.parse.urlparse(url)
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            label = _server_friendly_name(host, port)
        else:
            label = f"{prov}/{model}"
        return f"Cannot connect to {label}. Verify the server is online and listening, or click 'Switch LLM' on the Console tab."

    if any(k in low for k in ("econnreset", "socket connection was closed")):
        return (
            f"Connection to {prov}/{model} was reset by the network or security software. "
            "Check internet connectivity, click 'Send' to retry, or use 'Switch LLM' on the Console tab to choose another server."
        )

    if any(k in low for k in ("401", "403", "api_key_invalid", "invalid api key", "unauthorized")):
        return f"Authentication failed for {prov}/{model}. Click 'Switch LLM' on the Console tab to check your API key."

    if any(k in low for k in ("429", "resource_exhausted", "rate limit", "quota")):
        return f"Rate limit or quota reached on {prov}/{model}. Wait a moment or click 'Switch LLM' on the Console tab to pick another model."

    if any(k in low for k in ("etimedout", "timed out", "timeout")):
        return f"Request to {prov}/{model} timed out. Verify the server is responsive or click 'Switch LLM' on the Console tab."

    # Strip noisy internal Bun/Node stack frames while preserving the primary message
    clean_lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("at ")]
    summary = clean_lines[0] if clean_lines else f"{prov}/{model} request failed."
    return summary[:320]


def get_installed_agents(portable_root: Path | None = None) -> list[str]:
    """Return strictly bundled portable Cline (if present) + Direct Chat; ignores external system/IDE agents."""
    avail: list[str] = []
    if portable_root is not None:
        root = Path(portable_root)
        cline_home = _hp.get_portable_cline_home(root)
        has_cline = any(
            (cline_home / rel).is_file()
            for rel in ("cline.cmd", r"node_modules\.bin\cline.cmd", "node_modules/.bin/cline")
        )
    else:
        has_cline = bool(find_agent_cli("Cline"))
    if has_cline:
        avail.append("Cline")
    avail.append("Direct Chat")
    return avail


def build_direct_chat_system_prompt(
    platform: str,
    local_dir: str,
    project_name: str = "",
    task_name: str = "",
) -> str:
    """Build a compact (~100-token) system prompt for Direct Chat so 8k-context local models run fast."""
    parts = [
        "You are a concise, accurate AI DevOps & coding assistant running inside the AI Primer Agent Hub.",
        f"Platform: {platform or 'General'}",
    ]
    if project_name:
        parts.append(f"Project: {project_name}")
    if task_name:
        parts.append(f"Task: {task_name}")
    if local_dir:
        parts.append(f"Workspace Folder: {local_dir}")
    parts.append("Answer clearly and directly. Do not claim to have edited files or executed commands unless the user ran them.")
    return "\n".join(parts)


def build_cline_compact_system_prompt(
    platform: str,
    local_dir: str,
    project_name: str = "",
    task_name: str = "",
    mode: str = "Act",
) -> str:
    """Compact system prompt override (-s) so Cline CLI fits inside 8,192-token local/LAN servers (~3.3k vs ~15k tokens)."""
    is_plan = (mode or "Act").strip().lower() == "plan"
    action_rule = (
        "You are in Plan Mode: respond concisely with an 'Actions Planned:' bullet list describing exact steps/commands to run."
        if is_plan
        else "Respond concisely with 'Actions Taken:' (or 'Actions Planned:' if user approval/login is required) followed by the result."
    )
    parts = [
        f"You are a concise AI DevOps coding agent. {action_rule}",
        f"Platform: {platform or 'General'}",
    ]
    if project_name:
        parts.append(f"Project: {project_name}")
    if task_name:
        parts.append(f"Task: {task_name}")
    if local_dir:
        parts.append(f"Working Directory: {local_dir}")
    return " | ".join(parts)


def _trim_direct_chat_messages(
    system_prompt: str,
    history: list[tuple[str, str]],
    user_prompt: str,
    context_window: int = 8192,
    reserve_output_tokens: int = 1024,
) -> list[dict]:
    """Build OpenAI-style messages list trimmed to fit safely inside the active model's context window."""
    ctx = max(2048, int(context_window or 8192))
    budget_chars = max(1500, int((ctx - min(reserve_output_tokens, ctx // 3)) * 3))
    sys_txt = (system_prompt or "").strip()
    usr_txt = (user_prompt or "").strip()
    used = len(sys_txt) + len(usr_txt) + 200

    kept: list[dict] = []
    for role, content in reversed(history or []):
        r = "assistant" if role == "assistant" else "user"
        txt = (content or "").strip()
        if not txt:
            continue
        if len(txt) > 3000:
            txt = txt[:2980] + " ...[truncated]"
        if used + len(txt) + 32 > budget_chars:
            break
        kept.append({"role": r, "content": txt})
        used += len(txt) + 32
    kept.reverse()

    msgs: list[dict] = []
    if sys_txt:
        msgs.append({"role": "system", "content": sys_txt})
    msgs.extend(kept)
    msgs.append({"role": "user", "content": usr_txt})
    return msgs


def _strip_empty_think_tags(text: str) -> str:
    """Remove leading reasoning <think>...</think> blocks only when visible answer text follows."""
    s = (text or "").strip()
    if "<think>" in s and "</think>" in s:
        after = re.sub(r"<think>.*?</think>", "", s, flags=re.S).strip()
        if after:
            return after
    return s


def _direct_chat_gemini(
    model: str,
    msgs: list[dict],
    system_prompt: str,
    api_key: str,
    max_tokens: int,
    timeout: float,
    cancel_event=None,
) -> tuple[bool, str, dict]:
    """Direct Gemini chat via hidden node.exe fetch() (bypasses Kaspersky Python TLS issues)."""
    node = shutil.which("node")
    if not node:
        return False, "Node.js is required for Gemini Direct Chat.", {}
    if not api_key:
        return False, "Missing Gemini API key — configure it on the LLMs tab.", {}
    contents = [
        {"role": ("model" if m["role"] == "assistant" else "user"), "parts": [{"text": m["content"]}]}
        for m in msgs if m["role"] != "system"
    ]
    body: dict = {"contents": contents, "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.4}}
    if system_prompt.strip():
        body["systemInstruction"] = {"parts": [{"text": system_prompt.strip()}]}
    env = os.environ.copy()
    env["HUB_DC_URL"] = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    env["HUB_DC_KEY"] = api_key
    env["HUB_DC_MS"] = str(max(1000, int(float(timeout or 30.0) * 1000)))
    script = (
        "const chunks=[]; process.stdin.on('data',c=>chunks.push(c)); process.stdin.on('end',()=>{"
        "const body=Buffer.concat(chunks).toString('utf8');"
        "const ms=parseInt(process.env.HUB_DC_MS||'30000',10)||30000;"
        "fetch(process.env.HUB_DC_URL + '?key=' + encodeURIComponent(process.env.HUB_DC_KEY), "
        "{method:'POST',headers:{'Content-Type':'application/json'},body,signal:AbortSignal.timeout(ms)})"
        ".then(async r => { const t = await r.text(); if (!r.ok) { console.error('HTTP ' + r.status + ': ' + t.slice(0,400)); process.exit(2); } "
        "const j = JSON.parse(t); const c = (j.candidates||[])[0]||{}; const parts = (c.content&&c.content.parts)||[]; "
        "const txt = parts.filter(p => !p.thought).map(p => p.text||'').join('').trim(); "
        "if (!txt) { console.error('Empty Gemini reply (finishReason=' + (c.finishReason||'unknown') + ')'); process.exit(4); } "
        "process.stdout.write(txt); }).catch(e => { console.error(String(e)); process.exit(3); });});"
    )
    t0 = time.monotonic()
    proc = None
    try:
        proc = subprocess.Popen(
            [node, "-e", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=env, creationflags=_NO_WIN,
        )
        out, err = proc.communicate(json.dumps(body), timeout=timeout)
        dur_ms = int((time.monotonic() - t0) * 1000)
        if cancel_event is not None and cancel_event.is_set():
            return False, "Cancelled by user.", {"duration_ms": dur_ms}
        if proc.returncode == 0 and out.strip():
            return True, out.strip(), {"duration_ms": dur_ms, "provider": "gemini", "model": model}
        return False, (err or out or f"Gemini exit {proc.returncode}").strip(), {"duration_ms": dur_ms}
    except subprocess.TimeoutExpired:
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
        return False, f"Gemini request timed out after {timeout:.0f}s.", {"duration_ms": int((time.monotonic() - t0) * 1000)}
    except Exception as ex:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        return False, str(ex), {}


def send_direct_chat_message(
    llm: dict,
    prompt: str,
    history: list[tuple[str, str]] | None = None,
    system_prompt: str = "",
    api_key: str = "",
    context_window: int = 8192,
    max_tokens: int = 2048,
    timeout: float = 120.0,
    on_status=None,
    cancel_event=None,
    slot_num: int | None = None,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    web_search_enabled: bool = False,
) -> tuple[bool, str, dict]:
    """Send a compact direct HTTP chat request (OpenAI-compatible or Gemini) without Cline's ~15k agent harness."""
    prov = (llm.get("provider") or "openai").strip().lower()
    model = (llm.get("model") or "").strip()
    base_url = (llm.get("base_url") or "").strip().rstrip("/")
    if not model:
        return False, "No model configured for the selected LLM slot.", {}

    eff_key = (api_key or "").strip()
    if not eff_key:
        if slot_num is not None:
            eff_key = get_llm_slot_api_key(int(slot_num), prov, vault_path=vault_path)
        if not eff_key:
            eff_key = _cline_saved_api_key(prov, data_dir=data_dir)

    ws_meta: dict = {"enabled": bool(web_search_enabled), "provider": "", "count": 0}
    eff_prompt = prompt
    if web_search_enabled:
        if on_status:
            on_status("Web Search ON — searching live sources...")
        sres = hws.search_web(prompt, max_results=4, timeout=7.0)
        ws_meta["provider"] = str(sres.get("provider") or "")
        ws_meta["count"] = len(sres.get("results") or [])
        ws_meta["detail"] = str(sres.get("detail") or "")
        if sres.get("ok") and sres.get("results"):
            ws_block = hws.format_search_results_for_llm(sres, prompt)
            eff_prompt = f"{ws_block}\n\nUser Request:\n{prompt}"

    eff_ctx = int(context_window or 8192)
    if slot_num is not None and get_live_slot_context(int(slot_num)) > 0:
        eff_ctx = min(eff_ctx, get_live_slot_context(int(slot_num)))
    eff_max_tok = max(256, min(int(max_tokens or 2048), max(512, eff_ctx // 2)))
    msgs = _trim_direct_chat_messages(system_prompt, history or [], eff_prompt, context_window=eff_ctx, reserve_output_tokens=eff_max_tok)

    if on_status:
        ws_lbl = f" + Web({ws_meta['count']} via {ws_meta['provider']})" if ws_meta["count"] else ""
        on_status(f"Direct Chat -> {prov}/{model} (ctx {eff_ctx:,}{ws_lbl})...")
    if prov == "gemini":
        ok_g, txt_g, meta_g = _direct_chat_gemini(model, msgs, system_prompt, eff_key, eff_max_tok, timeout, cancel_event=cancel_event)
        meta_g = dict(meta_g or {})
        meta_g["web_search"] = ws_meta
        return ok_g, txt_g, meta_g
    if not base_url:
        return False, "Base URL is blank — configure it on the LLMs tab.", {"web_search": ws_meta}

    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    req_body = {"model": model, "messages": msgs, "max_tokens": eff_max_tok, "temperature": 0.4, "stream": False}
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if eff_key and eff_key.lower() != "none":
        headers["Authorization"] = f"Bearer {eff_key}"
    t0 = time.monotonic()
    try:
        code, raw = _http_json_request(endpoint, payload=req_body, headers=headers, timeout=timeout, cancel_event=cancel_event)
        if cancel_event is not None and cancel_event.is_set():
            return False, "Cancelled by user.", {}
        dur_ms = int((time.monotonic() - t0) * 1000)
        if not (200 <= code < 300):
            msg = raw.strip()
            if msg:
                try:
                    j = json.loads(msg)
                    err = j.get("error")
                    msg = (err.get("message") if isinstance(err, dict) else str(err or "")) or msg
                except Exception:
                    pass
            return False, (f"HTTP {code}: {msg}" if msg else f"HTTP {code}"), {}
        doc = json.loads(raw)
        msg_obj = ((doc.get("choices") or [{}])[0].get("message") or {})
        txt = _strip_empty_think_tags(str(msg_obj.get("content") or ""))
        if not txt:
            txt = str(msg_obj.get("reasoning_content") or "").strip()
        usage = doc.get("usage") if isinstance(doc.get("usage"), dict) else {}
        if not txt:
            return False, "Model returned an empty response.", {"duration_ms": dur_ms, "usage": usage, "web_search": ws_meta}
        return True, txt, {"duration_ms": dur_ms, "usage": usage, "provider": prov, "model": model, "web_search": ws_meta}
    except Exception as ex:
        return False, str(ex), {"web_search": ws_meta}


def _abort_http_conn(conn, resp=None) -> None:
    """Shutdown and close the raw socket so a blocked resp.readline() thread unblocks immediately on Windows."""
    import socket as _sock

    socks = []
    if conn is not None and getattr(conn, "sock", None) is not None:
        socks.append(conn.sock)
    raw = getattr(getattr(resp, "fp", None), "raw", None)
    rsock = getattr(raw, "_sock", None)
    if rsock is not None and rsock not in socks:
        socks.append(rsock)
    for s in socks:
        try:
            s.shutdown(_sock.SHUT_RDWR)
        except Exception:
            pass
        try:
            if hasattr(s, "_real_close"):
                s._real_close()
            else:
                s.close()
        except Exception:
            pass
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def _read_openai_sse_stream(resp, conn, *, eff_to: float, show_thinking: bool, on_chunk=None, cancel_event=None) -> tuple[bool, str]:
    """Consume an OpenAI SSE HTTPResponse line-by-line without short socket timeouts (avoids SocketIO poisoning)."""
    import queue as _queue

    # Keep socket timeout at the full idle budget; poll a daemon reader thread's queue for instant cancel & timeout.
    if conn is not None and conn.sock is not None:
        try:
            conn.sock.settimeout(max(float(eff_to), 10.0) + 10.0)
        except Exception:
            pass
    line_q: _queue.Queue[tuple[str, Any]] = _queue.Queue()
    stop_reader = threading.Event()

    def _reader() -> None:
        try:
            while not stop_reader.is_set():
                ln = resp.readline()
                line_q.put(("line", ln))
                if not ln:
                    break
        except Exception as ex:
            if not stop_reader.is_set():
                line_q.put(("err", ex))

    threading.Thread(target=_reader, daemon=True, name="chat-sse-reader").start()
    full_parts: list[str] = []
    think_parts: list[str] = []
    in_think = False
    last_data = time.monotonic()
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                stop_reader.set()
                _abort_http_conn(conn, resp)
                return False, "Cancelled by user."
            try:
                kind, item = line_q.get(timeout=0.25)
            except _queue.Empty:
                if time.monotonic() - last_data >= eff_to:
                    stop_reader.set()
                    _abort_http_conn(conn, resp)
                    return False, f"Timed out after {int(eff_to)}s waiting for model stream."
                continue
            if kind == "err":
                if cancel_event is not None and cancel_event.is_set():
                    return False, "Cancelled by user."
                return False, str(item)
            line = item
            if not line:
                break
            last_data = time.monotonic()
            s = line.decode("utf-8", errors="replace").strip()
            if not s or s.startswith(":") or not s.startswith("data:"):
                continue
            data_s = s[5:].strip()
            if data_s == "[DONE]":
                break
            try:
                obj = json.loads(data_s)
            except Exception:
                continue
            delta = ((obj.get("choices") or [{}])[0].get("delta") or {}) if isinstance(obj.get("choices"), list) and obj["choices"] else {}
            r_tok = str(delta.get("reasoning_content") or delta.get("reasoning") or delta.get("thought") or "")
            if r_tok:
                think_parts.append(r_tok)
                if show_thinking and on_chunk:
                    on_chunk(r_tok, True)
            c_tok = str(delta.get("content") or "")
            if c_tok:
                if not show_thinking:
                    if "<think>" in c_tok:
                        in_think = True
                        c_tok = c_tok.split("<think>", 1)[0]
                    if in_think:
                        if "</think>" in c_tok:
                            in_think = False
                            c_tok = c_tok.split("</think>", 1)[1]
                        else:
                            c_tok = ""
                if c_tok:
                    full_parts.append(c_tok)
                    if on_chunk:
                        on_chunk(c_tok, False)
    finally:
        stop_reader.set()
        _abort_http_conn(conn, resp)
    txt = "".join(full_parts).strip() or "".join(think_parts).strip()
    return (bool(txt), txt or "Model returned an empty response.")


def stream_simple_chat_turn(
    slot: dict,
    messages: list[dict[str, str]],
    *,
    api_key: str = "",
    temperature: float = 0.7,
    max_tokens: int = 4096,
    timeout: float = 120.0,
    cold_load_timeout: float = 480.0,
    show_thinking: bool = True,
    on_chunk=None,
    on_status=None,
    cancel_event=None,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
) -> tuple[bool, str, dict]:
    """Stream one simple OpenAI-compatible (or Gemini) chat turn token-by-token via stdlib http.client."""
    import http.client

    prov = str(slot.get("provider") or "openai").strip().lower()
    model = str(slot.get("model") or "").strip() or "local-model"
    base_url = str(slot.get("base_url") or "").strip().rstrip("/")
    snum = slot.get("slot")
    eff_key = (api_key or "").strip()
    if not eff_key:
        if snum is not None:
            eff_key = get_llm_slot_api_key(int(snum), prov, vault_path=vault_path)
        if not eff_key:
            eff_key = _cline_saved_api_key(prov, data_dir=data_dir)
    t0 = time.monotonic()
    if prov == "gemini":
        if on_status:
            on_status(f"Chat UI -> Gemini/{model}...")
        ok_g, txt_g, meta_g = _direct_chat_gemini(model, messages, "", eff_key, int(max_tokens or 4096), timeout, cancel_event=cancel_event)
        if ok_g and txt_g and on_chunk:
            on_chunk(txt_g, False)
        return ok_g, txt_g, meta_g
    if not base_url:
        return False, "Base URL is blank — configure it on the LLMs tab.", {}

    load_info = get_model_load_state(slot, model, api_key=eff_key, timeout=1.5)
    is_cold = bool(
        str(slot.get("tier") or "Local").strip() != "Cloud"
        and load_info.get("online")
        and load_info.get("available")
        and str(load_info.get("state") or "") in ("unloaded", "loading")
    )
    eff_to = max(float(timeout), float(cold_load_timeout)) if is_cold else float(timeout)
    if on_status:
        on_status(f"Loading {model} on {slot.get('name') or base_url}..." if is_cold else f"Streaming from {slot.get('name') or prov}/{model}...")

    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    parsed = urllib.parse.urlparse(endpoint)
    host, is_https = (parsed.hostname or "127.0.0.1"), (parsed.scheme.lower() == "https")
    port = parsed.port or (443 if is_https else 80)
    path = (parsed.path or "/v1/chat/completions") + (f"?{parsed.query}" if parsed.query else "")
    payload = {
        "model": model,
        "messages": [{"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")} for m in messages],
        "stream": True,
        "temperature": float(temperature),
        "max_tokens": int(max_tokens or 4096),
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream, application/json", "Content-Length": str(len(raw))}
    if eff_key and eff_key.lower() != "none":
        headers["Authorization"] = f"Bearer {eff_key}"
    conn: http.client.HTTPConnection | None = None
    try:
        conn = http.client.HTTPSConnection(host, port, timeout=8.0) if is_https else http.client.HTTPConnection(host, port, timeout=8.0)
        conn.connect()
        if conn.sock is not None:
            conn.sock.settimeout(eff_to)
        conn.request("POST", path, body=raw, headers=headers)
        resp = conn.getresponse()
        status = int(resp.status)
        if not (200 <= status < 300):
            err_raw = resp.read(4096).decode("utf-8", errors="replace").strip()
            return False, (f"HTTP {status}: {err_raw[:400]}" if err_raw else f"HTTP {status}"), {}
        ctype = (resp.getheader("Content-Type") or "").lower()
        if "text/event-stream" not in ctype and "application/json" in ctype:
            doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            txt = str(((doc.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
            if not show_thinking:
                txt = _strip_empty_think_tags(txt)
            if txt and on_chunk:
                on_chunk(txt, False)
            return bool(txt), (txt or "Model returned an empty response."), {"duration_ms": int((time.monotonic() - t0) * 1000), "model": model}
        ok_s, txt_s = _read_openai_sse_stream(resp, conn, eff_to=eff_to, show_thinking=show_thinking, on_chunk=on_chunk, cancel_event=cancel_event)
        return ok_s, txt_s, {"duration_ms": int((time.monotonic() - t0) * 1000), "model": model, "provider": prov}
    except Exception as ex:
        return False, str(ex), {"duration_ms": int((time.monotonic() - t0) * 1000)}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


PROTOCOL_DEFAULT_PORTS: dict[str, int] = {
    "http": 80,
    "https": 443,
    "ssh": 22,
    "ssh-dpapi": 22,
    "ssh-key": 22,
    "winrm": 5985,
    "rdp": 3389,
    "local": 0,
}


def resolve_workspace_endpoint(ws: dict[str, Any] | None) -> dict[str, Any]:
    """Resolve effective (protocol, host, port, effective_url), strictly honoring any custom port override."""
    w = dict(ws or {})
    proto = str(w.get("protocol") or "local").strip().lower() or "local"
    host = str(w.get("host") or "").strip()
    raw_url = str(w.get("url") or w.get("uri_or_path") or "").strip()
    try:
        explicit_port = max(0, min(65535, int(w.get("port") or 0)))
    except (ValueError, TypeError):
        explicit_port = 0

    parsed = urllib.parse.urlparse(raw_url) if raw_url.lower().startswith(("http://", "https://")) else None
    if parsed is not None:
        url_scheme = (parsed.scheme or "http").lower()
        if proto not in ("http", "https"):
            proto = url_scheme
        url_host = parsed.hostname or host or "127.0.0.1"
        url_port = parsed.port or 0
        eff_port = explicit_port if explicit_port > 0 else (url_port if url_port > 0 else PROTOCOL_DEFAULT_PORTS.get(proto, 80))
        default_for_scheme = 443 if proto == "https" else 80
        netloc = f"{url_host}:{eff_port}" if eff_port and eff_port != default_for_scheme else url_host
        path_q = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        eff_url = f"{proto}://{netloc}{path_q}"
        return {"protocol": proto, "host": url_host, "port": eff_port, "effective_url": eff_url, "is_http": True}

    eff_host = host or "127.0.0.1"
    eff_port = explicit_port if explicit_port > 0 else PROTOCOL_DEFAULT_PORTS.get(proto, 0)
    if proto in ("http", "https"):
        default_for_scheme = 443 if proto == "https" else 80
        netloc = f"{eff_host}:{eff_port}" if eff_port and eff_port != default_for_scheme else eff_host
        return {"protocol": proto, "host": eff_host, "port": eff_port, "effective_url": f"{proto}://{netloc}/", "is_http": True}
    return {"protocol": proto, "host": eff_host, "port": eff_port, "effective_url": raw_url, "is_http": False}


def check_test_folder(folder_path: str | Path) -> dict[str, Any]:
    """Check / Test whether the application can access (exists, read, write) a local folder."""
    raw = str(folder_path or "").strip()
    if not raw:
        return {"ok": False, "kind": "folder", "path": "", "readable": False, "writable": False, "item_count": 0, "summary": "[FAIL] Folder path is blank."}
    p = Path(raw)
    if not p.exists():
        return {"ok": False, "kind": "folder", "path": raw, "readable": False, "writable": False, "item_count": 0, "summary": f"[FAIL] Folder does not exist: {raw}"}
    if not p.is_dir():
        return {"ok": False, "kind": "folder", "path": raw, "readable": False, "writable": False, "item_count": 0, "summary": f"[FAIL] Path is not a directory: {raw}"}
    try:
        items = list(os.listdir(p))
        readable = True
    except OSError as ex:
        return {"ok": False, "kind": "folder", "path": raw, "readable": False, "writable": False, "item_count": 0, "summary": f"[FAIL] Cannot read folder '{p.name}': {ex}"}
    writable = False
    probe = p / f".hub_access_probe_{os.getpid()}.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        writable = True
    except OSError:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
    mode_lbl = "read/write OK" if writable else "read-only"
    return {
        "ok": True,
        "kind": "folder",
        "path": str(p),
        "readable": readable,
        "writable": writable,
        "item_count": len(items),
        "summary": f"[PASS] Folder accessible ({mode_lbl}, {len(items)} item(s)): {p.name or str(p)}",
    }


def _tcp_probe(host: str, port: int, timeout: float = 2.5) -> tuple[bool, int, str]:
    import socket
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True, int((time.monotonic() - t0) * 1000), ""
    except OSError as ex:
        return False, int((time.monotonic() - t0) * 1000), str(ex)


def check_test_workspace(ws: dict[str, Any] | None, *, timeout: float = 3.0) -> dict[str, Any]:
    """Check / Test whether the application can connect to / access a Workspace (honoring custom overridden ports)."""
    import http.client
    import ssl

    w = dict(ws or {})
    ep = resolve_workspace_endpoint(w)
    proto, host, port, eff_url = ep["protocol"], ep["host"], int(ep["port"] or 0), ep["effective_url"]
    name = str(w.get("name") or host or "Workspace").strip()
    details: list[str] = []
    ok_conn = True

    if ep["is_http"] and eff_url:
        parsed = urllib.parse.urlparse(eff_url)
        h_host = parsed.hostname or host
        is_https = parsed.scheme.lower() == "https"
        h_port = parsed.port or (443 if is_https else 80)
        h_path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        t0 = time.monotonic()
        conn = None
        try:
            if is_https:
                conn = http.client.HTTPSConnection(h_host, h_port, timeout=timeout, context=ssl._create_unverified_context())
            else:
                conn = http.client.HTTPConnection(h_host, h_port, timeout=timeout)
            conn.request("HEAD", h_path, headers={"User-Agent": "AI-Primer-Agent/1.0"})
            st = int(conn.getresponse().status)
            ms = int((time.monotonic() - t0) * 1000)
            ok_conn = st < 500
            details.append(f"{'OK' if ok_conn else 'ERR'} {eff_url} -> HTTP {st} ({ms}ms)")
        except Exception as ex:
            ok_conn = False
            details.append(f"ERR {eff_url}: {ex}")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
    elif proto == "local" or host.lower() in ("127.0.0.1", "localhost", "::1"):
        if port > 0:
            ok_p, ms, err_p = _tcp_probe("127.0.0.1", port, timeout=timeout)
            ok_conn = ok_p
            details.append(f"{'OK' if ok_p else 'ERR'} localhost:{port} ({ms}ms)" + (f" — {err_p}" if err_p else ""))
        else:
            details.append("OK localhost reachable (local OS)")
    else:
        if port <= 0:
            port = PROTOCOL_DEFAULT_PORTS.get(proto, 22)
        ok_p, ms, err_p = _tcp_probe(host, port, timeout=timeout)
        ok_conn = ok_p
        details.append(f"{'OK' if ok_p else 'ERR'} {host}:{port} ({proto}, {ms}ms)" + (f" — {err_p}" if err_p else ""))

    fld_ok = True
    for fld in (w.get("folders") or []):
        fs = str(fld).strip()
        if fs:
            fr = check_test_folder(fs)
            details.append(fr["summary"])
            if not fr["ok"]:
                fld_ok = False
    svc_ok = True
    for conn in (w.get("connections") or []):
        if isinstance(conn, dict) and int(conn.get("port") or 0) > 0:
            cp = int(conn["port"])
            ch = "127.0.0.1" if (proto == "local" or host.lower() in ("localhost", "127.0.0.1")) else host
            ok_c, ms_c, err_c = _tcp_probe(ch, cp, timeout=min(timeout, 2.0))
            details.append(f"{'OK' if ok_c else 'ERR'} Connection {conn.get('name') or cp} ({ch}:{cp}, {ms_c}ms)" + (f" — {err_c}" if err_c else ""))
            if not ok_c:
                svc_ok = False
    for svc in (w.get("services") or []):
        if isinstance(svc, dict) and int(svc.get("port") or 0) > 0:
            sp = int(svc["port"])
            sh = "127.0.0.1" if (proto == "local" or host.lower() in ("localhost", "127.0.0.1")) else host
            ok_s, ms_s, err_s = _tcp_probe(sh, sp, timeout=min(timeout, 2.0))
            details.append(f"{'OK' if ok_s else 'ERR'} Service {svc.get('name') or sp} ({sh}:{sp}, {ms_s}ms)" + (f" — {err_s}" if err_s else ""))
            if not ok_s:
                svc_ok = False

    overall_ok = bool(ok_conn and fld_ok and svc_ok)
    ep_lbl = eff_url if ep["is_http"] else (f"{host}:{port}" if port > 0 else host)
    return {
        "ok": overall_ok,
        "kind": "workspace",
        "name": name,
        "endpoint": ep,
        "details": details,
        "summary": f"{'[PASS]' if overall_ok else '[FAIL]'} Workspace '{name}' ({ep_lbl}) — {details[0] if details else 'checked'}",
    }


def check_test_task(
    task: dict[str, Any],
    *,
    project_dir: str = "",
    workspace: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check / Test a Task using explicit 'How to Check / Test' criteria or implicit wording from the Task."""
    title = str(task.get("title") or "Untitled Task").strip()
    desc = str(task.get("description") or "").strip()
    explicit = str(task.get("check_test") or task.get("how_to_check_test") or task.get("comments") or task.get("notes") or "").strip()
    mode = "explicit" if explicit else "implicit"
    criteria_text = explicit if explicit else (desc or title)

    pdir = str(project_dir or task.get("project_folder") or "").strip()
    folder_checks: list[dict[str, Any]] = []
    if pdir:
        folder_checks.append(check_test_folder(pdir))
    for fld in (task.get("folders") or []):
        fs = str(fld).strip()
        if fs and fs != pdir:
            folder_checks.append(check_test_folder(fs))

    ws_check = check_test_workspace(workspace) if isinstance(workspace, dict) and (workspace.get("host") or workspace.get("url")) else None
    env_ok = all(fc["ok"] for fc in folder_checks) and (True if ws_check is None else bool(ws_check["ok"]))

    prompt_lines = [
        f"Run a focused Check / Test verification for Task '{title}'.",
        f"- Check Criteria Source: {mode.upper()} ({'user-provided How to Check / Test' if mode == 'explicit' else 'implicit from Task wording'}).",
        f"- Criteria: {criteria_text}",
    ]
    if pdir:
        prompt_lines.append(f"- Project Folder: {pdir}")
    prompt_lines.append("Execute concrete checks/tests against the workspace and report PASS or FAIL with exact evidence.")
    prompt = "\n".join(prompt_lines)
    mode_lbl = "explicit Check/Test criteria" if mode == "explicit" else "implicit Task wording"
    fail_parts = [fc["summary"] for fc in folder_checks if not fc["ok"]]
    if ws_check and not ws_check["ok"]:
        fail_parts.append(ws_check["summary"])
    summary = (
        f"[PASS] Ready to test '{title}' ({mode_lbl}; {len(folder_checks)} folder(s) accessible)"
        if env_ok
        else f"[FAIL] Pre-check failed for '{title}': {'; '.join(fail_parts)}"
    )
    return {
        "ok": env_ok,
        "kind": "task",
        "title": title,
        "criteria_mode": mode,
        "criteria_text": criteria_text,
        "folder_checks": folder_checks,
        "workspace_check": ws_check,
        "prompt": prompt,
        "summary": summary,
    }


def _sessions_db_path(data_dir: Path | None = None) -> Path:
    return sb.cline_data_dir(data_dir) / "db" / "sessions.db"


TASK_CLINE_SESSION_DIRNAME = "cline_session"
set_task_cline_session_id_db = db.set_task_cline_session_id
save_task_cline_session_blob_db = db.save_task_cline_session_blob
load_task_cline_session_blob_db = db.load_task_cline_session_blob
clear_task_cline_session_blob_db = db.clear_task_cline_session_blob
set_project_properties_db = db.set_project_properties
get_custom_project_types_db = db.get_custom_project_types
add_custom_project_type_db = db.add_custom_project_type


def get_deployed_capabilities(*args, **kwargs):
    import cline as _hcap
    return _hcap.get_deployed_capabilities(*args, **kwargs)


def filter_capabilities_for_selection(*args, **kwargs):
    import cline as _hcap
    return _hcap.filter_capabilities_for_selection(*args, **kwargs)


def capability_friendly_label(kind: str, canonical: str) -> str:
    import cline as _hcap
    return _hcap.friendly_label(kind, canonical)


def capability_canonical_name(kind: str, label_or_canonical: str, catalog=None) -> str:
    import cline as _hcap
    return _hcap.canonical_name(kind, label_or_canonical, catalog=catalog)


def list_catalog_assets(*args, **kwargs):
    import cline as _hcap
    return _hcap.list_catalog_assets(*args, **kwargs)


def attach_or_request_capability(*args, **kwargs):
    import cline as _hcap
    return _hcap.attach_or_request_capability(*args, **kwargs)


def _count_session_messages(messages_file: Path) -> int:
    if not messages_file.is_file():
        return 0
    try:
        doc = json.loads(messages_file.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(doc, list):
            return len(doc)
        if isinstance(doc, dict) and isinstance(doc.get("messages"), list):
            return len(doc["messages"])
    except Exception:
        pass
    return 0


def get_task_cline_session_info(
    task_dir: str | Path, *, task_id: int | None = None, db_path: Path | None = None,
) -> dict:
    """Read-only summary of a Task's stored Cline session (SQLite tasks.cline_session_blob first, disk fallback)."""
    try:
        db_bundle = load_task_cline_session_blob_db(
            task_id=task_id, task_dir=str(task_dir or ""), db_path=db_path,
        )
        if isinstance(db_bundle, dict) and str(db_bundle.get("session_id") or "").strip():
            return {
                "has_session": True,
                "session_id": str(db_bundle["session_id"]).strip(),
                "message_count": int(db_bundle.get("message_count") or 0),
                "saved_at": str(db_bundle.get("saved_at") or ""),
                "source": "db",
            }
    except Exception:
        pass
    if not task_dir:
        return {"has_session": False, "session_id": "", "message_count": 0, "saved_at": ""}
    tdir = Path(task_dir)
    sdir = tdir / TASK_CLINE_SESSION_DIRNAME
    meta_f = sdir / "session_meta.json"
    if meta_f.is_file():
        try:
            meta = json.loads(meta_f.read_text(encoding="utf-8", errors="ignore"))
            sid = str(meta.get("session_id") or "").strip()
            if sid:
                m_cnt = int(meta.get("message_count") or 0) or _count_session_messages(sdir / f"{sid}.messages.json")
                return {
                    "has_session": True, "session_id": sid,
                    "message_count": m_cnt, "saved_at": str(meta.get("saved_at") or ""),
                    "source": "disk",
                }
        except Exception:
            pass
    tj = tdir / "task.json"
    if tj.is_file():
        try:
            tdoc = json.loads(tj.read_text(encoding="utf-8-sig", errors="ignore"))
            sid = str(tdoc.get("cline_session_id") or "").strip()
            if sid:
                return {"has_session": True, "session_id": sid, "message_count": 0, "saved_at": "", "source": "disk"}
        except Exception:
            pass
    return {"has_session": False, "session_id": "", "message_count": 0, "saved_at": ""}


def _find_latest_session_row_for_cwd(
    sessions_db: Path, *, session_id: str = "", cwd: str = "", min_updated_at: str = "",
) -> dict | None:
    if not sessions_db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{sessions_db}?mode=ro", uri=True, timeout=1.5)
        con.row_factory = sqlite3.Row
        try:
            if session_id:
                row = con.execute("SELECT * FROM sessions WHERE session_id=? LIMIT 1", (session_id,)).fetchone()
                return dict(row) if row else None
            rows = con.execute("SELECT * FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT 25").fetchall()
            norm_cwd = str(Path(cwd)).lower().rstrip("\\/") if cwd else ""
            for r in rows:
                rd = dict(r)
                if norm_cwd and str(rd.get("cwd") or "").lower().rstrip("\\/") != norm_cwd:
                    continue
                if min_updated_at and str(rd.get("updated_at") or "") < min_updated_at:
                    continue
                return rd
        finally:
            con.close()
    except Exception:
        return None
    return None


def save_task_cline_session(
    task_dir: str | Path,
    session_id: str = "",
    *,
    task_id: int | None = None,
    cwd: str = "",
    min_updated_at: str = "",
    data_dir: Path | None = None,
    db_path: Path | None = None,
    archive_existing: bool = False,
) -> dict:
    """Snapshot a Cline session into SQLite tasks.cline_session_blob (primary) and mirror to <task_dir>\\cline_session\\."""
    if not task_dir and task_id is None:
        return {"ok": False, "session_id": "", "message_count": 0, "error": "Missing task_dir and task_id"}
    tdir = Path(task_dir) if task_dir else None
    base_data = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    sdb = base_data / "db" / "sessions.db"
    sid = str(session_id or "").strip()
    row = _find_latest_session_row_for_cwd(sdb, session_id=sid, cwd=cwd, min_updated_at=min_updated_at)
    if not sid and row:
        sid = str(row.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "session_id": "", "message_count": 0, "error": "No matching Cline session found"}

    src_dir = base_data / "sessions" / sid
    file_contents: dict[str, str] = {}
    src_files: list[Path] = []
    if src_dir.is_dir():
        src_files = [f for f in src_dir.iterdir() if f.is_file()]
    elif row:
        for pk in ("transcript_path", "messages_path"):
            p_str = str(row.get(pk) or "").strip()
            if p_str and Path(p_str).is_file():
                src_files.append(Path(p_str))
    for sf in src_files:
        try:
            file_contents[sf.name] = sf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass

    copied_files = sorted(file_contents.keys())
    dst_dir_str = ""
    if tdir is not None:
        tdir.mkdir(parents=True, exist_ok=True)
        dst_dir = tdir / TASK_CLINE_SESSION_DIRNAME
        dst_dir_str = str(dst_dir)
        if archive_existing and dst_dir.is_dir():
            old_meta = dst_dir / "session_meta.json"
            if old_meta.is_file():
                try:
                    old_sid = str(json.loads(old_meta.read_text(encoding="utf-8", errors="ignore")).get("session_id") or "")
                except Exception:
                    old_sid = ""
                if old_sid and old_sid != sid:
                    arch = dst_dir / f"archive_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
                    arch.mkdir(parents=True, exist_ok=True)
                    for f in list(dst_dir.iterdir()):
                        if f.is_file():
                            shutil.move(str(f), str(arch / f.name))
        dst_dir.mkdir(parents=True, exist_ok=True)
        for sf in src_files:
            try:
                shutil.copy2(sf, dst_dir / sf.name)
            except OSError:
                pass

    msg_count = _count_session_messages(src_dir / f"{sid}.messages.json")
    if not msg_count and tdir is not None:
        msg_count = _count_session_messages(tdir / TASK_CLINE_SESSION_DIRNAME / f"{sid}.messages.json")
    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    meta = {
        "schema_version": 2, "session_id": sid, "saved_at": now_iso,
        "message_count": msg_count, "cwd": str(cwd or (row or {}).get("cwd") or ""),
        "files": copied_files, "db_row": dict(row) if row else {},
    }
    db_bundle = dict(meta)
    db_bundle["file_contents"] = file_contents
    saved_to_db = False
    try:
        saved_to_db = bool(
            save_task_cline_session_blob_db(
                task_id=task_id, task_dir=str(tdir or ""), session_id=sid,
                payload=db_bundle, db_path=db_path,
            )
        )
    except Exception:
        saved_to_db = False

    if tdir is not None:
        (tdir / TASK_CLINE_SESSION_DIRNAME / "session_meta.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8",
        )
        tj = tdir / "task.json"
        if tj.is_file():
            try:
                tdoc = json.loads(tj.read_text(encoding="utf-8-sig"))
                if isinstance(tdoc, dict) and tdoc.get("cline_session_id") != sid:
                    tdoc["cline_session_id"] = sid
                    tj.write_text(json.dumps(tdoc, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
    return {
        "ok": True, "session_id": sid, "message_count": msg_count,
        "session_dir": dst_dir_str, "files": copied_files, "saved_to_db": saved_to_db,
    }


def archive_task_cline_session(task_dir: str | Path) -> str:
    """Move an existing <task_dir>\\cline_session\\ snapshot into an archive_<ts> subfolder so a fresh session starts cleanly."""
    if not task_dir:
        return ""
    sdir = Path(task_dir) / TASK_CLINE_SESSION_DIRNAME
    if not sdir.is_dir():
        return ""
    files = [f for f in sdir.iterdir() if f.is_file()]
    if not files:
        return ""
    arch = sdir / f"archive_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    arch.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.move(str(f), str(arch / f.name))
    return str(arch)


def _hydrate_cline_session_bundle(
    meta: dict,
    *,
    file_contents: dict[str, str],
    disk_sdir: Path | None,
    target_cwd: str,
    base_data: Path,
) -> tuple[bool, int]:
    """Write session JSON files & upsert sessions.db row inside isolated portable Cline data."""
    sid = str(meta.get("session_id") or "").strip()
    dst_sess_dir = base_data / "sessions" / sid
    dst_sess_dir.mkdir(parents=True, exist_ok=True)
    hydrated = False
    if file_contents:
        for fname, text in file_contents.items():
            if not fname or fname == "session_meta.json" or "/" in fname or "\\" in fname:
                continue
            try:
                (dst_sess_dir / fname).write_text(str(text), encoding="utf-8")
                hydrated = True
            except OSError:
                pass
    elif disk_sdir is not None and disk_sdir.is_dir():
        for f in disk_sdir.iterdir():
            if not f.is_file() or f.name == "session_meta.json":
                continue
            dst_f = dst_sess_dir / f.name
            try:
                if (not dst_f.exists()) or f.stat().st_mtime > dst_f.stat().st_mtime:
                    shutil.copy2(f, dst_f)
                    hydrated = True
            except OSError:
                pass

    eff_cwd = str(target_cwd or meta.get("cwd") or "")
    sdb = base_data / "db" / "sessions.db"
    db_row = dict(meta.get("db_row") or {})
    if sdb.is_file() and db_row:
        try:
            con = sqlite3.connect(str(sdb), timeout=2.0)
            try:
                cols = [str(r[1]) for r in con.execute("PRAGMA table_info(sessions)").fetchall()]
                if cols:
                    t_path, m_path = str(dst_sess_dir / f"{sid}.json"), str(dst_sess_dir / f"{sid}.messages.json")
                    if eff_cwd:
                        db_row["cwd"] = eff_cwd
                        db_row["workspace_root"] = eff_cwd
                    db_row["session_id"] = sid
                    if Path(t_path).is_file():
                        db_row["transcript_path"] = t_path
                    if Path(m_path).is_file():
                        db_row["messages_path"] = m_path
                    use_cols = [c for c in cols if c in db_row]
                    if "session_id" in use_cols:
                        ph = ", ".join("?" for _ in use_cols)
                        cn = ", ".join(f'"{c}"' for c in use_cols)
                        con.execute(f"INSERT OR REPLACE INTO sessions ({cn}) VALUES ({ph})", tuple(db_row[c] for c in use_cols))
                        con.commit()
                        hydrated = True
            finally:
                con.close()
        except Exception:
            pass

    msg_count = _count_session_messages(dst_sess_dir / f"{sid}.messages.json") or int(meta.get("message_count") or 0)
    return hydrated, msg_count


def load_task_cline_session(
    task_dir: str | Path,
    *,
    task_id: int | None = None,
    target_cwd: str = "",
    data_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict:
    """Hydrate a Task's stored Cline session from SQLite tasks.cline_session_blob (primary) or legacy <task_dir>\\cline_session\\."""
    if not task_dir and task_id is None:
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}
    base_data = Path(data_dir) if data_dir is not None else portable_cline_data_dir()

    # 1. Primary source: SQLite tasks.cline_session_blob
    db_bundle = None
    try:
        db_bundle = load_task_cline_session_blob_db(
            task_id=task_id, task_dir=str(task_dir or ""), db_path=db_path,
        )
    except Exception:
        db_bundle = None
    if isinstance(db_bundle, dict) and str(db_bundle.get("session_id") or "").strip():
        sid = str(db_bundle["session_id"]).strip()
        fc = db_bundle.get("file_contents") if isinstance(db_bundle.get("file_contents"), dict) else {}
        hydrated, msg_count = _hydrate_cline_session_bundle(
            db_bundle, file_contents=fc, disk_sdir=None, target_cwd=target_cwd, base_data=base_data,
        )
        return {"ok": True, "session_id": sid, "message_count": msg_count, "hydrated": hydrated, "source": "db"}

    # 2. Fallback: legacy <task_dir>\cline_session\ (back-fills SQLite blob automatically)
    if not task_dir:
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}
    tdir = Path(task_dir)
    sdir = tdir / TASK_CLINE_SESSION_DIRNAME
    meta_f = sdir / "session_meta.json"
    if not meta_f.is_file():
        info = get_task_cline_session_info(tdir, task_id=task_id, db_path=db_path)
        if info["has_session"]:
            return {"ok": True, "session_id": info["session_id"], "message_count": info["message_count"], "hydrated": False, "source": info.get("source", "disk")}
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}
    try:
        meta = json.loads(meta_f.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}
    sid = str(meta.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}

    disk_files: dict[str, str] = {}
    for f in sdir.iterdir():
        if f.is_file() and f.name != "session_meta.json":
            try:
                disk_files[f.name] = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
    hydrated, msg_count = _hydrate_cline_session_bundle(
        meta, file_contents=disk_files, disk_sdir=sdir, target_cwd=target_cwd, base_data=base_data,
    )
    if disk_files:
        try:
            backfill = dict(meta)
            backfill["schema_version"] = 2
            backfill["file_contents"] = disk_files
            save_task_cline_session_blob_db(
                task_id=task_id, task_dir=str(tdir), session_id=sid, payload=backfill, db_path=db_path,
            )
        except Exception:
            pass
    return {"ok": True, "session_id": sid, "message_count": msg_count, "hydrated": hydrated, "source": "disk"}


_RESOLVED_ISSUE_STATUSES: frozenset[str] = frozenset({
    "closed", "completed", "done", "resolved", "removed", "deleted",
})
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_TERM_NOISE_RE = re.compile(r"[█▓▒░▄▀■▪●⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏]+")
_ROUTE_PREFIX_RE = re.compile(
    r"^(?:available server task|fast local task|sticky local kv-cache task|"
    r"context-escalated task(?:\s*\([^)]*\))?|"
    r"secret in tool output(?:\s*\([^)]*\))?\s*kept private|"
    r"sensitive prompt kept private|large-prompt cloud task|"
    r"override @\w+(?:\s*\([^)]*\))?)\s*",
    re.I,
)
_ISSUE_STOPWORDS: frozenset[str] = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "to", "of", "in",
    "on", "at", "for", "from", "by", "with", "as", "or", "and", "that", "this",
    "it", "not", "no", "has", "have", "had", "into", "while", "when", "after",
    "before", "during", "error", "err", "warning", "exception", "task", "llm",
})
_ISSUE_FAMILY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("timeout", re.compile(r"\b(?:timed?\s*out|timeout|upstream\s+silent\s+for|deadline\s+exceeded)\b", re.I)),
    ("conn_reset", re.compile(r"(?:winerror\s*10054|econnreset|connection\s+reset|forcibly\s+closed|broken\s+pipe|remote\s+end\s+closed)", re.I)),
    ("conn_refused", re.compile(r"(?:winerror\s*10061|econnrefused|connection\s+refused|unreachable|failed\s+to\s+establish\s+a\s+new\s+connection)", re.I)),
    ("stream_incomplete", re.compile(r"(?:response\s+stream\s+ended\s+without\s+a\s+finish\s+reason|stream\s+ended\s+unexpectedly|incomplete\s+chunked\s+read|premature\s+eof)", re.I)),
    ("ctx_overflow", re.compile(r"(?:exceeds\s+the\s+available\s+context|context_length_exceeded|maximum\s+context\s+length|context\s+window\s+exceeded|prompt\s+is\s+too\s+long)", re.I)),
    ("oom", re.compile(r"(?:out\s+of\s+memory|insufficient\s+memory|failed\s+to\s+allocate|cuda\s+out\s+of\s+memory)", re.I)),
    ("model_load", re.compile(r"(?:failed\s+to\s+load\s+model|model\s+not\s+found|model\s+unavailable|no\s+model\s+currently\s+running)", re.I)),
    ("auth", re.compile(r"(?:\bhttp\s*40[13]\b|unauthorized|invalid\s+api\s+key|authentication\s+failed|permission\s+denied)", re.I)),
    ("rate_limit", re.compile(r"(?:\bhttp\s*429\b|rate\s*limit|quota\s+exceeded|too\s+many\s+requests)", re.I)),
    ("tls", re.compile(r"(?:certificate\s+verify\s+failed|ssl\s*error|tls\s+handshake|ssl:)", re.I)),
    ("dns", re.compile(r"(?:getaddrinfo\s+failed|name\s+or\s+service\s+not\s+known|nodename\s+nor\s+servname)", re.I)),
    ("json_parse", re.compile(r"(?:jsondecodeerror|invalid\s+json|expecting\s+value\s+line)", re.I)),
    ("db_lock", re.compile(r"(?:database\s+is\s+locked|sqlite.*locked)", re.I)),
)


@dataclass(frozen=True, slots=True)
class IssueSignature:
    """Normalized multi-signal fingerprint of an automated Issue for tolerant deduplication."""
    source: str
    core_text: str
    tokens: frozenset[str]
    ngrams: frozenset[str]
    codes: frozenset[str]
    families: frozenset[str]


@dataclass(frozen=True, slots=True)
class IssueMatchResult:
    """Outcome of comparing two IssueSignatures."""
    matched: bool
    score: float
    reason: str


def _clean_issue_display_text(text: str) -> str:
    """Strip ANSI escape sequences and trailing terminal cursor glyphs while preserving readable text."""
    s = _ANSI_ESCAPE_RE.sub("", str(text or ""))
    s = _TERM_NOISE_RE.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def _extract_raw_error_body(error_message: str, title: str = "") -> str:
    """Extract the most informative error text from a raw message, DB description, or issue title."""
    txt = str(error_message or "").strip()
    if "Error Details:" in txt:
        txt = txt.split("Error Details:", 1)[1].strip()
    elif "## Error / Failure Details" in txt:
        part = txt.split("## Error / Failure Details", 1)[1]
        m_blk = re.search(r"```(?:text)?\s*(.*?)```", part, re.S)
        if m_blk:
            txt = m_blk.group(1).strip()
    if not txt and title:
        t = re.sub(r"^\[[^\]]+\]\s*[a-z0-9_.-]+:\s*", "", str(title).strip(), flags=re.I)
        txt = re.sub(r"\s*\(\d+\)\s*$", "", t).strip()
    return _clean_issue_display_text(txt)


def _stem_token(tok: str) -> str:
    if len(tok) > 5 and tok.endswith("ing"):
        return tok[:-3]
    if len(tok) > 4 and tok.endswith("ed"):
        return tok[:-2]
    if len(tok) > 4 and tok.endswith("es"):
        return tok[:-2]
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def extract_issue_signature(
    error_message: str,
    *,
    source: str = "",
    title: str = "",
) -> IssueSignature:
    """Build a volatile-stripped, multi-signal IssueSignature tolerant of small wording differences."""
    src = re.sub(r"[^a-z0-9_]+", "_", str(source or "").strip().lower()).strip("_")
    raw = _extract_raw_error_body(error_message, title=title)
    unwrapped = re.sub(r"\[(?:tool secrets redacted|archived [^\]]+|compacted [^\]]+)\]", " ", raw, flags=re.I).strip()
    m_rt = _ROUTE_PREFIX_RE.match(unwrapped)
    if m_rt:
        rem = unwrapped[m_rt.end():].strip()
        if rem.startswith("(") and rem.endswith(")") and len(rem) > 2:
            rem = rem[1:-1].strip()
        elif rem.startswith("(") and rem.endswith(("..", "...")):
            rem = rem[1:].rstrip(".").strip()
        if rem:
            unwrapped = rem
    unwrapped = re.sub(r"^(?:(?:error|exception|warning|auto-router|llm\s*\d+\s*(?:error)?)\s*:\s*)+", "", unwrapped, flags=re.I).strip()

    codes: set[str] = set()
    for m in re.finditer(r"\bwinerror\s*(\d+)\b", unwrapped, re.I):
        codes.add(f"winerror:{m.group(1)}")
    for m in re.finditer(r"\berrno\s*(\d+)\b", unwrapped, re.I):
        codes.add(f"errno:{m.group(1)}")
    for m in re.finditer(r"\b(?:http|status(?:\s+code)?)\s*[:=]?\s*([45]\d{2})\b", unwrapped, re.I):
        codes.add(f"http:{m.group(1)}")
    for m in re.finditer(r"\bexit(?:ed)?(?:\s+with)?(?:\s+code)?\s*[:=]?\s*(\d+)\b", unwrapped, re.I):
        codes.add(f"exit:{m.group(1)}")
    families = {fam for fam, rx in _ISSUE_FAMILY_PATTERNS if rx.search(unwrapped) or rx.search(raw)}

    norm = unwrapped.lower()
    norm = re.sub(r"\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}:\d{2}(?:\.\d+)?z?", " ", norm)
    norm = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", norm)
    norm = re.sub(r"https?://\S+", " ", norm)
    norm = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b", " ", norm)
    norm = re.sub(r"[a-z]:\\[^\s\"'`]+", " ", norm)
    norm = re.sub(r"\b0x[0-9a-f]+\b|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\b[0-9a-f]{16,}\b", " ", norm)
    norm = re.sub(r"~?\b\d[\d,]*(?:\.\d+)?\s*(?:ms|s|sec|secs|seconds|tok|tokens|kb|mb|gb|bytes?)\b", " ", norm)
    norm = re.sub(r"\(\s*\d+\s*\)\s*$", " ", norm)
    norm = re.sub(r"(?<!winerror\s)(?<!errno\s)(?<!http\s)\b\d+\b", " ", norm)
    norm = re.sub(r"\.{2,}", " ", norm)
    norm = re.sub(r"[^a-z0-9]+", " ", norm)
    core_text = re.sub(r"\s+", " ", norm).strip()

    raw_toks = [_stem_token(t) for t in core_text.split() if len(t) >= 2]
    filtered = [t for t in raw_toks if t not in _ISSUE_STOPWORDS]
    tok_set = frozenset(filtered if filtered else raw_toks)
    compact = f" {core_text} "
    ngrams = frozenset(compact[i:i + 3] for i in range(max(0, len(compact) - 2))) if core_text else frozenset()
    return IssueSignature(source=src, core_text=core_text, tokens=tok_set, ngrams=ngrams, codes=frozenset(codes), families=frozenset(families))


def compare_issue_signatures(sig_a: IssueSignature, sig_b: IssueSignature) -> IssueMatchResult:
    """Determine whether two IssueSignatures represent the same underlying issue (tolerant of small wording changes)."""
    a_by_kind: dict[str, set[str]] = {}
    b_by_kind: dict[str, set[str]] = {}
    for c in sig_a.codes:
        k, _, v = c.partition(":")
        a_by_kind.setdefault(k, set()).add(v)
    for c in sig_b.codes:
        k, _, v = c.partition(":")
        b_by_kind.setdefault(k, set()).add(v)
    for k in a_by_kind.keys() & b_by_kind.keys():
        if not (a_by_kind[k] & b_by_kind[k]):
            return IssueMatchResult(False, 0.0, f"conflicting_{k}_code")
    if sig_a.families and sig_b.families and not (sig_a.families & sig_b.families):
        return IssueMatchResult(False, 0.0, "different_error_family")

    same_source = (not sig_a.source) or (not sig_b.source) or (sig_a.source == sig_b.source)
    if sig_a.core_text and sig_a.core_text == sig_b.core_text:
        return IssueMatchResult(True, 1.0, "exact_normalized_core")

    min_tok = min(len(sig_a.tokens), len(sig_b.tokens))
    union_tok = len(sig_a.tokens | sig_b.tokens)
    inter_tok = len(sig_a.tokens & sig_b.tokens)
    tok_jacc = (inter_tok / union_tok) if union_tok else 0.0
    tok_cont = (inter_tok / min_tok) if min_tok else 0.0
    union_ng = len(sig_a.ngrams | sig_b.ngrams)
    ng_jacc = (len(sig_a.ngrams & sig_b.ngrams) / union_ng) if union_ng else 0.0
    seq_r = difflib.SequenceMatcher(None, sig_a.core_text, sig_b.core_text).ratio() if (sig_a.core_text and sig_b.core_text) else 0.0
    lex = 0.40 * tok_jacc + 0.30 * ng_jacc + 0.30 * seq_r
    eff_lex = max(lex, 0.85 * tok_cont if (min_tok >= 2 and ng_jacc >= 0.32) else 0.0)

    shared_codes = sig_a.codes & sig_b.codes
    shared_families = sig_a.families & sig_b.families
    if same_source and (shared_codes or shared_families):
        floor = 0.86 if shared_codes else 0.82
        return IssueMatchResult(True, round(max(eff_lex, floor), 3), f"same_source+{','.join(sorted(shared_codes or shared_families))}")
    if shared_codes and eff_lex >= 0.55:
        return IssueMatchResult(True, round(max(eff_lex, 0.80), 3), f"shared_code+{','.join(sorted(shared_codes))}")
    if same_source and (eff_lex >= 0.58 or (tok_cont >= 0.75 and min_tok >= 3 and ng_jacc >= 0.38)):
        return IssueMatchResult(True, round(eff_lex, 3), "fuzzy_wording_match")
    if (not same_source) and min_tok >= 3 and eff_lex >= 0.78:
        return IssueMatchResult(True, round(eff_lex, 3), "cross_source_fuzzy_match")
    return IssueMatchResult(False, round(eff_lex, 3), "below_threshold")


def _issue_row_signature(row: dict[str, Any]) -> tuple[IssueSignature, str]:
    """Derive (IssueSignature, error_text) from an existing Issue DB row and its task.json when present."""
    src = str(row.get("app_area") or "").strip()
    title = str(row.get("title") or "").strip()
    err_txt = ""
    tdir = str(row.get("task_dir") or "").strip()
    if tdir:
        jp = Path(tdir) / TASK_JSON_NAME
        if jp.is_file():
            try:
                doc = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(doc, dict):
                    err_txt = str(doc.get("error_message") or "").strip()
                    if not src:
                        src = str(doc.get("error_source") or "").strip()
            except Exception:
                pass
    if not err_txt:
        err_txt = _extract_raw_error_body(str(row.get("description") or ""), title=title)
    return extract_issue_signature(err_txt, source=src, title=title), err_txt


def find_matching_open_issue(
    project_dir: str | Path,
    error_message: str,
    *,
    source: str = "",
    db_path: Path | None = None,
) -> tuple[dict[str, Any], IssueMatchResult] | None:
    """Find the best matching active (unfixed) Issue for project_dir using tolerant multi-signal matching."""
    active_db = Path(db_path).resolve() if db_path is not None else _hp.get_default_db_path().resolve()
    if not active_db.is_file():
        return None
    pnorm = str(Path(project_dir).expanduser().resolve()).lower().rstrip("\\/")
    cand_sig = extract_issue_signature(error_message, source=source)
    try:
        with db._connect(active_db) as con:
            prows = con.execute(
                "SELECT id, folder_path FROM projects WHERE LOWER(COALESCE(status, '')) != 'deleted'"
            ).fetchall()
            pids = [int(r["id"]) for r in prows if str(r["folder_path"] or "").lower().rstrip("\\/") == pnorm]
            if not pids:
                return None
            ph = ",".join("?" for _ in pids)
            rows = [
                dict(r)
                for r in con.execute(
                    f"SELECT * FROM tasks WHERE project_id IN ({ph}) AND LOWER(COALESCE(item_type, '')) = 'issue' ORDER BY id ASC",
                    pids,
                ).fetchall()
            ]
    except Exception:
        return None
    best: tuple[dict[str, Any], IssueMatchResult] | None = None
    for row in rows:
        if str(row.get("status") or "").strip().lower() in _RESOLVED_ISSUE_STATUSES:
            continue
        esig, _ = _issue_row_signature(row)
        mres = compare_issue_signatures(cand_sig, esig)
        if mres.matched and (best is None or mres.score > best[1].score):
            best = (row, mres)
    return best


def _update_issue_recurrence_files(
    issue_dir: Path,
    occ_entry: dict[str, Any],
    *,
    fallback_first_seen: str = "",
) -> int:
    """Append an occurrence to an existing Issue's task.json and task.md, returning the new occurrence_count."""
    jp, mp = issue_dir / TASK_JSON_NAME, issue_dir / TASK_MD_NAME
    doc: dict[str, Any] = {}
    if jp.is_file():
        try:
            loaded = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(loaded, dict):
                doc = loaded
        except Exception:
            doc = {}
    occs = list(doc.get("occurrences") or []) if isinstance(doc.get("occurrences"), list) else []
    prev_cnt = max(1, int(doc.get("occurrence_count") or (len(occs) + 1 if not occs else len(occs))))
    if not occs:
        occs.append({
            "ts": str(doc.get("created_at") or fallback_first_seen or occ_entry.get("ts") or ""),
            "source": str(doc.get("error_source") or occ_entry.get("source") or ""),
            "task_title": str(doc.get("trigger_task_title") or ""),
            "llm_info": str(doc.get("llm_info") or ""),
            "error": str(doc.get("error_message") or "")[:360],
        })
    new_cnt = prev_cnt + 1
    occs.append(occ_entry)
    doc["occurrence_count"] = new_cnt
    doc["first_seen_at"] = str(doc.get("first_seen_at") or doc.get("created_at") or fallback_first_seen or occ_entry.get("ts") or "")
    doc["last_seen_at"] = str(occ_entry.get("ts") or "")
    doc["occurrences"] = occs[-30:]
    if issue_dir.is_dir():
        try:
            jp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        except OSError:
            pass
        try:
            cur_md = mp.read_text(encoding="utf-8", errors="ignore") if mp.is_file() else ""
            marker = "\n## Recurrence History\n"
            base_md = cur_md.split(marker, 1)[0].rstrip() if marker in cur_md else cur_md.rstrip()
            rec_lines = [
                "", "## Recurrence History",
                f"- **Occurrences:** `{new_cnt}` | **First Seen:** `{doc['first_seen_at']}` | **Last Seen:** `{doc['last_seen_at']}`",
            ]
            for idx_o, o in enumerate(doc["occurrences"][-20:], max(1, new_cnt - len(doc["occurrences"][-20:]) + 1)):
                err_sn = _clean_issue_display_text(str(o.get("error") or ""))[:180]
                llm_s = f" | LLM: `{o['llm_info']}`" if o.get("llm_info") else ""
                why_s = f" ({o['match_reason']}, score={o['match_score']})" if o.get("match_reason") else ""
                rec_lines.append(f"- **#{idx_o}** `{o.get('ts', '')}`{llm_s}{why_s}: {err_sn}")
            mp.write_text((base_md + "\n" + "\n".join(rec_lines)).lstrip() + "\n", encoding="utf-8", newline="\n")
        except OSError:
            pass
    return new_cnt


def _record_issue_recurrence(
    existing_row: dict[str, Any],
    match_res: IssueMatchResult,
    *,
    pdir: Path, pname: str, ptype: str, t_title: str, trigger_task_id: int | None,
    t_dir_s: str, src_lbl: str, clean_err: str, one_line_err: str, llm_info: str,
    now_iso: str, active_log_file: str, eff_log_dir: Path,
    db_path: Path | None, install_root: Path | None, mirror_to_admin_root: bool,
) -> dict:
    """Update an existing open Issue with a new occurrence instead of spawning a duplicate."""
    active_db = Path(db_path).resolve() if db_path is not None else _hp.get_default_db_path().resolve()
    issue_id = int(existing_row["id"])
    issue_title = str(existing_row.get("title") or "")
    issue_dir = Path(str(existing_row.get("task_dir") or ""))
    occ_entry = {
        "ts": now_iso, "source": src_lbl, "task_title": t_title,
        "llm_info": vault.redact_secrets(str(llm_info or ""))[:160],
        "log_file": active_log_file, "error": one_line_err[:360],
        "match_score": match_res.score, "match_reason": match_res.reason,
    }
    occ_count = _update_issue_recurrence_files(
        issue_dir, occ_entry, fallback_first_seen=str(existing_row.get("created_date") or now_iso),
    )
    comm = (
        f"Occurrences: {occ_count} (last seen {now_iso}) | Source: {src_lbl} "
        f"| Matched ({match_res.reason}, score={match_res.score:.2f})"
    )
    try:
        t_rec = db.update_task_fields(issue_id, {"comments": comm}, db_path=active_db)
    except Exception:
        t_rec = dict(existing_row, comments=comm)
    ev_details = {
        "issue_id": issue_id, "issue_title": issue_title, "issue_dir": str(issue_dir),
        "source": src_lbl, "project_name": pname, "project_dir": str(pdir), "project_type": ptype,
        "task_title": t_title, "task_id": trigger_task_id, "task_dir": t_dir_s,
        "error": one_line_err[:360], "occurrence_count": occ_count,
        "match_score": match_res.score, "match_reason": match_res.reason,
    }
    try:
        log_event("issue", "auto_issue_recurred", status="warn", details=ev_details, log_dir=eff_log_dir, project_dir=str(pdir), task_dir=str(issue_dir))
    except Exception:
        pass
    admin_mirrored = False
    admin_root = Path(install_root).resolve() if install_root is not None else _hp.get_install_root().resolve()
    if mirror_to_admin_root:
        admin_logs = admin_root / LOGS_DIR_NAME
        try:
            if admin_logs.resolve() != eff_log_dir.resolve():
                log_event("issue", "auto_issue_recurred", status="warn", details=ev_details, log_dir=admin_logs)
                admin_mirrored = True
        except Exception:
            pass
    return {
        "ok": True, "created": False, "is_duplicate": True, "occurrence_count": occ_count,
        "match_score": match_res.score, "match_reason": match_res.reason,
        "issue_id": issue_id, "title": issue_title, "issue_dir": str(issue_dir),
        "md_path": str(issue_dir / TASK_MD_NAME), "json_path": str(issue_dir / TASK_JSON_NAME),
        "project_name": pname, "project_dir": str(pdir), "task_title": t_title,
        "admin_mirrored": admin_mirrored, "record": t_rec,
    }


def _render_auto_issue_md(brief_md: str, ctx: dict, clean_err: str, safe_extra: dict) -> str:
    lines = [
        brief_md.rstrip(), "", "## Issue Triggering Context",
        f"- **Item Type:** `Issue` | **Priority:** `High` | **Status:** `Open` | **Source:** `{ctx['source']}`",
        f"- **Detected At:** `{ctx['now_iso']}`",
        f"- **Triggering Project:** `{ctx['pname']}` (`{ctx['ptype']}`) — `{ctx['pdir']}`",
        f"- **Triggering Task:** `{ctx['t_title']}`" + (f" (DB ID: `{ctx['t_id']}`)" if ctx.get("t_id") else ""),
    ]
    if ctx.get("t_dir"):
        lines.append(f"- **Triggering Task Folder:** `{ctx['t_dir']}`")
    if ctx.get("llm_info"):
        lines.append(f"- **Active LLM:** `{vault.redact_secrets(str(ctx['llm_info']))}`")
    lines.extend([
        f"- **Workspace:** `{ctx['ws_summary']}`", f"- **Log File:** `{ctx['log_file']}`",
        "", "## Error / Failure Details", "```text", clean_err, "```",
    ])
    if safe_extra:
        lines.extend(["", "## Additional Context", "```json", json.dumps(safe_extra, indent=2, ensure_ascii=False), "```"])
    return "\n".join(lines) + "\n"


def _alloc_auto_issue_dir(project_dir: Path, today: str, slug: str) -> Path:
    tasks_root = project_dir / TASKS_DIR_NAME
    tasks_root.mkdir(parents=True, exist_ok=True)
    base_name = f"{today} - Issue - {slug}"
    issue_dir, idx = tasks_root / base_name, 2
    while issue_dir.exists():
        issue_dir = tasks_root / f"{base_name} ({idx})"
        idx += 1
    issue_dir.mkdir(parents=True, exist_ok=True)
    (issue_dir / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    return issue_dir


def _persist_and_log_auto_issue(
    *,
    pdir: Path, issue_dir: Path, issue_title: str, ptype: str, issue_desc: str,
    src_lbl: str, pname: str, t_title: str, trigger_task_id: int | None, t_dir_s: str,
    one_line_err: str, eff_log_dir: Path, db_path: Path | None, install_root: Path | None,
    mirror_to_admin_root: bool,
) -> tuple[dict | None, bool]:
    active_db = Path(db_path).resolve() if db_path is not None else _hp.get_default_db_path().resolve()
    ui_el = f"{pname} / {t_title}"[:120]
    t_rec = upsert_task_db(
        str(pdir), str(issue_dir), issue_title, ptype, description=issue_desc, status="Open",
        comments=f"Auto-created from {src_lbl} | Project: {pname} | Task: {t_title}",
        parent_task_id=trigger_task_id, item_type="Issue", priority="High",
        app_area=src_lbl, ui_element=ui_el, db_path=active_db,
    )
    admin_mirrored = False
    admin_root = Path(install_root).resolve() if install_root is not None else _hp.get_install_root().resolve()
    admin_db = _hp.get_default_db_path(admin_root).resolve()
    if mirror_to_admin_root and admin_db != active_db:
        try:
            upsert_task_db(
                str(pdir), str(issue_dir), issue_title, ptype, description=issue_desc, status="Open",
                comments=f"Mirrored Issue from {pdir} | Project: {pname} | Task: {t_title}",
                parent_task_id=None, item_type="Issue", priority="High",
                app_area=src_lbl, ui_element=ui_el, db_path=admin_db,
            )
            admin_mirrored = True
        except Exception:
            admin_mirrored = False
    ev_details = {
        "issue_id": int(t_rec["id"]) if isinstance(t_rec, dict) and t_rec.get("id") else None,
        "issue_title": issue_title, "issue_dir": str(issue_dir), "source": src_lbl,
        "project_name": pname, "project_dir": str(pdir), "project_type": ptype,
        "task_title": t_title, "task_id": trigger_task_id, "task_dir": t_dir_s,
        "error": one_line_err[:360], "admin_mirrored": admin_mirrored,
    }
    try:
        log_event("issue", "auto_issue_created", status="error", details=ev_details, log_dir=eff_log_dir, project_dir=str(pdir), task_dir=str(issue_dir))
    except Exception:
        pass
    if mirror_to_admin_root:
        admin_logs = admin_root / LOGS_DIR_NAME
        try:
            if admin_logs.resolve() != eff_log_dir.resolve():
                log_event("issue", "auto_issue_created", status="error", details=ev_details, log_dir=admin_logs)
        except Exception:
            pass
    return t_rec, admin_mirrored


def record_auto_issue(
    *,
    project_dir: str | Path,
    error_message: str,
    source: str = "error",
    project_name: str = "",
    project_type: str = "IT Services",
    trigger_task_title: str = "",
    trigger_task_id: int | None = None,
    trigger_task_dir: str = "",
    workspace: dict | None = None,
    llm_info: str = "",
    extra_details: dict | None = None,
    db_path: Path | None = None,
    log_dir: Path | None = None,
    install_root: Path | None = None,
    mirror_to_admin_root: bool = True,
    allow_duplicate: bool = False,
) -> dict:
    """Create a deduplicated 'Issue' under <project_dir>\\Tasks\\ (or record a recurrence on a matching open Issue)."""
    import cline as hpb

    pdir = Path(project_dir).expanduser().resolve() if str(project_dir or "").strip() else _hp.get_app_root().resolve()
    pdir.mkdir(parents=True, exist_ok=True)
    pname = (project_name or "").strip() or pdir.name or "Project"
    ptype = normalize_project_type(project_type or "IT Services")
    src_lbl = str(source or "error").strip() or "error"
    t_title = (trigger_task_title or "").strip() or "(Active Session / No Specific Task)"
    t_dir_s = str(trigger_task_dir or "").strip()
    clean_err = _clean_issue_display_text(vault.redact_secrets(str(error_message or "Unknown error"))) or "Unknown error"
    one_line_err = re.sub(r"\s+", " ", clean_err).strip()
    short_err = (one_line_err[:62] + "...") if len(one_line_err) > 65 else one_line_err
    now_iso, today = _dt.datetime.now().isoformat(timespec="seconds"), _dt.date.today().isoformat()
    eff_log_dir = Path(log_dir) if log_dir is not None else (pdir / LOGS_DIR_NAME)
    active_log_file = str(hlog.events_log_path(eff_log_dir))

    if not allow_duplicate:
        existing_hit = find_matching_open_issue(pdir, clean_err, source=src_lbl, db_path=db_path)
        if existing_hit is not None:
            ex_row, mres = existing_hit
            return _record_issue_recurrence(
                ex_row, mres,
                pdir=pdir, pname=pname, ptype=ptype, t_title=t_title, trigger_task_id=trigger_task_id,
                t_dir_s=t_dir_s, src_lbl=src_lbl, clean_err=clean_err, one_line_err=one_line_err,
                llm_info=llm_info, now_iso=now_iso, active_log_file=active_log_file,
                eff_log_dir=eff_log_dir, db_path=db_path, install_root=install_root,
                mirror_to_admin_root=mirror_to_admin_root,
            )

    issue_title = f"[{pname} / {t_title}] {src_lbl}: {short_err}"[:140]
    safe_slug = re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*]+', "_", f"{pname}_{t_title}_{src_lbl}")).strip(" ._")[:68] or "Auto_Issue"
    issue_dir = _alloc_auto_issue_dir(pdir, today, safe_slug)
    ws_dict = dict(workspace or {})
    ws_summary = str(ws_dict.get("name") or ws_dict.get("host") or "localhost (127.0.0.1)")
    safe_extra = hlog.sanitize_value(extra_details) if isinstance(extra_details, dict) else {}
    sig_now = extract_issue_signature(clean_err, source=src_lbl, title=issue_title)

    brief = hpb.compile_structured_brief(
        entity_type="task", title=issue_title, project_type=ptype, workspace=ws_dict, template=None,
        values={"project": f"{pname} ({pdir})", "triggering_task": t_title, "error_source": src_lbl, "summary": one_line_err[:240]},
        folders=[str(pdir)] + ([t_dir_s] if t_dir_s else []),
    )
    issue_desc = (
        f"Auto-created Issue triggered by '{src_lbl}'.\nProject: {pname} ({ptype}) — {pdir}\n"
        f"Task: {t_title}" + (f" (ID: {trigger_task_id})" if trigger_task_id else "")
        + (f"\nTask Folder: {t_dir_s}" if t_dir_s else "") + (f"\nActive LLM: {llm_info}" if llm_info else "")
        + f"\nWorkspace: {ws_summary}\nDetected At: {now_iso}\nLog File: {active_log_file}\n\nError Details:\n{clean_err}"
    )
    md_text = _render_auto_issue_md(
        brief["brief_markdown"],
        {"source": src_lbl, "now_iso": now_iso, "pname": pname, "ptype": ptype, "pdir": pdir,
         "t_title": t_title, "t_id": trigger_task_id, "t_dir": t_dir_s, "llm_info": llm_info,
         "ws_summary": ws_summary, "log_file": active_log_file},
        clean_err, safe_extra,
    )
    brief.update({
        "item_type": "Issue", "priority": "High", "status": "Open", "app_area": src_lbl,
        "ui_element": f"{pname} / {t_title}"[:120], "description": issue_desc,
        "comments": f"Occurrences: 1 (first seen {now_iso}) | Source: {src_lbl}", "created_at": now_iso,
        "first_seen_at": now_iso, "last_seen_at": now_iso, "occurrence_count": 1,
        "llm_info": vault.redact_secrets(str(llm_info or ""))[:160],
        "issue_signature": {
            "source": sig_now.source, "core_text": sig_now.core_text,
            "codes": sorted(sig_now.codes), "families": sorted(sig_now.families),
        },
        "occurrences": [{
            "ts": now_iso, "source": src_lbl, "task_title": t_title,
            "llm_info": vault.redact_secrets(str(llm_info or ""))[:160],
            "log_file": active_log_file, "error": one_line_err[:360],
        }],
        "parent_kind": "project", "parent_iid": "project",
        "trigger_project_name": pname, "trigger_project_dir": str(pdir), "trigger_project_type": ptype,
        "trigger_task_title": t_title, "trigger_task_id": trigger_task_id, "trigger_task_dir": t_dir_s,
        "error_source": src_lbl, "error_message": clean_err, "log_file": active_log_file, "extra": safe_extra,
        "folders": [str(pdir)] + ([t_dir_s] if t_dir_s else []),
    })
    md_path, json_path = issue_dir / TASK_MD_NAME, issue_dir / TASK_JSON_NAME
    md_path.write_text(md_text, encoding="utf-8", newline="\n")
    json_path.write_text(json.dumps(brief, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    t_rec, admin_mirrored = _persist_and_log_auto_issue(
        pdir=pdir, issue_dir=issue_dir, issue_title=issue_title, ptype=ptype, issue_desc=issue_desc,
        src_lbl=src_lbl, pname=pname, t_title=t_title, trigger_task_id=trigger_task_id, t_dir_s=t_dir_s,
        one_line_err=one_line_err, eff_log_dir=eff_log_dir, db_path=db_path, install_root=install_root,
        mirror_to_admin_root=mirror_to_admin_root,
    )
    return {
        "ok": True, "created": True, "is_duplicate": False, "occurrence_count": 1,
        "issue_id": (int(t_rec["id"]) if isinstance(t_rec, dict) and t_rec.get("id") else None),
        "title": issue_title, "issue_dir": str(issue_dir), "md_path": str(md_path), "json_path": str(json_path),
        "project_name": pname, "project_dir": str(pdir), "task_title": t_title,
        "admin_mirrored": admin_mirrored, "record": t_rec,
    }


def _pick_canonical_issue_title(keep: dict[str, Any], dups: list[tuple[dict[str, Any], IssueMatchResult, str]]) -> str:
    keep_title = _clean_issue_display_text(str(keep.get("title") or ""))
    if keep_title.startswith("Issue - ") and dups:
        better = next(
            (_clean_issue_display_text(str(d[0].get("title") or "")) for d in dups if str(d[0].get("title") or "").startswith("[")),
            "",
        )
        if better:
            keep_title = better
    return re.sub(r"\s*\(\d+\)\s*$", "", keep_title).strip() or keep_title


def _merge_duplicate_issue_into_canonical(
    active_db: Path,
    keep: dict[str, Any],
    dup_row: dict[str, Any],
    mres: IssueMatchResult,
    derr: str,
    now_ts_val: float,
) -> tuple[str, str]:
    """Merge one duplicate Issue row + folder into its canonical surviving Issue; return (dup_ts, removed_dir_or_empty)."""
    keep_id, keep_dir = int(keep["id"]), Path(str(keep.get("task_dir") or ""))
    dup_id, dup_dir = int(dup_row["id"]), Path(str(dup_row.get("task_dir") or ""))
    dup_ts, dup_llm = str(dup_row.get("created_date") or ""), ""
    if dup_dir.is_dir() and (dup_dir / TASK_JSON_NAME).is_file():
        try:
            ddoc = json.loads((dup_dir / TASK_JSON_NAME).read_text(encoding="utf-8", errors="ignore"))
            dup_ts = str(ddoc.get("last_seen_at") or ddoc.get("created_at") or dup_ts)
            dup_llm = str(ddoc.get("llm_info") or "")
        except Exception:
            pass
    _update_issue_recurrence_files(
        keep_dir,
        {
            "ts": dup_ts, "source": str(dup_row.get("app_area") or ""),
            "task_title": str(dup_row.get("ui_element") or ""),
            "llm_info": dup_llm, "error": derr[:360],
            "match_score": mres.score, "match_reason": mres.reason,
            "merged_from_issue_id": dup_id,
        },
        fallback_first_seen=str(keep.get("created_date") or ""),
    )
    with db._connect(active_db) as con:
        con.execute(
            "UPDATE tasks SET status = 'Deleted', status_at = ?, title = ?, task_dir = ?, comments = ?, updated_at = ? WHERE id = ?",
            (
                now_ts_val,
                f"{str(dup_row.get('title') or '')} [merged into #{keep_id}]",
                f"{str(dup_row.get('task_dir') or '')} [merged #{dup_id}->#{keep_id}]",
                f"Merged duplicate occurrence into Issue #{keep_id} ({mres.reason}, score={mres.score:.2f})",
                now_ts_val,
                dup_id,
            ),
        )
        con.commit()
    removed = ""
    if dup_dir.is_dir() and dup_dir.resolve() != keep_dir.resolve() and "- Issue -" in dup_dir.name and dup_dir.parent.name.lower() == TASKS_DIR_NAME.lower():
        try:
            shutil.rmtree(dup_dir)
            removed = str(dup_dir)
        except OSError:
            pass
    return dup_ts, removed


def deduplicate_project_issues(
    db_path: Path | None = None,
    *,
    project_id: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Consolidate duplicate active Issues per project using tolerant signature matching and tidy duplicate folders."""
    active_db = Path(db_path).resolve() if db_path is not None else _hp.get_default_db_path().resolve()
    if not active_db.is_file():
        return {"ok": False, "error": f"DB not found: {active_db}", "total_before": 0, "total_after": 0, "merged_count": 0}
    with db._connect(active_db) as con:
        sql = "SELECT * FROM tasks WHERE LOWER(COALESCE(item_type, '')) = 'issue' ORDER BY project_id ASC, id ASC"
        params: tuple[Any, ...] = ()
        if project_id is not None:
            sql = "SELECT * FROM tasks WHERE project_id = ? AND LOWER(COALESCE(item_type, '')) = 'issue' ORDER BY id ASC"
            params = (int(project_id),)
        rows = [
            dict(r) for r in con.execute(sql, params).fetchall()
            if str(r["status"] or "").strip().lower() not in _RESOLVED_ISSUE_STATUSES
        ]

    by_proj: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        by_proj.setdefault(int(row["project_id"]), []).append(row)

    kept_summary: list[dict[str, Any]] = []
    merged_ids: list[int] = []
    removed_dirs: list[str] = []
    now_ts_val = time.time()

    for pid, p_rows in by_proj.items():
        clusters: list[tuple[dict[str, Any], IssueSignature, list[tuple[dict[str, Any], IssueMatchResult, str]]]] = []
        for row in p_rows:
            rsig, rerr = _issue_row_signature(row)
            hit_idx, hit_res = -1, None
            for ci, (_keep, ksig, _dups) in enumerate(clusters):
                mres = compare_issue_signatures(rsig, ksig)
                if mres.matched and (hit_res is None or mres.score > hit_res.score):
                    hit_idx, hit_res = ci, mres
            if hit_idx >= 0 and hit_res is not None:
                clusters[hit_idx][2].append((row, hit_res, rerr))
            else:
                clusters.append((row, rsig, []))

        for keep, _ksig, dups in clusters:
            keep_id = int(keep["id"])
            keep_title = _pick_canonical_issue_title(keep, dups)
            occ_total = 1 + len(dups)
            kept_summary.append({
                "project_id": pid, "issue_id": keep_id, "title": keep_title,
                "occurrences": occ_total, "merged_ids": [int(d[0]["id"]) for d in dups],
            })
            if dry_run or not dups:
                if (not dry_run) and keep_title != str(keep.get("title") or ""):
                    try:
                        db.update_task_fields(keep_id, {"title": keep_title}, db_path=active_db)
                    except Exception:
                        pass
                continue
            last_ts = str(keep.get("created_date") or "")
            for dup_row, mres, derr in dups:
                dup_ts, rem_d = _merge_duplicate_issue_into_canonical(active_db, keep, dup_row, mres, derr, now_ts_val)
                last_ts = dup_ts or last_ts
                merged_ids.append(int(dup_row["id"]))
                if rem_d:
                    removed_dirs.append(rem_d)
            comm = f"Occurrences: {occ_total} (last seen {last_ts}) | Consolidated {len(dups)} duplicate occurrence(s)"
            with db._connect(active_db) as con:
                con.execute(
                    "UPDATE tasks SET title = ?, comments = ?, updated_at = ? WHERE id = ?",
                    (keep_title, comm, now_ts_val, keep_id),
                )
                con.commit()

    return {
        "ok": True, "dry_run": dry_run, "projects_checked": len(by_proj),
        "total_before": len(rows), "total_after": len(kept_summary),
        "merged_count": len(merged_ids), "merged_ids": merged_ids,
        "removed_dirs_count": len(removed_dirs), "kept_issues": kept_summary,
    }


def get_cline_session(session_id: str | None = None, cwd: str = "") -> dict | None:
    """Read-only lookup of a Cline session from isolated portable ClineData sessions.db."""
    db = _sessions_db_path()
    if not db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
        try:
            if session_id:
                row = con.execute(
                    "SELECT session_id, source, model, cwd, messages_path, updated_at "
                    "FROM sessions WHERE session_id=? LIMIT 1",
                    (session_id,),
                ).fetchone()
            elif cwd:
                norm = str(Path(cwd)).lower().rstrip("\\/")
                rows = con.execute(
                    "SELECT session_id, source, model, cwd, messages_path, updated_at "
                    "FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT 15"
                ).fetchall()
                row = next((r for r in rows if (r[3] or "").lower().rstrip("\\/") == norm), None)
            else:
                row = con.execute(
                    "SELECT session_id, source, model, cwd, messages_path, updated_at "
                    "FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT 1"
                ).fetchone()
        finally:
            con.close()
        if not row:
            return None
        return {
            "session_id": row[0], "source": row[1] or "", "model": row[2] or "",
            "cwd": row[3] or "", "messages_path": row[4] or "", "updated_at": row[5] or "",
        }
    except Exception:
        return None


def list_recent_sessions(limit: int = 12) -> list[dict]:
    """List recent Cline sessions (CLI, TUI, and VSCodium) from sessions.db."""
    db = _sessions_db_path()
    if not db.is_file():
        return sb.list_recent_sessions(limit)
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
        try:
            rows = con.execute(
                "SELECT session_id, source, model, prompt, updated_at "
                "FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        finally:
            con.close()
        out = []
        for sid, src, mdl, prm, _upd in rows:
            clean = re.sub(r"<[^>]+>", " ", str(prm or "")).strip()
            clean = re.sub(r"\s+", " ", clean)[:65] or sid
            out.append({"id": sid, "title": f"[{src}] {clean}", "model": str(mdl or "")})
        return out
    except Exception:
        return sb.list_recent_sessions(limit)


def read_session_turns(messages_path: str) -> list[tuple[str, str]]:
    """Extract clean (role, text) turns from a Cline .messages.json file (hides tool noise)."""
    p = Path(messages_path) if messages_path else None
    if not p or not p.is_file():
        return []
    try:
        doc = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return []
    turns: list[tuple[str, str]] = []
    raw_msgs = doc if isinstance(doc, list) else (doc.get("messages") if isinstance(doc, dict) else [])
    for msg in raw_msgs or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        parts: list[str] = []
        raw_content = msg.get("content")
        if isinstance(raw_content, str):
            txt = raw_content
            if role == "user":
                txt = re.sub(r"<mode_notice>.*?</mode_notice>", "", txt, flags=re.S)
                txt = re.sub(r"</?user_input[^>]*>", "", txt)
            txt = txt.strip()
            if txt:
                parts.append(txt)
            raw_content = []
        for blk in raw_content or []:
            if isinstance(blk, dict) and blk.get("type") == "text":
                txt = str(blk.get("text") or "")
                if role == "user":
                    txt = re.sub(r"<mode_notice>.*?</mode_notice>", "", txt, flags=re.S)
                    txt = re.sub(r"</?user_input[^>]*>", "", txt)
                txt = txt.strip()
                if txt:
                    parts.append(txt)
        if parts:
            turns.append((role, "\n".join(parts)))
    return turns


def archive_and_trim_cline_session_file(
    messages_path: str | Path,
    max_ctx_tokens: int,
    *,
    archive_dir: str | Path | None = None,
    target_ratio: float = 0.60,
    low_ratio: float = 0.38,
    min_tail_msgs: int = 6,
) -> dict[str, Any]:
    """Pre-launch remedial archiving for oversized Cline .messages.json files (secret-redacted)."""
    import llm as _rg
    return _rg.archive_and_trim_cline_session_file(
        messages_path, max_ctx_tokens, archive_dir=archive_dir,
        target_ratio=target_ratio, low_ratio=low_ratio, min_tail_msgs=min_tail_msgs,
        redact_fn=vault.redact_secrets,
    )


def get_work_area() -> tuple[int, int, int, int]:
    """Return Windows primary monitor work area (left, top, width, height) excluding taskbar."""
    if not sb.IS_WINDOWS:
        return (0, 0, 1920, 1040)

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rc = RECT()
    SPI_GETWORKAREA = 0x0030
    if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rc), 0):
        return (int(rc.left), int(rc.top), int(rc.right - rc.left), int(rc.bottom - rc.top))
    return (0, 0, 1920, 1040)


def _visible_top_windows() -> set[int]:
    if not sb.IS_WINDOWS:
        return set()
    user32 = ctypes.windll.user32
    hwnds: set[int] = set()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            hwnds.add(int(hwnd))
        return True

    user32.EnumWindows(cb, 0)
    return hwnds


def get_top_hwnd(tk_widget_id: int) -> int:
    if not sb.IS_WINDOWS:
        return 0
    user32 = ctypes.windll.user32
    GA_ROOT = 2
    return int(user32.GetAncestor(tk_widget_id, GA_ROOT) or user32.GetParent(tk_widget_id) or tk_widget_id)


def get_hwnd_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return outer Win32 window (x, y, w, h) or None if invalid."""
    if not sb.IS_WINDOWS or not hwnd:
        return None
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd):
        return None

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rc = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return None
    return (int(rc.left), int(rc.top), int(rc.right - rc.left), int(rc.bottom - rc.top))


def is_hwnd_alive(hwnd: int) -> bool:
    if not sb.IS_WINDOWS or not hwnd:
        return False
    user32 = ctypes.windll.user32
    return bool(user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd))


def is_hwnd_minimized(hwnd: int) -> bool:
    if not sb.IS_WINDOWS or not hwnd:
        return False
    return bool(ctypes.windll.user32.IsIconic(hwnd))


def move_hwnd(hwnd: int, x: int, y: int, w: int, h: int, restore: bool = False) -> bool:
    """Reposition/resize a Win32 window without stealing focus."""
    if not sb.IS_WINDOWS or not hwnd:
        return False
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd):
        return False
    if restore:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    SWP_NOZORDER, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0004, 0x0010, 0x0040
    return bool(user32.SetWindowPos(hwnd, 0, int(x), int(y), int(w), int(h),
                                    SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW))


def _snap_new_window_async(
    before_hwnds: set[int],
    rect: tuple[int, int, int, int],
    hub_hwnd: int = 0,
    on_found=None,
) -> None:
    if not sb.IS_WINDOWS:
        return
    rx, ry, rw, rh = rect

    def worker():
        deadline = time.time() + 12.0
        while time.time() < deadline:
            now_hwnds = _visible_top_windows() - before_hwnds
            for h in now_hwnds:
                if h == hub_hwnd:
                    continue
                rc = get_hwnd_rect(h)
                if rc and rc[2] >= 240:
                    move_hwnd(h, rx, ry, rw, rh, restore=True)
                    time.sleep(0.35)
                    move_hwnd(h, rx, ry, rw, rh, restore=False)
                    if on_found:
                        on_found(h, rw)
                    return
            time.sleep(0.25)

    threading.Thread(target=worker, daemon=True).start()


def open_native_ui(
    agent: str,
    cwd: str,
    session_id: str | None = None,
) -> None:
    """Open selected Agent UI (Cline TUI, OpenCode, Aider) as a free-floating window."""
    work_dir = cwd if Path(cwd).is_dir() else str(IDE_ROOT)
    if agent == "Cline":
        sync_gemini_relay()
    open_native_agent_tui(agent, work_dir, session_id if agent == "Cline" else None)


def open_and_snap_native_ui(
    agent: str,
    cwd: str,
    session_id: str | None = None,
    snap_rect: tuple[int, int, int, int] | None = None,
    hub_hwnd: int = 0,
    on_found=None,
) -> None:
    """Open native UI (Cline TUI, OpenCode, Aider) snapped to the right of the Hub."""
    work_dir = cwd if Path(cwd).is_dir() else str(IDE_ROOT)
    before = _visible_top_windows() if snap_rect else set()
    if agent == "Cline":
        sync_gemini_relay()
    open_native_agent_tui(agent, work_dir, session_id if agent == "Cline" else None)
    if snap_rect:
        _snap_new_window_async(before, snap_rect, hub_hwnd=hub_hwnd, on_found=on_found)


def get_lookup_values(category: str, active_only: bool = True, db_path: Path | None = None) -> list[dict]:
    return db.get_lookup_values(category, active_only=active_only, db_path=db_path)


# ── Normalized Workspaces Backend Wrappers ───────────────────────────────────

SCHEDULE_FILTERS = db.SCHEDULE_FILTERS
TARGET_TYPES = db.TARGET_TYPES


def upsert_target_db(target_type: str, name: str, **kwargs) -> dict:
    return db.upsert_target(target_type, name, **kwargs)


def list_targets_db(**kwargs) -> list[dict]:
    return db.list_targets(**kwargs)


def list_project_targets_db(project_id: int, **kwargs) -> list[dict]:
    return db.list_project_targets(project_id, **kwargs)


def attach_target_to_project_db(project_id: int, target_id: int, **kwargs) -> dict:
    return db.attach_target_to_project(project_id, target_id, **kwargs)


def set_project_target_enabled_db(project_id: int, target_id: int, enabled: bool, db_path: Path | None = None) -> bool:
    return db.set_project_target_enabled(project_id, target_id, enabled, db_path=db_path)


def detach_target_from_project_db(project_id: int, target_id: int, **kwargs) -> bool:
    return db.detach_target_from_project(project_id, target_id, **kwargs)


def attach_targets_to_entity_db(entity_type: str, entity_id: int, target_ids: list[int], **kwargs) -> list[dict]:
    return db.attach_targets_to_entity(entity_type, entity_id, target_ids, **kwargs)


def list_entity_targets_db(entity_type: str, entity_id: int, db_path: Path | None = None) -> list[dict]:
    return db.list_entity_targets(entity_type, entity_id, db_path=db_path)


def get_available_targets_for_entity_db(entity_type: str, entity_id: int | None = None, **kwargs) -> list[dict]:
    return db.get_available_targets_for_entity(entity_type, entity_id, **kwargs)


def sync_connected_computer_to_targets_db(entry: dict, project_id: int | None = None, db_path: Path | None = None) -> dict:
    return db.sync_connected_computer_to_targets(entry, project_id=project_id, db_path=db_path)


def query_unified_project_tree_db(**kwargs) -> dict:
    return db.query_unified_project_tree(**kwargs)




def list_chat_history_archives_db(project_id: int | None = None, limit: int = 50, db_path: Path | None = None) -> list[dict]:
    return db.list_chat_history_archives(project_id=project_id, limit=limit, db_path=db_path)


def archive_and_clear_cline_history(
    project_dir: str = "",
    *,
    session_id: str = "",
    turns: list[tuple[str, str]] | None = None,
    project_id: int | None = None,
    task_id: int | None = None,
    agent: str = "Cline",
    db_path: Path | None = None,
    sessions_db_override: Path | None = None,
) -> dict:
    """Archive sanitized Cline/Console context history into <Project>\\History\\ + SQLite, then clear Cline session."""
    import datetime as _dt

    pdir = (project_dir or "").strip()
    eff_sid = (session_id or "").strip()
    sess_db = sessions_db_override or _sessions_db_path()

    # Collect turns from Cline sessions.db if available, merged with in-memory turns
    collected: list[tuple[str, str]] = []
    messages_file: Path | None = None
    if sess_db.is_file() and (eff_sid or pdir):
        try:
            con = sqlite3.connect(f"file:{sess_db}?mode=ro", uri=True, timeout=1.0)
            try:
                if eff_sid:
                    row = con.execute(
                        "SELECT session_id, messages_path FROM sessions WHERE session_id = ? LIMIT 1", (eff_sid,),
                    ).fetchone()
                else:
                    norm = str(Path(pdir)).lower().rstrip("\\/")
                    rows = con.execute(
                        "SELECT session_id, cwd, messages_path FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT 20"
                    ).fetchall()
                    hit = next((r for r in rows if (r[1] or "").lower().rstrip("\\/") == norm), None)
                    row = (hit[0], hit[2]) if hit else None
            finally:
                con.close()
            if row:
                eff_sid = str(row[0] or eff_sid)
                if row[1]:
                    messages_file = Path(str(row[1]))
                    collected = read_session_turns(str(messages_file))
        except Exception:
            pass
    if not collected and turns:
        collected = [(str(r), str(t)) for r, t in turns if str(t or "").strip()]

    clean_turns = [(r, vault.redact_secrets(hlog.sanitize_text(t))) for r, t in collected]

    ts_tag = _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if pdir and Path(pdir).is_dir():
        hist_dir = Path(pdir) / HISTORY_DIR_NAME
    elif _hp.is_portable_install():
        hist_dir = _hp.get_app_root() / HISTORY_DIR_NAME
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        hist_dir = Path(base) / "DevHub" / "History"
    hist_dir.mkdir(parents=True, exist_ok=True)

    stem = f"{ts_tag}_{(agent or 'cline').lower().replace(' ', '_')}_history"
    json_path = hist_dir / f"{stem}.json"
    md_path = hist_dir / f"{stem}.md"

    payload = {
        "archived_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "project_dir": pdir,
        "agent": agent,
        "session_id": eff_sid,
        "turn_count": len(clean_turns),
        "turns": [{"role": r, "text": t} for r, t in clean_turns],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8", newline="\n")

    md_lines = [
        f"# Archived {agent} Context History ({payload['archived_at']})",
        "",
        f"- **Project Folder:** `{pdir or '(None — Direct Chat)'}`",
        f"- **Session ID:** `{eff_sid or '(none)'}`",
        f"- **Turns Archived:** {len(clean_turns)}",
        "",
    ]
    for r, t in clean_turns:
        who = "User" if r == "user" else (agent or "Assistant")
        md_lines.extend([f"### {who}", "", t, ""])
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8", newline="\n")

    # Record archive in SQLite chat_history_archives
    db_rec = db.record_chat_history_archive(
        project_id=project_id,
        task_id=task_id,
        session_id=eff_sid,
        agent=agent,
        turns=clean_turns,
        archive_json_path=str(json_path),
        archive_md_path=str(md_path),
        db_path=db_path,
    )

    # Clear active Cline session from sessions.db (and remove archived messages file) so next session starts clean
    cleared_cline = False
    if eff_sid and sess_db.is_file():
        try:
            con = sqlite3.connect(str(sess_db), timeout=2.0)
            try:
                with con:
                    cur = con.execute("DELETE FROM sessions WHERE session_id = ?", (eff_sid,))
                    cleared_cline = cur.rowcount > 0
            finally:
                con.close()
        except Exception:
            pass
    if messages_file is not None and messages_file.is_file():
        try:
            messages_file.unlink()
            cleared_cline = True
        except OSError:
            pass

    return {
        "archive_id": db_rec.get("id"),
        "session_id": eff_sid,
        "turn_count": len(clean_turns),
        "archive_json_path": str(json_path),
        "archive_md_path": str(md_path),
        "cleared_cline_session": cleared_cline,
    }
