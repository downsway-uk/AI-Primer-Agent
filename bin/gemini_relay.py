"""Localhost streaming HTTPS relay for Google Gemini API.

Allows Bun-based CLIs (e.g., `cline.exe`) to reach `https://generativelanguage.googleapis.com`
reliably on workstations where security/antivirus HTTPS inspection resets Bun's BoringSSL
sockets, by forwarding loopback HTTP requests over Python's OS-trusted TLS stack.
Zero antivirus/security-software changes are required.
"""

from __future__ import annotations

import atexit
import ctypes
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UPSTREAM_HOST = "generativelanguage.googleapis.com"
UPSTREAM_PORT = 443
_LOOPBACK_PREFIX = "http://127.0.0.1:"
_HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "accept-encoding",
})


def _read_request_body(handler: BaseHTTPRequestHandler) -> bytes:
    te = (handler.headers.get("Transfer-Encoding") or "").lower()
    if "chunked" in te:
        chunks: list[bytes] = []
        while True:
            size_line = handler.rfile.readline()
            if not size_line:
                break
            size_str = size_line.split(b";", 1)[0].strip()
            if not size_str:
                continue
            size = int(size_str, 16)
            if size == 0:
                while True:
                    trailer = handler.rfile.readline()
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                break
            chunks.append(handler.rfile.read(size))
            handler.rfile.readline()
        return b"".join(chunks)
    cl = handler.headers.get("Content-Length")
    if cl:
        return handler.rfile.read(int(cl))
    return b""


