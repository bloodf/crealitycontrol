"""Printer telemetry, guarded commands and bounded WebSocket/HTTP device I/O."""

import base64
import json
import math
import re
import secrets
import socket
import struct
import time
from hashlib import sha1
from http.client import HTTPConnection, HTTPException
from threading import Timer

LIMIT = 256 * 1024
CAMERA_LIMIT = 768 * 1024
TIMEOUT = 4
NATIVE_STATES = dict(
    enumerate(
        (
            "idle",
            "printing",
            "complete",
            "error",
            "cancelled",
            "paused",
            "pausing",
            "stopping",
            "restoring",
        )
    )
)
NATIVE_CONTROLS = {"pause": {"pause": 1}, "resume": {"pause": 0}, "cancel": {"stop": 1}}
ACTIONS = {"printing": ["pause", "cancel"], "paused": ["resume", "cancel"]}
MOONRAKER_QUERY = (
    "/printer/objects/query?print_stats&virtual_sdcard&extruder&heater_bed&webhooks"
)
NATIVE_FIELDS = {
    "state",
    "printProgress",
    "printFileName",
    "printStartTime",
    "repoPlrStatus",
    "nozzleTemp",
    "targetNozzleTemp",
    "bedTemp0",
    "targetBedTemp0",
    "boxTemp",
    "boxsInfo",
    "err",
    "sdCardStatus",
    "sdCardResumeBlocked",
}
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class Fault(Exception):
    """Stable error identifier safe to post to the webview."""


def obj(value):
    return value if isinstance(value, dict) else {}


def entries(value, limit):
    return value[:limit] if isinstance(value, list) else []


def number(value, low, high):
    if type(value) not in (int, float, str):
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) and low <= n <= high else None
    except (ValueError, OverflowError):
        return None


def label(value, length=160):
    if not isinstance(value, str):
        return ""
    return "".join(ch for ch in value[:length] if ch.isprintable()).strip()


def file_name(value):
    if not isinstance(value, str) or len(value) > 2048 or not value.isprintable():
        return ""
    return label(re.split(r"[/\\]", value)[-1])


def native_start(value):
    # Preserve integral timestamps without rounding consecutive jobs to the same ID.
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,17}", value):
        value = int(value)
    if type(value) is float and 1 <= value < 2**53 and value.is_integer():
        value = int(value)
    return value if type(value) is int and 1 <= value <= 10**16 else None


def resume_blocked(value):
    if isinstance(value, str):
        value = value.strip().lower()
    return value not in (None, False, 0, "0", "false") and number(value, 0, 0) is None


def temp(value):
    return number(value, -100, 700)


def cfs_boxes(raw):
    boxes = []
    for item in entries(obj(raw).get("materialBoxs"), 16):
        box = obj(item)
        if type(box.get("type")) is not int or box["type"] != 0:
            continue
        box_id = number(box.get("id"), 0, 255)
        if (
            box_id is None
            or int(box_id) != box_id
            or any(b["id"] == int(box_id) for b in boxes)
        ):
            continue
        slots = []
        for raw_slot in entries(box.get("materials"), 8):
            slot = obj(raw_slot)
            slot_id = number(slot.get("id"), 0, 3)
            if (
                slot_id is None
                or int(slot_id) != slot_id
                or any(s["id"] == int(slot_id) for s in slots)
            ):
                continue
            color = label(slot.get("color"), 10).lstrip("#")
            slots.append(
                {
                    "id": int(slot_id),
                    "type": label(slot.get("type"), 32),
                    "name": label(slot.get("name"), 80),
                    "color": "#" + color[:6]
                    if re.fullmatch("[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", color)
                    else "",
                    "percent": number(slot.get("percent"), 0, 100),
                }
            )
        boxes.append(
            {
                "id": int(box_id),
                "temperature": temp(box.get("temp")),
                "humidity": number(box.get("humidity"), 0, 100),
                "slots": sorted(slots, key=lambda item: item["id"]),
            }
        )
    return sorted(boxes, key=lambda item: item["id"])


def native_view(raw):
    state_code = number(raw.get("state"), -1, 8)
    state = NATIVE_STATES.get(state_code, "unknown")
    filename = raw.get("printFileName")
    name = file_name(filename)
    start = native_start(raw.get("printStartTime"))
    job_id = (filename, start) if name and start is not None else None
    actions = ACTIONS.get(state, []) if job_id else []
    if (
        resume_blocked(raw.get("repoPlrStatus"))
        or resume_blocked(raw.get("sdCardResumeBlocked"))
        or number(raw.get("sdCardStatus"), 0, 2) in (0, 2)
    ):
        actions = [action for action in actions if action != "resume"]
    err = number(obj(raw.get("err")).get("errcode"), 1, 1e12)
    return {
        "state": state,
        "job": name,
        "job_id": job_id,
        "actions": actions,
        "progress": number(raw.get("printProgress"), 0, 100),
        "temps": {
            "nozzle": [temp(raw.get("nozzleTemp")), temp(raw.get("targetNozzleTemp"))],
            "bed": [temp(raw.get("bedTemp0")), temp(raw.get("targetBedTemp0"))],
            "chamber": [temp(raw.get("boxTemp")), None],
        },
        "boxes": cfs_boxes(raw.get("boxsInfo")),
        "error_code": str(int(err)) if err is not None else "",
    }


