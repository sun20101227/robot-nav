"""HTTP transport for the Authority (stdlib only; same rules as the Kotlin NavHttpServer).

Same-origin only (Host allow-list, Origin / Sec-Fetch-Site checks), no query strings, JSON bodies <= 256 KiB,
every write needs X-Robot-Request: 1, every identity is rate limited (lock-stop is exempt), and the pages are a
fixed allow-list served with a strict CSP. Tokens never appear in logs.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Iterable, Optional

from .core import Authority, AuthorityError, Identity

MAX_BODY = 262_144
PBKDF2_ROUNDS = 120_000
SESSION_TTL_S = 4 * 3600
LOGIN_MAX_PER_MIN = 5
STATIC_FILES = {
    "/": "index.html", "/index.html": "index.html", "/display.html": "display.html",
    "/app.js": "app.js", "/display.js": "display.js", "/common.js": "common.js",
    "/map.js": "map.js", "/style.css": "style.css",
    "/theme-init.js": "theme-init.js", "/favicon.svg": "favicon.svg",
    # Self-hosted third-party UI (no CDN; the CSP stays script/style-src 'self').
    "/vendor/tabler.min.css": "vendor/tabler.min.css",
    "/vendor/tabler-icons.min.css": "vendor/tabler-icons.min.css",
    "/vendor/leaflet.css": "vendor/leaflet.css",
    "/vendor/leaflet.esm.js": "vendor/leaflet.esm.js",
    "/vendor/nouislider.min.css": "vendor/nouislider.min.css",
    "/vendor/nouislider.mjs": "vendor/nouislider.mjs",
    "/vendor/nipplejs.mjs": "vendor/nipplejs.mjs",
    "/vendor/fonts/tabler-icons-subset.woff2": "vendor/fonts/tabler-icons-subset.woff2",
    "/vendor/fonts/tabler-icons-filled-subset.woff2": "vendor/fonts/tabler-icons-filled-subset.woff2",
    "/vendor/images/layers.png": "vendor/images/layers.png",
    "/vendor/images/layers-2x.png": "vendor/images/layers-2x.png",
    "/vendor/images/marker-icon.png": "vendor/images/marker-icon.png",
    "/vendor/images/marker-icon-2x.png": "vendor/images/marker-icon-2x.png",
    "/vendor/images/marker-shadow.png": "vendor/images/marker-shadow.png",
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; "
       "object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
BEARER = re.compile(r"^Bearer ([a-f0-9]{64})$")
JSON_TYPE = re.compile(r"^application/json(\s*;.*)?$", re.IGNORECASE)
RATE = {"controller": 40, "remote": 40, "observer": 10, "assistant": 6}


class LocalHosts:
    """Host values for "auto": this machine's own names and IPv4 addresses, with the gateway's port.

    Own interface addresses and its own (mDNS) name cannot be rebound by a foreign DNS name, so they keep the point
    of the Host check while the Pi's DHCP address needs no configuration. Re-read every 10 s.
    """

    def __init__(self, port: int, extra: Iterable[str] = (), run=subprocess.run, hostname=socket.gethostname,
                 clock=time.monotonic):
        self.port, self.extra = port, set(extra)
        self.run, self.hostname, self.clock = run, hostname, clock
        self.cached, self.until, self.found = set(), -1.0, set()
        self._refresh = threading.Lock()      # concurrent requests must not each spawn `ip`

    def addresses(self):
        """None on failure: a missing `ip` must not blank the allow-list and 403 every request."""
        try:
            out = self.run(["ip", "-4", "-o", "addr", "show"], capture_output=True, text=True, timeout=1).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        # "2: wlan0    inet 192.168.1.20/24 brd ... scope global dynamic wlan0"
        return set(re.findall(r"\binet (\d{1,3}(?:\.\d{1,3}){3})/", out))

    def __call__(self):
        now = self.clock()
        if now < self.until:
            return self.cached
        with self._refresh:
            if self.clock() < self.until:          # another thread refreshed while we waited
                return self.cached
            found = self.addresses()
            if found:
                self.found = found          # keep the last good list when `ip` is missing or slow
            name = self.hostname().split(".")[0]
            names = {"localhost", "127.0.0.1", name, f"{name}.local"} | self.found
            self.cached = {f"{n}:{self.port}" for n in names if n} | self.extra
            self.until = self.clock() + 10.0
        return self.cached


class Gateway:
    def __init__(self, authority: Authority, web_dir: str, allowed_hosts,
                 map_view: Callable[[], dict], sim_control: Optional[Callable[[str, dict], None]] = None,
                 password_file: str = ""):
        self.authority = authority
        self.web_dir = web_dir
        self.password_file = password_file
        self.sessions = {}          # sha256(session token) -> (role, expiry)
        self.login_hits = {}        # client ip -> [timestamps]
        self.login_fails = {}       # client ip -> (consecutive failures, next attempt time)
        self._lock = threading.Lock()
        # A fixed list, or a callable such as LocalHosts that returns the current set.
        self.allowed_hosts = allowed_hosts if callable(allowed_hosts) else set(allowed_hosts)
        self.map_view = map_view
        self.sim_control = sim_control
        self.server: Optional[ThreadingHTTPServer] = None

    # ---------- password login ----------
    def _login_allowed(self, client_ip: str) -> bool:
        now = time.time()
        with self._lock:
            _, next_at = self.login_fails.get(client_ip, (0, 0.0))
            if now < next_at:
                return False
            # Drop stale sources so a long uptime does not grow these maps without bound.
            for ip in [k for k, v in self.login_hits.items() if not v or now - max(v) >= 60]:
                self.login_hits.pop(ip, None)
            for ip in [k for k, v in self.login_fails.items() if v[1] <= now and v[0] == 0]:
                self.login_fails.pop(ip, None)
            hits = [t for t in self.login_hits.get(client_ip, []) if now - t < 60]
            if len(hits) >= LOGIN_MAX_PER_MIN:
                self.login_hits[client_ip] = hits
                return False
            hits.append(now)
            self.login_hits[client_ip] = hits
            return True

    def _note_login_failure(self, client_ip: str) -> None:
        """Exponential backoff per source: 1 s, 2 s, 4 s ... capped at 60 s."""
        now = time.time()
        with self._lock:
            count = self.login_fails.get(client_ip, (0, 0.0))[0] + 1
            delay = min(60.0, 2.0 ** min(count - 1, 6))
            self.login_fails[client_ip] = (count, now + delay)

    def _note_login_success(self, client_ip: str) -> None:
        with self._lock:
            self.login_fails.pop(client_ip, None)
            self.login_hits.pop(client_ip, None)

    def _issue_session(self, role: str = "controller") -> str:
        token = secrets.token_hex(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = time.time()
        with self._lock:
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now}
            self.sessions[digest] = (role, now + SESSION_TTL_S)
        return token

    def _session_identity(self, token: str):
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = time.time()
        with self._lock:
            entry = self.sessions.get(digest)
            if not entry or entry[1] <= now:
                self.sessions.pop(digest, None)
                return None
            return Identity(role=entry[0], key=digest)
    def _read_password(self):
        try:
            with open(self.password_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _check_password(self, password: str) -> bool:
        data = self._read_password()
        if not data:
            return False
        try:
            salt = bytes.fromhex(data["salt"])
            rounds = int(data.get("rounds", PBKDF2_ROUNDS))
            expected = data["hash"]
        except (KeyError, TypeError, ValueError):
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds).hex()
        return hmac.compare_digest(digest, expected)

    def _set_password(self, password: str) -> None:
        if not self.password_file:
            raise OSError("未配置密码文件路径")
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS).hex()
        tmp = self.password_file + ".tmp"
        os.makedirs(os.path.dirname(self.password_file) or ".", exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"salt": salt.hex(), "hash": digest, "rounds": PBKDF2_ROUNDS}, f)
        os.replace(tmp, self.password_file)

    # ---------- request handling (transport independent, so it can be tested directly) ----------
    def handle(self, method: str, raw_path: str, headers, read_body: Callable[[int], bytes], client_ip: str = ""):
        """Returns (status, content_type, body_bytes, cache_control)."""
        try:
            host = headers.get("host") or ""
            allowed = self.allowed_hosts() if callable(self.allowed_hosts) else self.allowed_hosts
            if host not in allowed:
                return self._error(403, "Host不允许")
            origin = headers.get("origin")
            if (origin is not None and origin != f"http://{host}") or headers.get("sec-fetch-site") == "cross-site":
                return self._error(403, "不允许跨源请求")
            if raw_path.startswith("/api/") and ("?" in raw_path or "#" in raw_path):
                return self._error(400, "地址不能含查询参数")
            # Static assets may carry a cache-busting query (e.g. the icon font); fragments never reach us.
            path = raw_path.split("?", 1)[0].split("#", 1)[0]
            if not path.startswith("/api/"):
                if method != "GET":
                    return self._error(405, "方法不支持")
                name = STATIC_FILES.get(path)
                if name is None:
                    return self._error(404, "资源不存在")
                try:
                    with open(os.path.join(self.web_dir, name), "rb") as f:
                        data = f.read()
                except OSError:
                    return self._error(404, "资源不存在")
                if name.endswith(".css"):
                    mime = "text/css"
                elif name.endswith((".js", ".mjs")):
                    mime = "text/javascript"
                elif name.endswith(".woff2"):
                    mime = "font/woff2"
                elif name.endswith(".woff"):
                    mime = "font/woff"
                elif name.endswith(".png"):
                    mime = "image/png"
                elif name.endswith(".svg"):
                    mime = "image/svg+xml"
                else:
                    mime = "text/html"
                return 200, f"{mime}; charset=utf-8" if mime.startswith(("text", "image/svg")) else mime, data, "no-cache"
            if method not in ("GET", "POST"):
                return self._error(405, "方法不支持")
            if method == "POST" and headers.get("x-robot-request") != "1":
                return self._error(403, "缺少操作标识")
            a = self.authority
            body = (lambda: self._body(headers, read_body))
            # Pairing is the only unauthenticated API; it is globally rate limited.
            if path == "/api/pair" and method == "POST":
                a.rate_limit("pair", 5)
                return self._json(200, a.pair_request(body()))
            if path == "/api/pair/status" and method == "POST":
                a.rate_limit("pair-status", 10)
                return self._json(200, a.pair_status(body()))
            # Password login: the only unauthenticated credential check besides pairing.
            if path == "/api/login" and method == "POST":
                a.rate_limit("login", 8)
                if not self._login_allowed(client_ip):
                    return self._error(429, "尝试次数过多，请一分钟后再试")
                b = body()
                if not isinstance(b, dict) or not isinstance(b.get("password"), str):
                    return self._error(422, "密码格式不正确")
                if not self._check_password(b["password"]):
                    self._note_login_failure(client_ip)
                    return self._error(401, "密码错误")
                self._note_login_success(client_ip)
                return self._json(200, {"token": self._issue_session("controller"), "role": "controller",
                                        "expiresInS": SESSION_TTL_S})
            m = BEARER.match(headers.get("authorization") or "")
            ident = a.identify(m.group(1) if m else None)
            if ident is None and m:
                ident = self._session_identity(m.group(1))
            if ident is None:
                return self._error(401, "请输入有效令牌或完成手机配对")
            exempt = method == "POST" and (path == "/api/stop" or (ident.role == "assistant" and path == "/api/assistant/stop"))
            if not exempt:
                a.rate_limit(ident.key, RATE[ident.role])
            if path == "/api/capabilities" and method == "GET":
                return self._json(200, a.capabilities(ident))
            if path.startswith("/api/assistant/"):
                if ident.role != "assistant":
                    return self._error(403, "该身份没有接口权限")
                if path == "/api/assistant/state" and method == "GET":
                    return self._json(200, a.assistant_state())
                if path == "/api/assistant/goal" and method == "POST":
                    return self._json(200, a.propose_goal(body()))
                if path == "/api/assistant/stop" and method == "POST":
                    body()
                    return self._json(200, a.assistant_stop())
                return self._error(404, "助手接口不存在")
            if ident.role == "assistant":
                return self._error(403, "该身份没有接口权限")
            if path == "/api/state" and method == "GET":
                return self._json(200, a.state(ident))
            if path == "/api/map" and method == "GET":
                return self._json(200, self.map_view())
            if ident.role == "observer":
                return self._error(403, "只读身份不能操作")
            if path == "/api/logs" and method == "GET":
                return self._json(200, a.logs())
            if path == "/api/logout" and method == "POST":
                body()
                if len(ident.key) == 64:
                    with self._lock:
                        self.sessions.pop(ident.key, None)
                return self._json(200, {"ok": True})
            if path == "/api/login/set" and method == "POST":
                if ident.role != "controller":
                    return self._error(403, "只有控制端可以设置密码")
                b = body()
                pwd = b.get("password") if isinstance(b, dict) else None
                if not isinstance(pwd, str) or len(pwd) < 8:
                    return self._error(422, "密码至少 8 位")
                self._set_password(pwd)
                with self._lock:
                    self.sessions.clear()
                return self._json(200, {"ok": True})
            if path == "/api/stop" and method == "POST":
                return self._json(200, a.soft_stop(ident, body()))
            if path == "/api/lease" and method == "POST":
                return self._json(200, a.acquire(ident, body()))
            if path == "/api/control" and method == "POST":
                return self._json(200, a.command(ident, body()))
            if path == "/api/sim" and method == "POST":
                if self.sim_control is None or ident.role != "controller":
                    return self._error(403, "仅仿真模式下的车上控制端可用")
                b = body()
                if not isinstance(b, dict) or not isinstance(b.get("name"), str):
                    return self._error(422, "缺少 name")
                with a.lock:
                    self.sim_control(b["name"], b)
                return self._json(200, a.state(ident))
            return self._error(404, "接口不存在")
        except AuthorityError as e:
            return self._error(e.status, str(e))
        except Exception:  # noqa: BLE001 - never leak internals; never grant motion on an error
            return self._error(500, "服务处理失败，未授予运动许可")

    @staticmethod
    def _body(headers, read_body):
        if not JSON_TYPE.match(headers.get("content-type") or ""):
            raise AuthorityError(415, "需要JSON请求")
        try:
            length = int(headers.get("content-length"))
        except (TypeError, ValueError):
            raise AuthorityError(411, "需要 Content-Length")
        if length < 0 or length > MAX_BODY:
            raise AuthorityError(413, "请求过大")
        data = read_body(length)
        if len(data) != length:
            raise AuthorityError(400, "请求体不完整")
        try:
            return json.loads(data.decode("utf-8"))
        except Exception:  # noqa: BLE001
            raise AuthorityError(400, "JSON无效")

    @staticmethod
    def _json(status, obj):
        return status, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8"), "no-store"

    def _error(self, status, message):
        return self._json(status, {"error": message})

    # ---------- server ----------
    def start(self, bind: str, port: int) -> ThreadingHTTPServer:
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "yachiyo-operator"
            sys_version = ""

            def _run(self):
                headers = {k.lower(): v for k, v in self.headers.items()}
                status, ctype, data, cache = gateway.handle(self.command, self.path, headers, self.rfile.read,
                                                            client_ip=self.client_address[0])
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", cache)
                self.send_header("Content-Security-Policy", CSP)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _run

            def log_message(self, fmt, *args):  # request lines only ever contain paths; keep the console quiet
                pass

        self.server = ThreadingHTTPServer((bind, port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, name="operator-http", daemon=True).start()
        return self.server

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