class _GeminiRelayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _forward(self) -> None:
        body = _read_request_body(self)
        path = self.path if self.path.startswith("/") else "/" + self.path
        if not (path.startswith("/v1beta/") or path.startswith("/v1/") or path in ("/v1beta", "/v1")):
            path = "/v1beta" + path

        fwd_headers = {k: v for k, v in self.headers.items() if k.lower() not in _HOP_BY_HOP}
        fwd_headers["Host"] = UPSTREAM_HOST
        fwd_headers["Accept-Encoding"] = "identity"
        if body:
            fwd_headers["Content-Length"] = str(len(body))

        conn: http.client.HTTPSConnection | None = None
        try:
            resp = None
            last_ex: Exception | None = None
            for attempt in range(3):
                try:
                    ctx = ssl.create_default_context()
                    if attempt == 1:
                        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
                    conn = http.client.HTTPSConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=120, context=ctx)
                    conn.request(self.command, path, body=body if body else None, headers=fwd_headers)
                    resp = conn.getresponse()
                    break
                except (ConnectionResetError, http.client.RemoteDisconnected, BrokenPipeError, ssl.SSLError, OSError) as ex:
                    last_ex = ex
                    if conn:
                        try:
                            conn.close()
                        except Exception:
                            pass
                        conn = None
                    if attempt < 2:
                        time.sleep(0.25 * (attempt + 1))
                        continue
                    raise
            assert resp is not None

            self.send_response(resp.status, resp.reason)
            ct = resp.getheader("Content-Type") or "application/json"
            is_stream = ("event-stream" in ct.lower()) or ("alt=sse" in path.lower())
            for k, v in resp.getheaders():
                kl = k.lower()
                if kl in _HOP_BY_HOP or (is_stream and kl == "content-length"):
                    continue
                self.send_header(k, v)
            if is_stream:
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()

            if is_stream:
                while True:
                    chunk = resp.read(4096)
                    if not chunk:
                        break
                    self.wfile.write(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            else:
                self.wfile.write(resp.read())
                self.wfile.flush()
            self.close_connection = True
        except Exception as ex:
            err = json.dumps({"error": {"code": 502, "message": f"Gemini local relay error: {ex}"}}).encode("utf-8")
            try:
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(err)
                self.wfile.flush()
            except OSError:
                pass
            self.close_connection = True
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def do_GET(self) -> None:
        self._forward()

    def do_POST(self) -> None:
        self._forward()

    def do_PUT(self) -> None:
        self._forward()

    def do_PATCH(self) -> None:
        self._forward()


def _resolve_node_worker() -> tuple[str, str] | None:
    """Locate node.exe + gemini_relay_node.cjs outside sys._MEIPASS (works from source and frozen .exe)."""
    try:
        import hub_paths as _hp
        node = _hp.find_portable_node()
        script = _hp.resolve_runtime_helper("gemini_relay_node.cjs")
        if not script.is_file():
            script = Path(__file__).resolve().with_name("gemini_relay_node.cjs")
    except Exception:
        node = shutil.which("node") or ""
        script = Path(__file__).resolve().with_name("gemini_relay_node.cjs")
    if node and script.is_file():
        return node, str(script)
    return None


def _resolve_console_python() -> str | None:
    """When running under pythonw.exe on Windows, locate sibling python.exe for outbound TLS."""
    if getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.is_file():
            return str(cand)
    return None


class GeminiRelayServer:
    """Loopback relay bound strictly to 127.0.0.1 (prefers hidden node.exe worker matching VSCodium TLS)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._srv: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._url: str = ""
        self._port: int = 0

    @property
    def base_url(self) -> str:
        if self._url:
            return self._url
        return f"http://127.0.0.1:{self._port}/v1beta" if self._port else ""

    def is_running(self) -> bool:
        if self._proc is not None:
            return self._proc.poll() is None and bool(self._url)
        return self._srv is not None and self._port > 0

    def _spawn_worker(self, cmd: list[str]) -> str | None:
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            import hub_paths as _hp
            env = _hp.clean_subprocess_env()
            work_dir = str(_hp.get_app_root())
            dll_ctx = _hp.isolated_child_dll_dir()
        except Exception:
            from contextlib import nullcontext
            env = os.environ.copy()
            work_dir = str(Path.home())
            dll_ctx = nullcontext()
        env.pop("NODE_TLS_REJECT_UNAUTHORIZED", None)
        with dll_ctx:
            proc = subprocess.Popen(
                cmd, cwd=work_dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", env=env,
                close_fds=True, creationflags=no_win,
            )
        assert proc.stdout is not None
        line = proc.stdout.readline().strip()
        if line.startswith("RELAY_URL="):
            self._proc = proc
            self._url = line.split("=", 1)[1].strip()
            return self._url
        try:
            proc.terminate()
        except Exception:
            pass
        return None

    def start(self) -> str:
        with self._lock:
            if self.is_running():
                return self.base_url
            node_info = _resolve_node_worker()
            if node_info:
                url = self._spawn_worker([node_info[0], node_info[1], "--parent-pid", str(os.getpid())])
                if url:
                    return url
            py_exe = _resolve_console_python()
            if py_exe:
                url = self._spawn_worker([py_exe, "-u", str(Path(__file__).resolve()), "--serve", "--parent-pid", str(os.getpid())])
                if url:
                    return url

            srv = ThreadingHTTPServer(("127.0.0.1", 0), _GeminiRelayHandler)
            srv.daemon_threads = True
            self._srv = srv
            self._port = int(srv.server_address[1])
            self._url = f"http://127.0.0.1:{self._port}/v1beta"
            self._thread = threading.Thread(target=srv.serve_forever, daemon=True)
            self._thread.start()
            return self._url

    def stop(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=2.0)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
                self._proc = None
            if self._srv is not None:
                try:
                    self._srv.shutdown()
                    self._srv.server_close()
                except Exception:
                    pass
                self._srv = None
            self._port = 0
            self._url = ""


_RELAY = GeminiRelayServer()
_REGISTERED_ATEXIT = False
_ACTIVE_DATA_DIRS: set[Path] = set()


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _is_loopback_relay_url(url: str) -> bool:
    return isinstance(url, str) and url.startswith(_LOOPBACK_PREFIX)


def _port_open(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        with socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 80), timeout=0.35):
            return True
    except OSError:
        return False


def _default_cline_data_dir() -> Path:
    try:
        import hub_paths as _hp
        return _hp.get_portable_cline_data_dir()
    except Exception:
        return Path(__file__).resolve().parent.parent / "Cline" / "data"


def apply_gemini_base_url(base_url: str | None, data_dir: Path | None = None) -> None:
    """Set or clear the loopback Gemini baseUrl in isolated portable Cline\\data providers.json & globalState.json."""
    d = data_dir or _default_cline_data_dir()
    prov_path = d / "settings" / "providers.json"
    gs_path = d / "globalState.json"

    prov_doc = _read_json(prov_path)
    provs = prov_doc.get("providers")
    if isinstance(provs, dict) and isinstance(provs.get("gemini"), dict):
        st = provs["gemini"].get("settings")
        if isinstance(st, dict):
            changed = False
            if base_url:
                if st.get("baseUrl") != base_url:
                    st["baseUrl"] = base_url
                    changed = True
            else:
                if _is_loopback_relay_url(str(st.get("baseUrl") or "")):
                    st.pop("baseUrl", None)
                    changed = True
            if changed:
                _write_json(prov_path, prov_doc)

    gs_doc = _read_json(gs_path)
    if gs_doc:
        changed = False
        if base_url:
            if gs_doc.get("geminiBaseUrl") != base_url:
                gs_doc["geminiBaseUrl"] = base_url
                changed = True
        else:
            if _is_loopback_relay_url(str(gs_doc.get("geminiBaseUrl") or "")):
                gs_doc.pop("geminiBaseUrl", None)
                changed = True
        if changed:
            _write_json(gs_path, gs_doc)


def cleanup_stale_relay_urls(data_dir: Path | None = None) -> bool:
    """Remove any dead 127.0.0.1 Gemini baseUrl left behind by a crashed session."""
    d = data_dir or _default_cline_data_dir()
    prov_doc = _read_json(d / "settings" / "providers.json")
    gs_doc = _read_json(d / "globalState.json")
    cand = (
        (((prov_doc.get("providers") or {}).get("gemini") or {}).get("settings") or {}).get("baseUrl")
        or gs_doc.get("geminiBaseUrl")
        or ""
    )
    if _is_loopback_relay_url(str(cand)) and not _port_open(str(cand)):
        apply_gemini_base_url(None, data_dir=d)
        return True
    return False


def ensure_gemini_relay(data_dir: Path | None = None) -> str:
    """Start the loopback Gemini relay (or reuse an already-live relay) and point portable Cline to it."""
    global _REGISTERED_ATEXIT
    d = data_dir or _default_cline_data_dir()
    prov_doc = _read_json(d / "settings" / "providers.json")
    cur_url = str((((prov_doc.get("providers") or {}).get("gemini") or {}).get("settings") or {}).get("baseUrl") or "")
    if _is_loopback_relay_url(cur_url) and _port_open(cur_url):
        return cur_url
    url = _RELAY.start()
    apply_gemini_base_url(url, data_dir=d)
    _ACTIVE_DATA_DIRS.add(d)
    if not _REGISTERED_ATEXIT:
        atexit.register(stop_gemini_relay)
        _REGISTERED_ATEXIT = True
    return url


def stop_gemini_relay(data_dir: Path | None = None) -> None:
    """Stop the loopback relay and remove any temporary 127.0.0.1 baseUrl."""
    targets = {data_dir} if data_dir else set(_ACTIVE_DATA_DIRS) or {Path.home() / ".cline" / "data"}
    for d in targets:
        try:
            apply_gemini_base_url(None, data_dir=d)
        except Exception:
            pass
    if data_dir is None:
        _ACTIVE_DATA_DIRS.clear()
        _RELAY.stop()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return True
    if os.name == "nt":
        SYNCHRONIZE = 0x00100000
        h = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not h:
            return False
        try:
            WAIT_TIMEOUT = 0x00000102
            return ctypes.windll.kernel32.WaitForSingleObject(h, 0) == WAIT_TIMEOUT
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _run_standalone_worker(parent_pid: int) -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _GeminiRelayHandler)
    srv.daemon_threads = True
    port = int(srv.server_address[1])
    print(f"RELAY_URL=http://127.0.0.1:{port}/v1beta", flush=True)

    def watch_parent() -> None:
        while _pid_alive(parent_pid):
            time.sleep(1.5)
        try:
            apply_gemini_base_url(None)
        except Exception:
            pass
        try:
            srv.shutdown()
        except Exception:
            pass

    if parent_pid > 0:
        threading.Thread(target=watch_parent, daemon=True).start()
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    if "--serve" in sys.argv:
        ppid = 0
        if "--parent-pid" in sys.argv:
            idx = sys.argv.index("--parent-pid")
            if idx + 1 < len(sys.argv):
                ppid = int(sys.argv[idx + 1])
        raise SystemExit(_run_standalone_worker(ppid))


    def do_DELETE(self) -> None:
        self._forward()

    def do_OPTIONS(self) -> None:
        self._forward()
