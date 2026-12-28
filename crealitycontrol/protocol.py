"""Printer telemetry, guarded commands and bounded WebSocket/HTTP device I/O."""

import base64
import json
import math
import re
import secrets
import socket
import struct
import time
from hashlib import sha1, sha256
from http.client import HTTPConnection, HTTPException
from threading import Timer
from urllib.parse import urlencode

LIMIT = 256 * 1024
CAMERA_LIMIT = 768 * 1024
TIMEOUT = 4
FILE_LIMIT = 200
HISTORY_LIMIT = 50
MOONRAKER_HISTORY = {
    "in_progress": "printing",
    "completed": "complete",
    "cancelled": "cancelled",
    "error": "historyFailed",
    "klippy_shutdown": "historyInterrupted",
    "klippy_disconnect": "historyInterrupted",
    "interrupted": "historyInterrupted",
}
UPLOAD_LIMIT = 256 * 1024 * 1024
UPLOAD_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,87}\.gcode")
UPLOAD_TIMEOUT = 120
UPLOAD_BLOCK = 64 * 1024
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
    "&box=state,T1,T2,T3,T4"
)
HI_CFS_MATERIALS = {"000001": "PLA", "000003": "PETG"}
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
    "cfsConnect",
    "err",
    "sdCardStatus",
    "sdCardResumeBlocked",
    "model",
    "hostname",
    "modelVersion",
    "printJobTime",
    "printLeftTime",
    "layer",
    "TotalLayer",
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


def integer(value, low, high):
    value = number(value, low, high)
    return int(value) if value is not None and value.is_integer() else None


def timing(elapsed, remaining, current, total):
    return {
        "elapsed_seconds": number(elapsed, 0, 1e10),
        "remaining_seconds": number(remaining, 0, 1e10),
        "current_layer": integer(current, 0, 1e7),
        "total_layers": integer(total, 0, 1e7),
    }


def _cfs_records(raw, highest_id, limit):
    # Never choose between two reports for one physical address.
    if not isinstance(raw, list) or len(raw) > limit:
        return {}
    records = {}
    for item in raw:
        ident = integer(obj(item).get("id"), 0, highest_id)
        if ident is not None:
            records[ident] = None if ident in records else item
    return {key: value for key, value in sorted(records.items()) if value is not None}


def _cfs_color(value):
    if not isinstance(value, str):
        return ""
    color = value.removeprefix("#")
    if re.fullmatch("0[0-9a-fA-F]{6}", color):
        color = color[1:]
    if re.fullmatch("[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", color):
        return "#" + color[:6].upper()
    return ""


def _native_cfs_slot(slot_id, slot, state):
    if state == 0:
        slot = {}  # An empty slot can retain the previous spool's RFID data.
    # Truncation or stripping controls could turn a variant into a different preset.
    kind, name = slot.get("type", ""), slot.get("name", "")
    if not (
        isinstance(kind, str)
        and len(kind) <= 32
        and kind.isprintable()
        and isinstance(name, str)
        and len(name) <= 80
        and name.isprintable()
    ):
        kind = name = ""
    return {
        "id": slot_id,
        "state": state,
        "type": kind.strip(),
        "name": name.strip(),
        "color": _cfs_color(slot.get("color")),
        "percent": number(slot.get("percent"), 0, 100),
    }


def cfs_boxes(raw):
    data = obj(raw)
    if integer(data.get("enable", 1), 0, 1) != 1:
        return []
    boxes = []
    reports = data.get("materialBoxs")
    for box_id, box in _cfs_records(reports, 4, 16).items():
        if type(box.get("type")) is not int or box["type"] != 0:
            continue
        # Native CFS units use 1..4. Keep lone, legacy type-0/id-0 reports page-only.
        if box_id == 0 and len(reports) != 1:
            continue
        connected = integer(box.get("state"), 0, 1)
        if "state" in box and connected != 1:
            continue
        slots = []
        for slot_id, slot in _cfs_records(box.get("materials"), 3, 8).items():
            state = integer(slot.get("state"), 0, 2)
            if "state" in slot and state is None:
                continue
            slots.append(_native_cfs_slot(slot_id, slot, state))
        boxes.append(
            {
                "id": max(0, box_id - 1),
                "connected": box_id > 0 and connected == 1,
                "temperature": temp(box.get("temp")),
                "humidity": number(box.get("humidity"), 0, 100),
                "slots": slots,
            }
        )
    return boxes


