#!/usr/bin/env python3
"""Read-only auto-discovery of Step 3 Administrator / Developer access settings from local config files."""
from __future__ import annotations

import os
import re
import shutil
import sys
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
