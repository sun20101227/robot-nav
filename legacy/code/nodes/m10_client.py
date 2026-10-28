#!/usr/bin/env python3
"""Read-only M10 node client. Python 3 standard library; no hardware control."""

import argparse
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import http.client
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import sys
import threading
import time
import unicodedata
from urllib.parse import urlsplit
import uuid


ROLES = dict(zip((f"M10-{i:02d}" for i in range(1, 9)), (
    "status", "mission", "localization", "proximity", "power", "diagnostics",
    "education", "logs",
)))
ROLE_LABELS = dict(zip(ROLES.values(), (
    "整车状态", "任务进度", "定位质量", "近距状态", "电源与温度观察",
    "数据质量", "教学展示", "日志维护",
)))
SENSOR_LABELS = {"front": "前方", "front-left": "左前", "front-right": "右前",
                 "left": "左侧", "right": "右侧"}
STATES = {"IDLE": "待机", "READY": "路径就绪", "RUNNING": "运行中",
          "PAUSED": "已暂停", "ARRIVED": "已到达", "LOCKED": "锁停"}
MAX_RESPONSE = 256 * 1024
TIMEOUT = 2.0
MAX_SAFE_INTEGER = 9007199254740991
MAX_FAILURES = 3
TOKEN_RE = re.compile(r"[a-f0-9]{64}\Z")
PRIVATE_V4 = tuple(ipaddress.ip_network(net) for net in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
))


class ClientError(Exception):
    """Only fixed, credential-free messages may be passed to this exception."""


class ValidationError(ClientError):
    pass


def finite(value, low=None, high=None):
    if type(value) not in (int, float):
        return False
    try:
        return (math.isfinite(value) and (low is None or value >= low)
                and (high is None or value <= high))
    except (OverflowError, ValueError):
        return False


def integer(value, low=0, high=MAX_SAFE_INTEGER):
    return type(value) is int and low <= value <= high


def text(value, maximum, minimum=0):
    # Reject terminal escapes, bidi controls, lone surrogates and line injection.
    return (type(value) is str and minimum <= len(value) <= maximum
            and all(not unicodedata.category(c).startswith("C")
                    and unicodedata.category(c) not in ("Zl", "Zp") for c in value))


def exact(value, keys):
    return type(value) is dict and set(value) == set(keys)


def valid_uuid(value):
    if type(value) is not str:
        return False
    try:
        return str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


@dataclass(frozen=True)
class Endpoint:
    scheme: str
    host: str
    port: int


def parse_server(server, allow_insecure=False):
    """Literal RFC1918/loopback IPv4 only: no DNS, proxy, userinfo or URL path."""
    if type(server) is not str or len(server) > 200 or any(c.isspace() for c in server):
        raise ValidationError("服务地址无效；只允许私网或回环 IPv4 的 HTTP(S) origin")
    try:
        parts = urlsplit(server)
        if (parts.scheme not in ("http", "https") or not parts.netloc
                or parts.path not in ("", "/") or parts.query or parts.fragment
                or "?" in server or "#" in server or "@" in server
                or parts.username is not None or parts.password is not None):
            raise ValueError
        address = ipaddress.IPv4Address(parts.hostname)
        if not any(address in network for network in PRIVATE_V4):
            raise ValueError
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if not 1 <= port <= 65535 or parts.netloc.endswith(":"):
            raise ValueError
        # Require the canonical spelling; no numeric, hexadecimal or escaped hosts.
        expected = str(address)
        if parts.netloc not in (expected, f"{expected}:{port}"):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("服务地址无效；只允许私网或回环 IPv4 的 HTTP(S) origin") from None
    if parts.scheme == "http" and not address.is_loopback and not allow_insecure:
        raise ValidationError("非回环明文 HTTP 必须显式传 --allow-insecure，仅限隔离仿真台架")
    return Endpoint(parts.scheme, str(address), port)