def moonraker_view(result):
    result = obj(result)
    status = obj(result.get("status"))
    stats = obj(status.get("print_stats"))
    if not stats:
        raise Fault("incompatible")
    filename = stats.get("filename")
    name = file_name(filename)
    state = stats.get("state")
    state = (
        {
            "standby": "idle",
            "printing": "printing",
            "paused": "paused",
            "complete": "complete",
            "cancelled": "cancelled",
            "error": "error",
        }.get(state, "unknown")
        if isinstance(state, str)
        else "unknown"
    )
    firmware = obj(status.get("webhooks")).get("state")
    if firmware not in (None, "ready"):
        state = "error"
    elapsed = number(stats.get("total_duration"), 0, 1e10)
    timestamp = number(result.get("eventtime"), 0, 1e10)
    job_id = None
    if (
        name
        and elapsed is not None
        and timestamp is not None
        and 0 < elapsed < timestamp
    ):
        # Klipper uses this same eventtime for the response and print_stats.get_status().
        job_id = (filename, timestamp - elapsed, timestamp, elapsed)
    progress = number(obj(status.get("virtual_sdcard")).get("progress"), 0, 1)
    temperatures = {}
    for key, sensor in (("nozzle", "extruder"), ("bed", "heater_bed")):
        data = obj(status.get(sensor))
        temperatures[key] = [temp(data.get("temperature")), temp(data.get("target"))]
    return {
        "state": state,
        "job": name,
        "job_id": job_id,
        "actions": ACTIONS.get(state, []) if job_id else [],
        "progress": 100 * progress if progress is not None else None,
        "temps": temperatures,
        "boxes": [],
        "error_code": "",
    }


def json_value(data):
    try:
        return obj(json.loads(data))
    except (ValueError, RecursionError) as exc:
        raise Fault("incompatible") from exc