def native_external(raw):
    data = obj(raw)
    if integer(data.get("enable", 1), 0, 1) is None:
        return None
    box = _cfs_records(data.get("materialBoxs"), 4, 16).get(0)
    if box is None or type(box.get("type")) is not int or box["type"] != 1:
        return None
    # External holders can report box state 0 with a configured slot. Only the
    # slot reports material state, independently of the CFS connection flags.
    if "state" in box and integer(box["state"], 0, 1) is None:
        return None
    materials = box.get("materials")
    if not isinstance(materials, list) or len(materials) != 1:
        return None
    slot = _cfs_records(materials, 0, 1).get(0)
    if slot is None:
        return None
    state = integer(slot.get("state"), 0, 2)
    if "state" in slot and state is None:
        return None
    result = _native_cfs_slot(0, slot, state)
    if state is None or (state != 0 and not result["type"]):
        # The factory placeholder reports state 1 and 100% with no material.
        return _native_cfs_slot(0, {}, None)
    return result


def moonraker_cfs_boxes(raw):
    box = obj(raw)
    if box.get("state") != "connect":
        return []
    boxes = []
    for box_id in range(4):
        tray = obj(box.get(f"T{box_id + 1}"))
        if tray.get("state") != "connect":
            continue
        materials = tray.get("material_type")
        colors = tray.get("color_value")
        has_colors = isinstance(colors, list) and len(colors) == 4
        slots = []
        if isinstance(materials, list) and len(materials) == 4:
            for slot_id, material_id in enumerate(materials):
                material = (
                    HI_CFS_MATERIALS.get(material_id)
                    if isinstance(material_id, str)
                    else None
                )
                state = (
                    0 if material_id == "-1" else 1 if material is not None else None
                )
                color = colors[slot_id] if has_colors and material is not None else None
                rgb = (
                    "#" + color[1:].upper()
                    if isinstance(color, str)
                    and re.fullmatch(r"0[0-9a-fA-F]{6}", color)
                    else ""
                )
                slots.append(
                    {
                        "id": slot_id,
                        "state": state,
                        "type": material or "",
                        "name": "",
                        "color": rgb,
                        "percent": None,
                    }
                )
        boxes.append(
            {"id": box_id, "temperature": None, "humidity": None, "slots": slots}
        )
    return boxes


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
    diagnostic_code = integer(
        obj(raw.get("err")).get("errcode", raw.get("err")), 1, 1e12
    )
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
        "boxes": cfs_boxes(raw.get("boxsInfo"))
        if integer(raw.get("cfsConnect", 1), 0, 1) == 1
        else [],
        "external": native_external(raw.get("boxsInfo")),
        "error_code": str(int(err)) if err is not None else "",
        "timing": timing(
            raw.get("printJobTime"),
            raw.get("printLeftTime"),
            raw.get("layer"),
            raw.get("TotalLayer"),
        ),
        "diagnostics": {
            "state_message": "",
            "job_message": "",
            "error_code": str(diagnostic_code) if diagnostic_code is not None else "",
        },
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
    webhooks = obj(status.get("webhooks"))
    firmware = webhooks.get("state")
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
    layers = obj(stats.get("info"))
    return {
        "state": state,
        "job": name,
        "job_id": job_id,
        "actions": ACTIONS.get(state, []) if job_id else [],
        "progress": 100 * progress if progress is not None else None,
        "temps": temperatures,
        "boxes": moonraker_cfs_boxes(status.get("box")),
        "error_code": "",
        "timing": timing(
            elapsed, None, layers.get("current_layer"), layers.get("total_layer")
        ),
        "diagnostics": {
            "state_message": label(webhooks.get("state_message")),
            "job_message": label(stats.get("message")),
            "error_code": "",
        },
    }


def printer_info(raw, *, native=False):
    state = (
        NATIVE_STATES.get(number(raw.get("state"), -1, 8), "unknown")
        if native
        else label(raw.get("state"), 32) or "unknown"
    )
    return {
        "model": label(raw.get("model")) if native else "",
        "hostname": label(raw.get("hostname")),
        "firmware_version": label(
            raw.get("modelVersion" if native else "software_version")
        ),
        "state": state,
        "state_message": "" if native else label(raw.get("state_message")),
    }


def gcode_path(value):
    if (
        not isinstance(value, str)
        or len(value) > 512
        or not value.isprintable()
        or "\\" in value
        or ":" in value
        or not value.lower().endswith(".gcode")
        or any(part in ("", ".", "..") for part in value.split("/"))
    ):
        return ""
    return value


def file_entry(path, size, modified=None):
    return {
        "path": path,
        "size_bytes": integer(size, 0, 2**53 - 1),
        "modified_at": number(modified, 0, 1e11),
    }


