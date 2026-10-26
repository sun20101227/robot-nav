"""Standard-library navigation HTTP client for the voice assistant.

Speaks contract v1 (Node simulation service) and v2 (ROS 2 operator gateway, yachiyo_operator).
Simulation only unless the caller passes allow_hardware=True; even then the assistant can only
read state, propose a goal for human adoption and request a software lock-stop.
Importing this module performs no credential or network I/O and needs no MCP SDK.
Capability negotiation is explicit; it never delays an emergency software stop.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import math
import os
from pathlib import Path
import queue
import re
import socket
import ssl
import stat
import threading
import time
import unicodedata
from urllib.parse import urlsplit
import uuid

DEFAULT_URL = "http://127.0.0.1:8766"
DEFAULT_TOKEN_FILE = Path(__file__).resolve().parent / "web" / ".dual-data" / "assistant.token"
TIMEOUT = 2.0
MAX_RESPONSE = 256 * 1024
MAX_SAFE_INTEGER = 9007199254740991
COORDINATE_LIMIT = 1000
# v1 (Node service) and v2 (operator gateway: ARMED = waiting for the button on the car).
STATES = frozenset(("IDLE", "READY", "RUNNING", "PAUSED", "ARRIVED", "LOCKED", "ARMED", "NAVIGATING", "MANUAL"))
STATE_KEYS = frozenset(("bootId", "configRevision", "simulationOnly", "hardwareEnabled",
                        "state", "reason", "pose", "target", "pendingGoal"))
CAPABILITY_KEYS = frozenset(("apiVersion", "mode", "hardwareEnabled", "role", "operations",
                             "units", "limits", "requiresHumanApproval"))
OPERATIONS = frozenset(("get_navigation_state", "propose_navigation_goal", "stop_navigation"))


class NavigationError(Exception):
    """Only fixed, credential-free messages may be exposed through this exception."""


def finite(value, low=-COORDINATE_LIMIT, high=COORDINATE_LIMIT):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value) and low <= value <= high
    except (ValueError, OverflowError):
        return False


def exact(value, keys):
    return type(value) is dict and set(value) == set(keys)


def integer(value, maximum=MAX_SAFE_INTEGER):
    return type(value) is int and 0 <= value <= maximum


def valid_uuid(value):
    try:
        return type(value) is str and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def point(value):
    return type(value) is list and len(value) == 2 and all(finite(v) for v in value)


def valid_text(value, maximum):
    return (type(value) is str and len(value) <= maximum
            and all(not unicodedata.category(c).startswith("C")
                    and unicodedata.category(c) not in ("Zl", "Zp") for c in value))


def parse_url(url):
    """Only a configured origin: literal loopback HTTP or verified HTTPS."""
    try:
        if (type(url) is not str or not 1 <= len(url) <= 2048
                or any(ord(c) < 33 or ord(c) > 126 for c in url)
                or any(c in url for c in "@?#\\%")):
            raise ValueError
        parts = urlsplit(url)
        if (parts.scheme not in ("http", "https") or not parts.hostname
                or parts.path not in ("", "/") or parts.username is not None
                or parts.password is not None or parts.netloc.endswith(":")):
            raise ValueError
        host = parts.hostname
        port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
        if not 1 <= port <= 65535:
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if parts.scheme == "http" and (address is None or not address.is_loopback
                                       or getattr(address, "ipv4_mapped", None) is not None):
            raise ValueError
        if address is None and (len(host) > 253 or not all(
                re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                for label in host.split("."))):
            raise ValueError
        return parts.scheme, host, port
    except (ValueError, TypeError, AttributeError):
        raise NavigationError("Invalid service origin: use literal loopback HTTP or verified HTTPS.") from None


def load_token(filename):
    """Read only a local, bounded, private regular file; never print its contents."""
    descriptor = None
    try:
        raw_path = os.fspath(filename)
        if type(raw_path) is not str or raw_path.startswith(("\\\\", "//")) or "://" in raw_path:
            raise ValueError
        path = Path(raw_path).expanduser()
        if os.name == "nt":
            import ctypes
            # Reject mapped network drives before touching file metadata.
            if ctypes.windll.kernel32.GetDriveTypeW(str(path.absolute().anchor)) == 4:
                raise ValueError
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError
        resolved = path.resolve(strict=True)
        if str(resolved).startswith(("\\\\", "//")):
            raise ValueError
        if os.name == "nt" and ctypes.windll.kernel32.GetDriveTypeW(str(resolved.anchor)) == 4:
            raise ValueError
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
        descriptor = os.open(path, flags)
        after = os.fstat(descriptor)
        if (not stat.S_ISREG(after.st_mode) or after.st_nlink != 1 or after.st_size > 128
                or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)):
            raise ValueError
        if os.name == "posix" and (after.st_uid != os.getuid() or after.st_mode & 0o077):
            raise ValueError
        token = os.read(descriptor, 129).decode("ascii")
        if token.endswith("\r\n"):
            token = token[:-2]
        elif token.endswith("\n"):
            token = token[:-1]
        if not re.fullmatch(r"[a-f0-9]{64}", token):
            raise ValueError
        return token
    except (OSError, ValueError, TypeError, UnicodeError):
        raise NavigationError("Invalid local assistant token file; expected one private 64-character hex token.") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def decode_json(raw):
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    def reject_constant(_value):
        raise ValueError

    def check_tree(value, depth=0):
        if depth > 12:
            raise ValueError
        if type(value) in (int, float) and not finite(value, -MAX_SAFE_INTEGER, MAX_SAFE_INTEGER):
            raise ValueError
        if type(value) is dict:
            for child in value.values():
                check_tree(child, depth + 1)
        elif type(value) is list:
            for child in value:
                check_tree(child, depth + 1)

    try:
        if type(raw) is not bytes or len(raw) > MAX_RESPONSE:
            raise ValueError
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs, parse_constant=reject_constant)
        check_tree(value)
        return value
    except (ValueError, UnicodeError, RecursionError, OverflowError):
        raise NavigationError("Invalid bounded JSON response.") from None


def _hardware_flag(simulation_only, hardware_enabled, allow_hardware):
    """Simulation (True, False) always; the real robot (False, True) only when explicitly allowed."""
    if simulation_only is True and hardware_enabled is False:
        return False
    if allow_hardware is True and simulation_only is False and hardware_enabled is True:
        return True
    raise NavigationError("Unknown or unsafe navigation state response.")


def validate_state(value, allow_hardware=False):
    if (not exact(value, STATE_KEYS) or not valid_uuid(value["bootId"])
            or not integer(value["configRevision"])
            or type(value["state"]) is not str
            or value["state"] not in STATES or not valid_text(value["reason"], 4000)):
        raise NavigationError("Unknown or unsafe navigation state response.")
    _hardware_flag(value["simulationOnly"], value["hardwareEnabled"], allow_hardware)
    pose = value["pose"]
    # null means "localisation unavailable" (the vehicle is then locked or cannot start).
    if pose is not None and (not exact(pose, ("x", "y", "yaw")) or not finite(pose["x"]) or not finite(pose["y"])
            or not finite(pose["yaw"], -MAX_SAFE_INTEGER, MAX_SAFE_INTEGER)):
        raise NavigationError("Invalid navigation pose.")
    if value["target"] is not None and not point(value["target"]):
        raise NavigationError("Invalid navigation target.")
    pending = value["pendingGoal"]
    if pending is not None:
        if (not exact(pending, ("id", "bootId", "configRevision", "target", "remainingMs"))
                or not valid_uuid(pending["id"]) or pending["bootId"] != value["bootId"]
                or type(pending["configRevision"]) is not int
                or pending["configRevision"] != value["configRevision"]
                or not point(pending["target"]) or not finite(pending["remainingMs"], 0, 30000)):
            raise NavigationError("Invalid pending human-approval goal.")
    return value


def validate_capabilities(value, allow_hardware=False):
    """Fail closed on unknown fields, roles, unsupported contracts or hardware not explicitly allowed."""
    if (not exact(value, CAPABILITY_KEYS)
            or type(value["apiVersion"]) is not str
            or re.fullmatch(r"[12]\.(?:0|[1-9][0-9]*)", value["apiVersion"]) is None
            or type(value["hardwareEnabled"]) is not bool
            or (value["mode"], value["hardwareEnabled"]) not in (
                (("network-simulation", False), ("hardware", True)) if allow_hardware is True
                else (("network-simulation", False),))
            or value["role"] != "assistant"
            or value["requiresHumanApproval"] is not True):
        raise NavigationError("Unknown or unsafe navigation capabilities response.")
    operations = value["operations"]
    if (type(operations) is not list or len(operations) != len(OPERATIONS)
            or any(type(operation) is not str for operation in operations)
            or set(operations) != OPERATIONS):
        raise NavigationError("Unsupported navigation capabilities operations.")
    if (not exact(value["units"], ("position", "angle", "duration"))
            or value["units"] != {"position": "m", "angle": "rad", "duration": "ms"}):
        raise NavigationError("Unsupported navigation capabilities units.")
    limits = value["limits"]
    if (not exact(limits, ("proposalTtlMs", "controlLeaseMs"))
            or type(limits["proposalTtlMs"]) is not int or limits["proposalTtlMs"] != 30000
            or type(limits["controlLeaseMs"]) is not int or limits["controlLeaseMs"] != 1500):
        raise NavigationError("Unsupported navigation capabilities limits.")
    return value


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise NavigationError("Navigation request timed out; outcome is unconfirmed.")
    return remaining


def _connect_socket(host, port, deadline):
    # A DNS timeout must not leave a worker capable of sending a late POST.
    # The daemon worker resolves names only; all authenticated I/O stays here.
    resolved = queue.Queue(maxsize=1)

    def resolve():
        try:
            resolved.put(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except OSError:
            resolved.put(None)

    threading.Thread(target=resolve, daemon=True).start()
    try:
        addresses = resolved.get(timeout=_remaining(deadline))
    except queue.Empty:
        raise NavigationError("Navigation name resolution timed out.") from None
    if not addresses:
        raise NavigationError("Navigation service name resolution failed.")
    for family, kind, protocol, _, address in addresses:
        sock = socket.socket(family, kind, protocol)
        try:
            sock.settimeout(_remaining(deadline))
            sock.connect(address)
            return sock
        except (OSError, NavigationError):
            sock.close()
            _remaining(deadline)
    raise NavigationError("Navigation service connection failed.")


class NavigationClient:
    """Fixed endpoints; no proxy environment, redirects, retries or control lease."""

    def __init__(self, url=DEFAULT_URL, token_file=DEFAULT_TOKEN_FILE, allow_hardware=False):
        self._endpoint = parse_url(url)
        self._token_file = token_file
        self._allow_hardware = allow_hardware is True

    def _request(self, method, path, payload=None):
        if (method, path) not in (("GET", "/api/capabilities"), ("GET", "/api/assistant/state"),
                                  ("POST", "/api/assistant/goal"), ("POST", "/api/assistant/stop")):
            raise NavigationError("Unsupported navigation endpoint.")
        token = load_token(self._token_file)
        body = None if payload is None else json.dumps(payload, allow_nan=False).encode("utf-8")
        headers = {"Authorization": "Bearer " + token, "Accept": "application/json",
                   "Accept-Encoding": "identity", "Connection": "close"}
        if method == "POST":
            headers.update({"Content-Type": "application/json", "X-Robot-Request": "1"})
        scheme, host, port = self._endpoint
        connection = response = sock = timer = None
        deadline = time.monotonic() + TIMEOUT
        try:
            # http.client never consults HTTP(S)_PROXY, ALL_PROXY or .netrc.
            context = ssl.create_default_context() if scheme == "https" else None
            sock = _connect_socket(host, port, deadline)
            if context is not None:
                sock.settimeout(_remaining(deadline))
                sock = context.wrap_socket(sock, server_hostname=host)
            sock.settimeout(_remaining(deadline))
            connection = http.client.HTTPConnection(host, port, timeout=_remaining(deadline))
            connection.sock = sock

            def abort():
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            timer = threading.Timer(_remaining(deadline), abort)
            timer.daemon = True
            timer.start()
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            if response.status != 200:
                # Never echo response bodies, URLs, headers or exception text.
                raise NavigationError("Navigation service rejected the request; outcome is unconfirmed.")
            if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                raise NavigationError("Navigation response must be application/json.")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise NavigationError("Compressed navigation responses are not accepted.")
            length = response.getheader("Content-Length")
            if length is not None and (not re.fullmatch(r"[0-9]{1,8}", length) or int(length) > MAX_RESPONSE):
                raise NavigationError("Navigation response exceeds the 256 KiB limit or has invalid length.")
            chunks, size = [], 0
            while True:
                sock.settimeout(_remaining(deadline))
                chunk = response.read1(min(16384, MAX_RESPONSE + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_RESPONSE:
                    raise NavigationError("Navigation response exceeds the 256 KiB limit.")
                if response.isclosed():
                    break
            _remaining(deadline)
            if length is not None and size != int(length):
                raise NavigationError("Truncated navigation response.")
            raw = b"".join(chunks)
            # Reject credential reflections, including JSON-escaped strings and keys.
            if token.encode("ascii") in raw:
                raise NavigationError("Unsafe navigation response.")
            value = decode_json(raw)
            if token in json.dumps(value, ensure_ascii=True):
                raise NavigationError("Unsafe navigation response.")
            if path == "/api/capabilities":
                return validate_capabilities(value, self._allow_hardware)
            return validate_state(value, self._allow_hardware)
        except (OSError, http.client.HTTPException, ValueError, OverflowError):
            raise NavigationError("Navigation network, TLS verification or HTTP read failed; outcome is unconfirmed.") from None
        finally:
            if timer is not None:
                timer.cancel()
                timer.join()
            if response is not None:
                response.close()
            if connection is not None:
                connection.close()
            if sock is not None:
                sock.close()

    def get_capabilities(self):
        """Explicitly negotiate the assistant simulation contract; never grants control."""
        return self._request("GET", "/api/capabilities")

    def get_navigation_state(self):
        state = self._request("GET", "/api/assistant/state")
        if state["hardwareEnabled"]:
            return {"status": "robot_state", "message": (
                "Real robot state, read only. Reading it grants no movement or control."), "navigation": state}
        return {"status": "simulation_state", "message": "Simulation only; hardware is disabled.",
                "navigation": state}

    def propose_navigation_goal(self, x, y):
        if not finite(x) or not finite(y):
            raise NavigationError("Goal coordinates must be finite numbers within [-1000, 1000] metres.")
        before = self._request("GET", "/api/assistant/state")
        state = self._request("POST", "/api/assistant/goal", {
            "bootId": before["bootId"], "configRevision": before["configRevision"], "target": [x, y]})
        pending = state["pendingGoal"]
        if (state["bootId"] != before["bootId"] or state["configRevision"] != before["configRevision"]
                or pending is None or pending["target"] != [x, y] or pending["remainingMs"] <= 0):
            raise NavigationError("Goal proposal was not confirmed; do not claim acceptance or motion.")
        if state["hardwareEnabled"]:
            message = ("Goal proposal only: a person must adopt it in the console, slide to start and press the "
                       "start button on the robot. This tool does not plan, unlock, start or resume navigation.")
        else:
            message = ("Goal proposal only: pending explicit human adoption in the navigation console. "
                       "This tool does not plan, unlock, start or resume navigation. Simulation only; hardware disabled.")
        return {"status": "pending_human_approval", "message": message, "navigation": state}

    def stop_navigation(self):
        state = self._request("POST", "/api/assistant/stop", {})
        if state["state"] != "LOCKED":
            raise NavigationError("Software stop was not confirmed; do not claim that navigation stopped.")
        if state["hardwareEnabled"]:
            return {"status": "software_locked", "message": (
                "The gateway confirmed software lock-stop (motion commands blocked, stop sent to the motor "
                "controller). This is not a physical emergency stop; if the robot still moves, people nearby "
                "must use the red emergency stop button."), "navigation": state}
        return {"status": "simulation_locked", "message": (
            "The simulation service confirmed software lock-stop. This is not a physical emergency stop "
            "or confirmation that real hardware has stopped; hardware is disabled."), "navigation": state}