def load_token(filename):
    """Read a private regular file, never a symlink/device/pipe or a remote URL."""
    descriptor = None
    try:
        path = Path(filename)
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
        descriptor = os.open(str(path), flags)
        after = os.fstat(descriptor)
        if (not stat.S_ISREG(after.st_mode) or after.st_nlink != 1
                or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)
                or after.st_size > 128):
            raise ValueError
        if os.name == "posix" and (after.st_uid != os.getuid() or after.st_mode & 0o077):
            raise ValueError
        raw = os.read(descriptor, 129)
        if len(raw) > 128:
            raise ValueError
        # One optional line ending, no BOM, spaces, extra lines or header injection.
        token = raw.decode("ascii")
        if token.endswith("\r\n"):
            token = token[:-2]
        elif token.endswith("\n"):
            token = token[:-1]
        if not TOKEN_RE.fullmatch(token):
            raise ValueError
        return token
    except (OSError, ValueError, UnicodeError, TypeError):
        raise ValidationError("令牌文件无效：须为本人私有普通文件，内容为单个64位小写十六进制节点令牌") from None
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
        if type(value) in (float, int) and not finite(value):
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
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs,
                           parse_constant=reject_constant)
        check_tree(value)
        return value
    except (ValueError, UnicodeError, RecursionError, OverflowError):
        raise ValidationError("服务响应不是有界、有限、无重复字段的 UTF-8 JSON") from None


def validate_metrics(metrics):
    if (not exact(metrics, ("cpuTempC", "freeMemoryMb"))
            or metrics["cpuTempC"] is not None and not finite(metrics["cpuTempC"], -50, 200)
            or metrics["freeMemoryMb"] is not None and not finite(metrics["freeMemoryMb"], 0, 1e7)):
        raise ValidationError("本机测量字段不符合节点契约")
    return metrics


def validate_report(report):
    if (not exact(report, ("bootId", "nodeId", "session", "sequence", "uptimeS", "status", "summary", "metrics"))
            or type(report["nodeId"]) is not str or report["nodeId"] not in ROLES
            or not valid_uuid(report["bootId"]) or not valid_uuid(report["session"]) or not integer(report["sequence"])
            or not finite(report["uptimeS"], 0, 1e10)
            or type(report["status"]) is not str or report["status"] not in ("ok", "warning")
            or not text(report["summary"], 200)):
        raise ValidationError("本机报告不符合节点契约")
    validate_metrics(report["metrics"])
    return report


def validate_ack(value, node_id):
    if (not exact(value, ("accepted", "nodeId", "simulationOnly"))
            or value["accepted"] is not True or value["simulationOnly"] is not True
            or value["nodeId"] != node_id):
        raise ValidationError("报告确认格式或节点身份不匹配")
    return value


def validate_view(value, node_id):
    fields = ("bootId", "nodeId", "role", "label", "enabled", "simulationOnly",
              "state", "reason", "pose", "target", "sensors", "configRevision")
    if (not exact(value, fields) or not valid_uuid(value["bootId"])
            or value["nodeId"] != node_id or value["role"] != ROLES[node_id]
            or not text(value["label"], 40, 1) or type(value["enabled"]) is not bool
            or value["simulationOnly"] is not True or not text(value["reason"], 4000)
            or type(value["state"]) is not str or value["state"] not in STATES
            or not integer(value["configRevision"])):
        raise ValidationError("投影视图字段、身份、职责或仿真标识无效")
    pose, target, sensors = value["pose"], value["target"], value["sensors"]
    if not exact(pose, ("x", "y", "yaw")) or not all(finite(v) for v in pose.values()):
        raise ValidationError("投影视图位姿无效")
    if target is not None and (type(target) is not list or len(target) != 2
                               or not all(finite(v) for v in target)):
        raise ValidationError("投影视图目标无效")
    if type(sensors) is not list or len(sensors) != 5:
        raise ValidationError("投影视图测距字段无效")
    seen = set()
    for sensor in sensors:
        if (not exact(sensor, ("id", "distanceM", "valid", "ageMs"))
                or type(sensor["id"]) is not str or sensor["id"] not in SENSOR_LABELS
                or sensor["id"] in seen or not finite(sensor["distanceM"], 0)
                or type(sensor["valid"]) is not bool or not finite(sensor["ageMs"], 0)):
            raise ValidationError("投影视图测距字段无效")
        seen.add(sensor["id"])
    return value