def abort(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def http_request(
    device, port, path, *, method="GET", accept="application/json", limit=LIMIT
):
    """Fixed upstream and paths. No proxy, redirect, cookies, or credentials for the camera."""
    headers = {"Accept": accept, "Connection": "close"}
    if accept == "application/json" and device.api_key:
        headers["X-Api-Key"] = device.api_key
    connection = HTTPConnection(device.host, port, timeout=TIMEOUT)
    try:
        connection.connect()
        watchdog = Timer(TIMEOUT, abort, (connection.sock,))
        watchdog.daemon = True
        watchdog.start()
        try:
            connection.request(
                method, path, body=b"" if method == "POST" else None, headers=headers
            )
            with connection.getresponse() as response:
                if response.status in (401, 403):
                    raise Fault("authentication")
                if response.status != 200:
                    raise Fault("unavailable")
                if response.headers.get_content_type() != accept:
                    raise Fault("incompatible")
                data = response.read(limit + 1)
                if len(data) > limit:
                    raise Fault("incompatible")
                return data
        finally:
            watchdog.cancel()
    finally:
        connection.close()


class NativeSocket:
    """Small RFC 6455 client for the printer's numeric LAN endpoint."""

    def __init__(self, host, port):
        self.deadline = time.monotonic() + TIMEOUT
        self.sock = socket.create_connection((host, port), TIMEOUT)
        self.buffer = bytearray()
        try:
            key = base64.b64encode(secrets.token_bytes(16))
            request = (
                f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
            ).encode("ascii")
            self.sock.sendall(request + b"Sec-WebSocket-Key: " + key + b"\r\n\r\n")
            while b"\r\n\r\n" not in self.buffer:
                self._receive()
                if len(self.buffer) > 8192:
                    raise Fault("incompatible")
            head, remaining = bytes(self.buffer).split(b"\r\n\r\n", 1)
            self.buffer = bytearray(remaining)
            status, *headers = head.split(b"\r\n")
            lookup = {}
            for header in headers:
                name, sep, value = header.partition(b":")
                name = name.lower()
                if not sep or name in lookup:
                    raise Fault("incompatible")
                lookup[name] = value.strip()
            expected = base64.b64encode(
                sha1(key + WS_GUID, usedforsecurity=False).digest()
            )
            if (
                status.split(b" ", 2)[:2] != [b"HTTP/1.1", b"101"]
                or lookup.get(b"upgrade", b"").lower() != b"websocket"
                or b"upgrade"
                not in {
                    v.strip()
                    for v in lookup.get(b"connection", b"").lower().split(b",")
                }
                or lookup.get(b"sec-websocket-accept") != expected
                or b"sec-websocket-extensions" in lookup
                or b"sec-websocket-protocol" in lookup
            ):
                raise Fault("incompatible")
        except BaseException:
            self.sock.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sock.close()

    def _receive(self):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError()
        self.sock.settimeout(left)
        data = self.sock.recv(4096)
        if not data:
            raise EOFError()
        self.buffer.extend(data)

    def _read(self, size):
        while len(self.buffer) < size:
            self._receive()
        data = bytes(self.buffer[:size])
        del self.buffer[:size]
        return data

    def _send(self, opcode, data):
        mask = secrets.token_bytes(4)
        size = len(data)
        header = bytes((0x80 | opcode, 0x80 | (min(126, size))))
        if size >= 126:
            header += struct.pack("!H", size)
        self.sock.settimeout(TIMEOUT)
        self.sock.sendall(
            header
            + mask
            + bytes(value ^ mask[index % 4] for index, value in enumerate(data))
        )

    def send(self, message):
        self._send(1, json.dumps(message, separators=(",", ":")).encode("utf-8"))

    def read_message(self):
        body = bytearray()
        started = False
        while time.monotonic() < self.deadline:
            bits, size = self._read(2)
            final, opcode = bool(bits & 0x80), bits & 0x0F
            if bits & 0x70 or size & 0x80:
                raise Fault("incompatible")
            if opcode >= 8:
                if not final or size > 125:
                    raise Fault("incompatible")
                payload = self._read(size)
                if opcode == 8:
                    raise EOFError()
                if opcode == 9:
                    self._send(10, payload)
                elif opcode != 10:
                    raise Fault("incompatible")
                continue
            if opcode != (0 if started else 1):
                raise Fault("incompatible")
            if size == 126:
                size = struct.unpack("!H", self._read(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self._read(8))[0]
            if len(body) + size > LIMIT:
                raise Fault("incompatible")
            body.extend(self._read(size))
            if final:
                return bytes(body)
            started = True
        raise TimeoutError()


class Printer:
    def sample(self, device, authorize=None, action=None):
        try:
            if device.protocol == "native":
                return self._native(device, authorize, action)
            result = json_value(http_request(device, device.port, MOONRAKER_QUERY)).get(
                "result"
            )
            view = moonraker_view(result)
            if authorize:
                authorize(view)
                self._dispatch(lambda: self._moonraker_command(device, action))
            return view
        except PermissionError as exc:
            raise Fault("permission") from exc
        except (OSError, EOFError, HTTPException) as exc:
            raise Fault("offline") from exc

    @staticmethod
    def _moonraker_command(device, action):
        reply = json_value(
            http_request(device, device.port, "/printer/print/" + action, method="POST")
        )
        if reply.get("result") != "ok":
            raise Fault("unavailable")

    @staticmethod
    def _dispatch(send):
        try:
            send()
        except (Fault, OSError, EOFError, HTTPException) as exc:
            raise Fault("command_unknown") from exc

    def _native(self, device, authorize, action):
        with NativeSocket(device.host, device.port) as client:
            client.send({"ModeCode": "heart_beat", "msg": time.time()})
            client.send({"method": "get", "params": {"boxsInfo": 1}})
            fields = {}
            # Briefly collect partial telemetry. A command requires a fresh job ID and state.
            try:
                while True:
                    message = client.read_message()
                    if message == b"ok":
                        continue
                    incoming = json_value(message)
                    fields.update(
                        {key: incoming[key] for key in incoming.keys() & NATIVE_FIELDS}
                    )
                    if "state" in fields:
                        client.deadline = min(client.deadline, time.monotonic() + 0.4)
            except TimeoutError:
                if "state" not in fields:
                    raise
            except EOFError:
                if "state" not in fields or authorize:
                    raise
            view = native_view(fields)
            if authorize:
                authorize(view)
                self._dispatch(
                    lambda: client.send(
                        {"method": "set", "params": NATIVE_CONTROLS[action]}
                    )
                )
            return view

    def camera(self, device):
        if not device.camera_port:
            raise Fault("camera_unavailable")
        path = (
            "/?action=snapshot"
            if device.protocol == "native"
            else "/webcam/?action=snapshot"
        )
        try:
            jpeg = http_request(
                device,
                device.camera_port,
                path,
                accept="image/jpeg",
                limit=CAMERA_LIMIT,
            )
            if not jpeg.startswith(b"\xff\xd8\xff") or not jpeg.endswith(b"\xff\xd9"):
                raise Fault("camera_unavailable")
        except PermissionError as exc:
            raise Fault("permission") from exc
        except (Fault, OSError, HTTPException) as exc:
            raise Fault("camera_unavailable") from exc
        return base64.b64encode(jpeg).decode("ascii")