def native_files(raw):
    modern = raw.get("retGcodeFileInfo2")
    legacy = obj(raw.get("retGcodeFileInfo")).get("fileInfo")
    if isinstance(modern, list) and (modern or not isinstance(legacy, str)):
        records = (
            (obj(item).get("name"), obj(item).get("file_size", obj(item).get("size")))
            for item in modern
        )
    elif isinstance(legacy, str):
        records = (
            (parts[1], parts[2])
            for entry in legacy.split(";")
            if len(parts := entry.split(":")) == 5
        )
    else:
        raise Fault("incompatible")
    return file_list(
        file_entry(path, size)
        for name, size in records
        if (path := gcode_path(name)) and "/" not in path
    )


def file_list(records):
    files = []
    seen = set()
    for entry in records:
        path = entry["path"]
        if path in seen:
            continue
        if len(files) == FILE_LIMIT:
            return {"files": files, "truncated": True}
        seen.add(path)
        files.append(entry)
    return {"files": files, "truncated": False}


def history_list(raw, device):
    native = device.protocol == "native"
    records = obj(raw).get("historyList" if native else "jobs")
    if not isinstance(records, list):
        raise Fault("incompatible")
    jobs = []
    for item in records:
        row = obj(item)
        source = row.get("filename")
        name = file_name(source)
        if not name:
            continue
        if device.public_data(source) != source:
            name = "[redacted]"
        if native:
            finish = integer(row.get("printfinish"), 0, 1)
            state = {1: "complete", 0: "historyFailed"}.get(finish, "unknown")
        else:
            status = row.get("status")
            state = (
                MOONRAKER_HISTORY.get(status, "unknown")
                if isinstance(status, str)
                else "unknown"
            )
        jobs.append(
            {
                "name": name,
                "state": state,
                "started_at": number(
                    row.get("starttime" if native else "start_time"), 1, 253402300799
                ),
                "duration_seconds": number(
                    row.get("usagetime" if native else "print_duration"), 0, 1e10
                ),
            }
        )
    if records and not jobs:
        raise Fault("incompatible")
    if native:
        # Firmware can return the oldest entries first. Keep equal timestamps stable.
        jobs.sort(key=lambda job: job["started_at"] or 0, reverse=True)
    return {"jobs": jobs[:HISTORY_LIMIT], "truncated": len(jobs) > HISTORY_LIMIT}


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
    def upload(self, device, name, stream, size, cancelled, progress):
        """Send one G-code file to Moonraker without starting or queueing a print."""
        if device.protocol != "moonraker":
            raise Fault("unsupported")
        if (
            not isinstance(name, str)
            or not UPLOAD_NAME.fullmatch(name)
            or type(size) is not int
            or not 0 < size <= UPLOAD_LIMIT
        ):
            raise Fault("invalid_file")
        if cancelled():
            raise Fault("upload_cancelled")

        boundary = "CrealityControl" + secrets.token_hex(24)
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="root"\r\n\r\ngcodes\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="print"\r\n\r\nfalse\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("ascii")
        checksum_head = (
            f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="checksum"\r\n\r\n'
        ).encode("ascii")
        tail = f"\r\n--{boundary}--\r\n".encode("ascii")
        length = len(head) + size + len(checksum_head) + 64 + len(tail)
        connection = HTTPConnection(device.host, device.port, timeout=TIMEOUT)
        try:
            try:
                connection.connect()
            except PermissionError as exc:
                raise Fault("permission") from exc
            except (OSError, HTTPException) as exc:
                raise Fault("offline") from exc
            watchdog = Timer(UPLOAD_TIMEOUT, abort, (connection.sock,))
            watchdog.daemon = True
            watchdog.start()
            try:
                if cancelled():
                    raise Fault("upload_cancelled")
                connection.putrequest(
                    "POST", "/server/files/upload", skip_accept_encoding=True
                )
                connection.putheader("Connection", "close")
                connection.putheader("Accept", "application/json")
                connection.putheader(
                    "Content-Type", "multipart/form-data; boundary=" + boundary
                )
                connection.putheader("Content-Length", str(length))
                if device.api_key:
                    connection.putheader("X-Api-Key", device.api_key)
                connection.endheaders(head)
                digest = sha256()
                sent = 0
                while sent < size:
                    if cancelled():
                        raise Fault("upload_cancelled")
                    want = min(UPLOAD_BLOCK, size - sent)
                    try:
                        chunk = stream.read(want)
                    except (OSError, ValueError) as exc:
                        raise Fault("upload_source") from exc
                    if not isinstance(chunk, bytes) or not 0 < len(chunk) <= want:
                        raise Fault("upload_source")
                    digest.update(chunk)
                    connection.send(chunk)
                    sent += len(chunk)
                    progress(sent)
                if cancelled():
                    raise Fault("upload_cancelled")
                connection.send(
                    checksum_head + digest.hexdigest().encode("ascii") + tail
                )
                with connection.getresponse() as response:
                    if response.status in (401, 403):
                        raise Fault("authentication")
                    if (
                        response.status != 201
                        or response.headers.get_content_type() != "application/json"
                    ):
                        raise Fault("upload_unknown")
                    data = response.read(LIMIT + 1)
                    if len(data) > LIMIT:
                        raise Fault("upload_unknown")
                try:
                    receipt = json_value(data)
                except Fault as exc:
                    raise Fault("upload_unknown") from exc
            except (OSError, EOFError, HTTPException) as exc:
                raise Fault("upload_unknown") from exc
            finally:
                watchdog.cancel()
        finally:
            connection.close()
        item = obj(receipt.get("item"))
        if (
            receipt.get("action") != "create_file"
            or receipt.get("print_started") is not False
            or receipt.get("print_queued") is not False
            or item.get("path") != name
            or item.get("root") != "gcodes"
            or type(item.get("size")) is not int
            or item["size"] != size
        ):
            raise Fault("upload_unknown")
        return True

    @staticmethod
    def _read_result(device, path):
        try:
            reply = json_value(http_request(device, device.port, path))
        except PermissionError as exc:
            raise Fault("permission") from exc
        except (OSError, EOFError, HTTPException) as exc:
            raise Fault("offline") from exc
        if "result" not in reply:
            raise Fault("incompatible")
        return reply["result"]

    def info(self, device):
        if device.protocol == "native":
            try:
                return self._native(device, None, None, format_info=True)
            except PermissionError as exc:
                raise Fault("permission") from exc
            except (OSError, EOFError, HTTPException) as exc:
                raise Fault("offline") from exc
        raw = self._read_result(device, "/printer/info")
        if not obj(raw):
            raise Fault("incompatible")
        return printer_info(raw)

    def files(self, device):
        if device.protocol == "native":
            try:
                with NativeSocket(device.host, device.port) as client:
                    client.send({"ModeCode": "heart_beat", "msg": time.time()})
                    client.send({"method": "get", "params": {"reqGcodeFile": 1}})
                    while True:
                        message = client.read_message()
                        if message == b"ok":
                            continue
                        raw = json_value(message)
                        if raw.keys() & {"retGcodeFileInfo2", "retGcodeFileInfo"}:
                            return native_files(raw)
            except PermissionError as exc:
                raise Fault("permission") from exc
            except TimeoutError as exc:
                raise Fault("unavailable") from exc
            except (OSError, EOFError, HTTPException) as exc:
                raise Fault("offline") from exc
        raw = self._read_result(device, "/server/files/list?root=gcodes")
        if not isinstance(raw, list):
            raise Fault("incompatible")
        return file_list(
            file_entry(path, item.get("size"), item.get("modified"))
            for item in raw
            if isinstance(item, dict) and (path := gcode_path(item.get("path")))
        )

    def history(self, device):
        if device.protocol == "native":
            try:
                with NativeSocket(device.host, device.port) as client:
                    client.send({"ModeCode": "heart_beat", "msg": time.time()})
                    client.send({"method": "get", "params": {"reqHistory": 1}})
                    while True:
                        message = client.read_message()
                        if message == b"ok":
                            continue
                        raw = json_value(message)
                        if "historyList" in raw:
                            return history_list(raw, device)
            except PermissionError as exc:
                raise Fault("permission") from exc
            except TimeoutError as exc:
                raise Fault("unavailable") from exc
            except (OSError, EOFError, HTTPException) as exc:
                raise Fault("offline") from exc
        if device.protocol != "moonraker":
            raise Fault("unsupported")
        path = "/server/history/list?" + urlencode(
            {"limit": HISTORY_LIMIT + 1, "order": "desc"}
        )
        return history_list(self._read_result(device, path), device)

    def file_metadata(self, device, path):
        if device.protocol == "native":
            raise Fault("unsupported")
        if not gcode_path(path):
            raise Fault("invalid_file")
        route = "/server/files/metadata?" + urlencode({"filename": path})
        raw = self._read_result(device, route)
        if obj(raw).get("filename") != path:
            raise Fault("incompatible")
        return {
            **file_entry(path, raw.get("size"), raw.get("modified")),
            "estimated_seconds": number(raw.get("estimated_time"), 0, 1e10),
            "total_layers": integer(raw.get("layer_count"), 0, 1e7),
            "filament_mm": number(raw.get("filament_total"), 0, 1e10),
            "slicer": label(raw.get("slicer")),
        }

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

    def _native(self, device, authorize, action, *, format_info=False):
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
            if format_info:
                return printer_info(fields, native=True)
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