class HttpTransport:
    """Direct connection: no environment proxies, redirects, cookies or code loads."""

    def __init__(self, endpoint, token):
        self.endpoint = endpoint
        self._token = token

    def request(self, method, path, payload=None):
        if (method, path) not in (("POST", "/api/node/report"), ("GET", "/api/node/view")):
            raise ValidationError("节点只能报告和读取自身投影")
        if method == "POST":
            validate_report(payload)
        elif payload is not None:
            raise ValidationError("只读请求不能携带数据")
        body = None if payload is None else json.dumps(payload, allow_nan=False).encode("utf-8")
        headers = {"Authorization": "Bearer " + self._token, "Accept": "application/json",
                   "Accept-Encoding": "identity", "Connection": "close"}
        if method == "POST":
            headers.update({"Content-Type": "application/json", "X-Robot-Request": "1"})
        connection = None
        response = None
        timer = None
        deadline = time.monotonic() + TIMEOUT
        try:
            if self.endpoint.scheme == "https":
                connection = http.client.HTTPSConnection(self.endpoint.host, self.endpoint.port,
                                                         timeout=TIMEOUT, context=ssl.create_default_context())
            else:
                connection = http.client.HTTPConnection(self.endpoint.host, self.endpoint.port, timeout=TIMEOUT)
            connection.connect()
            active_socket = connection.sock
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ClientError("请求超时")

            def abort_request():
                # Shut down the connected socket even if HTTPResponse now owns it.
                # This also bounds slow-drip headers, not only individual read calls.
                try:
                    active_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            timer = threading.Timer(remaining, abort_request)
            timer.daemon = True
            timer.start()
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            # Deliberately do not read/print error bodies (may contain credentials).
            if response.status != 200:
                if 300 <= response.status < 400:
                    raise ClientError("拒绝 HTTP 重定向；请核对受信任服务地址")
                raise ClientError("服务拒绝请求（HTTP %d）" % response.status)
            if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                raise ValidationError("响应类型必须为 application/json")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValidationError("不接受压缩响应")
            length = response.getheader("Content-Length")
            if length is not None and (not re.fullmatch(r"[0-9]{1,8}", length) or int(length) > MAX_RESPONSE):
                raise ValidationError("响应尺寸无效或超过256KiB")
            chunks, size = [], 0
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ClientError("响应读取超时")
                active_socket.settimeout(min(TIMEOUT, remaining))
                chunk = response.read1(min(16384, MAX_RESPONSE + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_RESPONSE:
                    raise ValidationError("响应超过256KiB")
            if length is not None and size != int(length):
                raise ValidationError("响应被截断")
            return decode_json(b"".join(chunks))
        except (OSError, http.client.HTTPException, ValueError, OverflowError):
            raise ClientError("网络连接、TLS证书校验或 HTTP 读取失败") from None
        finally:
            if timer is not None:
                timer.cancel()
                timer.join()
            if response is not None:
                response.close()
            if connection is not None:
                connection.close()


def read_local(path, limit):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            return None
        return raw.decode("ascii").strip()
    except (OSError, UnicodeError, ValueError):
        return None


@dataclass(frozen=True)
class Sample:
    uptime_s: object
    cpu_temp_c: object
    free_memory_mb: object

    def metrics(self):
        return {"cpuTempC": self.cpu_temp_c, "freeMemoryMb": self.free_memory_mb}


class LinuxSampler:
    def __init__(self, proc_root="/proc", thermal_root="/sys/class/thermal", platform=None):
        self.proc_root = Path(proc_root)
        self.thermal_root = Path(thermal_root)
        self.platform = sys.platform if platform is None else platform

    def sample(self):
        if not self.platform.startswith("linux"):
            return Sample(None, None, None)
        uptime = memory = temperature = None
        raw = read_local(self.proc_root / "uptime", 200)
        if raw:
            try:
                candidate = float(raw.split()[0])
                if finite(candidate, 0, 1e10):
                    uptime = candidate
            except (ValueError, IndexError):
                pass
        raw = read_local(self.proc_root / "meminfo", 65536)
        if raw:
            found = re.findall(r"^MemAvailable:[ \t]+([0-9]{1,16})[ \t]+kB\r?$", raw, re.MULTILINE)
            if len(found) == 1:
                candidate = int(found[0]) / 1024.0
                if finite(candidate, 0, 1e7):
                    memory = candidate
        try:
            # Only CPU-labelled zones. Never present a battery/GPU/ambient reading as CPU.
            zones = sorted(self.thermal_root.glob("thermal_zone*"))[:64]
            for zone in zones:
                name = read_local(zone / "type", 200)
                if not name or not ("cpu" in name.lower() or name.lower() == "x86_pkg_temp"):
                    continue
                raw = read_local(zone / "temp", 100)
                if raw and re.fullmatch(r"-?[0-9]{1,9}", raw):
                    candidate = int(raw) / 1000.0
                    if finite(candidate, -50, 200):
                        temperature = candidate
                        break
        except OSError:
            pass
        return Sample(uptime, temperature, memory)


class NodeClient:
    def __init__(self, node_id, transport, sampler=None, monotonic=time.monotonic):
        if type(node_id) is not str or node_id not in ROLES:
            raise ValidationError("节点编号必须为 M10-01 至 M10-08")
        self.node_id, self.role, self.transport = node_id, ROLES[node_id], transport
        self.sampler = sampler or LinuxSampler()
        self.session = str(uuid.uuid4())
        self.sequence = 0
        self.clock = monotonic
        self.last_success = None
        self.last_boot = None
        self.previous_failed = False
        self.events = deque(maxlen=64)
        self.received_views = 0
        self.failed_cycles = 0

    def event(self, message):
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.events.append(stamp + " " + message)

    def cycle(self):
        sample = self.sampler.sample()
        validate_metrics(sample.metrics())
        errors = []
        view = None
        try:
            view = validate_view(self.transport.request("GET", "/api/node/view"), self.node_id)
            now = self.clock()
            if self.last_boot is not None and self.last_boot != view["bootId"]:
                self.event("服务 bootId 已变化；仅刷新投影，不产生控制")
            self.last_boot, self.last_success = view["bootId"], now
            self.received_views += 1
            self.event("收到仿真投影：" + view["state"])
        except ClientError as error:
            errors.append("投影不可用：" + str(error))
        if sample.uptime_s is None:
            errors.append("Linux uptime 不可用：本轮不报告，不伪造运行时间")
        elif view is not None:
            summary = ROLE_LABELS[self.role] + "；只读仿真投影；无真实导航传感器接入"
            warning = self.previous_failed or sample.cpu_temp_c is None or sample.free_memory_mb is None
            if self.previous_failed:
                summary += "；上一轮通信/采集异常"
            if sample.cpu_temp_c is None:
                summary += "；CPU温度未接入"
            if sample.free_memory_mb is None:
                summary += "；可用内存不可读"
            report = validate_report({"bootId": view["bootId"], "nodeId": self.node_id, "session": self.session,
                                      "sequence": self.sequence, "uptimeS": sample.uptime_s,
                                      "status": "warning" if warning else "ok", "summary": summary,
                                      "metrics": sample.metrics()})
            # Consume the sequence even when an acknowledgement is lost. Never rotate session on retry.
            self.sequence += 1
            try:
                validate_ack(self.transport.request("POST", "/api/node/report", report), self.node_id)
            except ClientError as error:
                errors.append("报告失败：" + str(error))
        self.previous_failed = bool(errors)
        if errors:
            self.failed_cycles += 1
            self.event("本轮采集/通信失败；未生成替代遥测")
        return not errors, self.render(view, sample, errors)

    def render(self, view, sample, errors):
        lines = [f"{self.node_id} / {ROLE_LABELS[self.role]} / 只读辅助节点",
                 "导航数据：服务端网络仿真，非实测；无运动控制、无真实传感器/语音接入。"]
        uptime = "不可用" if sample.uptime_s is None else f"{sample.uptime_s:.1f} s"
        memory = "未接入/不可读 (null)" if sample.free_memory_mb is None else f"{sample.free_memory_mb:.1f} MiB"
        temperature = "未接入/不可读 (null)" if sample.cpu_temp_c is None else f"{sample.cpu_temp_c:.1f} °C"
        lines.append(f"本机 Linux 实读：uptime {uptime}；MemAvailable {memory}；CPU温度 {temperature}")
        if errors:
            lines.extend("警告：" + message for message in errors)
        if view is None:
            age = "从未收到" if self.last_success is None else f"{max(0, self.clock() - self.last_success):.1f}秒前"
            lines.append(f"投影离线/无效；最近成功接收：{age}。不展示缓存为当前值，不切换本地仿真。")
            return "\n".join(lines)
        lines.append(f"投影刚收到（接收时刻，不代表真实采样新鲜度）；标签：{view['label']}；"
                     f"启用：{'是' if view['enabled'] else '否'}；配置版本：{view['configRevision']}")
        state = STATES[view["state"]]
        pose = view["pose"]
        target = "未选择" if view["target"] is None else ", ".join(f"{v:.3g}" for v in view["target"]) + " m"
        if self.role == "status":
            lines.extend(("仿真整车状态：" + state, "仿真状态原因：" + view["reason"],
                          "锁停/故障只由主控管理；本节点不能清锁、启动或停止车辆。"))
        elif self.role == "mission":
            lines.extend(("仿真任务阶段：" + state, "仿真目标：" + target,
                          "接口未提供路径进度百分比；不推算已完成比例。",
                          "恢复须主屏操作者确认原因 → 人工清锁 → 重新规划 → 明确开始。"))
        elif self.role == "localization":
            lines.extend((f"仿真位姿：x={pose['x']:.3g} m，y={pose['y']:.3g} m，yaw={pose['yaw']:.3g} rad",
                          "真实相机/AprilTag：未接入；观测数量、采样时效、标定版本：接口未提供。",
                          "配置版本不是相机标定版本；不得用仿真位姿批准盲行。"))
        elif self.role == "proximity":
            lines.append("五路仿真测距（不是ESP32实测，也不是本机超声波采样）：")
            for sensor in view["sensors"]:
                validity = "有效（仿真标志）" if sensor["valid"] else "无效，不可用于安全判断"
                lines.append(f"  {SENSOR_LABELS[sensor['id']]}：{sensor['distanceM']:.3g} m；{validity}；仿真ageMs={sensor['ageMs']:.3g}")
            lines.append("真实触边/急停输入：未接入；保护决定始终归主控与ESP32。")
        elif self.role == "power":
            lines.extend(("本机CPU温度与可用内存见上方 Linux 实读，缺失值为 null。",
                          "电池电压、电流、功耗、剩余电量、续航、整车温度：未接入。",
                          "未配置/验证硬件温度阈值；本节点不替代BMS、保险或欠压保护。"))
        elif self.role == "diagnostics":
            lines.extend((f"本进程：已校验投影 {self.received_views} 次；失败轮次 {self.failed_cycles}；下次报告序号 {self.sequence}。",
                          "已检查：节点身份、固定role、bootId、仿真标志、字段类型、有限数和五路ID。",
                          "投影无服务端遥测序号/采样时间戳，不能测真实缺包率/传感器新鲜度；接收时刻不等于采样时刻。"))
        elif self.role == "education":
            lines.extend(("本地固定教学文字（不是主控聊天回复）：", "香橙派：交互；树莓派：唯一高级导航状态；ESP32：独立运动保护。",
                          "选择目标 → 规划 → 人工开始；异常 → 锁停 → 人工确认后重新规划。",
                          "本轮仅网络仿真。无TTS实现/扬声器验证；不会执行文本中的动作。",
                          "主控文字交互内容未在节点投影API提供。"))
        elif self.role == "logs":
            lines.append(f"本进程辅助事件环形记录：{len(self.events)}/64条（内存，退出不保留，非主控日志）：")
            lines.extend("  " + event for event in self.events)
            lines.append("其它节点在线状态、主控日志、回放：本token/API不提供；不越权请求。")
        return "\n".join(lines)


class TkView:
    """Optional text-only window. No driving buttons, touch, GPIO or speech."""

    def __init__(self):
        import tkinter as tk  # Optional: never imported for the default terminal mode.
        self.root = tk.Tk()
        self.root.title("M10 只读辅助投影 — 网络仿真")
        self.root.geometry("700x520")
        self.widget = tk.Text(self.root, wrap="word", state="disabled")
        self.widget.pack(fill="both", expand=True)
        self.closed = False
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.tk_error = tk.TclError

    def show(self, message):
        if not self.closed:
            try:
                self.widget.configure(state="normal")
                self.widget.delete("1.0", "end")
                self.widget.insert("1.0", message)
                self.widget.configure(state="disabled")
                self.pump()
            except self.tk_error:
                self.close()

    def pump(self):
        if not self.closed:
            try:
                self.root.update()
            except self.tk_error:
                self.close()

    def close(self):
        self.closed = True
        try:
            self.root.destroy()
        except Exception:
            pass


def interval_value(raw):
    try:
        value = float(raw)
        if not finite(value, 1, 3600):
            raise ValueError
        return value
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("interval 必须为1至3600之间的有限秒数") from None


def parser():
    result = argparse.ArgumentParser(description="8块M10共用的只读辅助节点；只报告本机状态和读取仿真投影")
    result.add_argument("--server", required=True, help="私网/回环 literal IPv4 origin，如 https://192.168.50.1:8766")
    result.add_argument("--node-id", required=True, choices=tuple(ROLES))
    result.add_argument("--token-file", required=True, help="本人私有节点token文本文件；不是access.json")
    result.add_argument("--interval", type=interval_value, default=1.0, help="轮次间隔秒数，1..3600，默认1")
    result.add_argument("--once", action="store_true", help="只采集、报告和读取一轮，不重试")
    result.add_argument("--allow-insecure", action="store_true", help="显式允许私网明文HTTP；不会关闭TLS证书校验")
    result.add_argument("--tk", action="store_true", help="额外打开可选Tk只读文字窗；缺Tk/显示环境时保留控制台")
    return result


def run(client, interval, once, emit, window=None, sleep=time.sleep, monotonic=time.monotonic,
        sanitize=lambda message: message):
    failures = 0
    while True:
        if window is not None:
            window.pump()
            if window.closed:
                return 0
            window.show("正在请求新的只读仿真投影；旧值不作为当前遥测。")
        ok, message = client.cycle()
        message = sanitize(message)
        emit(message)
        if window is not None:
            window.show(message)
        failures = 0 if ok else failures + 1
        if once:
            return 0 if ok else 1
        if failures >= MAX_FAILURES:
            emit("连续3轮失败，已停止请求；检查网络/节点配对/本机采集后由操作者重启。")
            return 1
        delay = max(interval, min(30.0, 2.0 ** failures)) if failures else interval
        if window is None:
            sleep(delay)
        else:
            deadline = monotonic() + delay
            while monotonic() < deadline:
                window.pump()
                if window.closed:
                    return 0
                sleep(min(0.05, max(0, deadline - monotonic())))


def main(argv=None):
    args = parser().parse_args(argv)
    window = None
    try:
        endpoint = parse_server(args.server, args.allow_insecure)
        token = load_token(args.token_file)
        client = NodeClient(args.node_id, HttpTransport(endpoint, token))
        if args.tk:
            try:
                window = TkView()
            except (ImportError, RuntimeError):
                print("可选Tk窗口不可用，继续使用完整控制台。", file=sys.stderr)
            except Exception:
                # TclError may not exist when tkinter is absent; no raw exception logging.
                print("可选显示环境不可用，继续使用完整控制台。", file=sys.stderr)
        def emit(message):
            print(message + "\n", flush=True)
        return run(client, args.interval, args.once, emit, window,
                   sanitize=lambda message: message.replace(token, "[已隐藏令牌]"))
    except ClientError as error:
        print("M10客户端：" + str(error), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("M10客户端已结束；未发送控制指令。", file=sys.stderr)
        return 130
    except (OSError, ValueError, OverflowError):
        print("本机输入/输出失败；客户端已停止（未输出原始异常或令牌）。", file=sys.stderr)
        return 2
    finally:
        if window is not None:
            window.close()


if __name__ == "__main__":
    sys.exit(main())
