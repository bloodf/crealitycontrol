"""Private configuration and the one-use confirmation lifecycle."""

import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import tempfile
import time
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, replace
from threading import Event

from . import camera
from .protocol import Fault, Printer, label
from .spools import location_key

LAN = tuple(
    map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
)
_REVISION_KEY = secrets.token_bytes(32)
MAX_DEVICES = 24
MAX_CONFIG_BYTES = 64 * 1024
CONFIRM_SECONDS = 20
DEFAULT_PORTS = {"native": 9999, "moonraker": 7125}


def port_of(value, default):
    if value in (None, ""):
        return default
    if type(value) not in (int, str) or not re.fullmatch("[0-9]{1,5}", str(value)):
        raise Fault("invalid_port")
    port = int(value)
    if not 1 <= port <= 65535:
        raise Fault("invalid_port")
    return port


@dataclass(frozen=True)
class Device:
    id: str
    label: str
    host: str
    protocol: str
    port: int
    api_key: str
    camera_port: int
    enabled: bool
    send_enabled: bool = False

    @classmethod
    def create(cls, args, prior=None):
        name = label(args.get("label"), 60)
        protocol = args.get("protocol", "native")
        if not name or not isinstance(protocol, str) or protocol not in DEFAULT_PORTS:
            raise Fault("invalid_printer")
        host = args.get("host", "")
        if not host and prior:
            host = prior.host
        if not isinstance(host, str):
            raise Fault("invalid_address")
        try:
            addr = ipaddress.IPv4Address(host.strip())
        except ValueError as exc:
            raise Fault("invalid_address") from exc
        if not any(addr in block for block in LAN) or addr.packed[-1] in (0, 255):
            raise Fault("invalid_address")
        port = port_of(args.get("port"), DEFAULT_PORTS[protocol])
        camera_port = port_of(args.get("camera_port") or None, 0)
        same_endpoint = prior and (prior.host, prior.protocol, prior.port) == (
            str(addr),
            protocol,
            port,
        )
        api_key = args.get("api_key", "")
        if not isinstance(api_key, str) or not re.fullmatch(
            r"[\x21-\x7e]{0,256}", api_key
        ):
            raise Fault("invalid_key")
        if same_endpoint and not api_key and args.get("clear_key") is not True:
            api_key = prior.api_key
        if protocol == "native":
            api_key = ""
        # Editing a target or replacing its credentials always resets command permission.
        unchanged = bool(same_endpoint and prior.api_key == api_key)
        return cls(
            prior.id if prior else secrets.token_hex(16),
            name,
            str(addr),
            protocol,
            port,
            api_key,
            camera_port,
            unchanged and prior.enabled,
            unchanged and protocol == "moonraker" and prior.send_enabled,
        )

    def public(self):
        return {
            "id": self.id,
            "label": self.label,
            "protocol": self.protocol,
            "port": self.port,
            "camera_port": self.camera_port,
            "has_key": bool(self.api_key),
            "enabled": self.enabled,
            "send_enabled": self.send_enabled,
        }

    def public_data(self, value):
        """Hide any echoed connection settings before forwarding printer text."""
        if isinstance(value, str):
            for secret in (self.api_key, self.host):
                if secret:
                    value = value.replace(secret, "[redacted]")
        elif isinstance(value, list):
            return [self.public_data(item) for item in value]
        elif isinstance(value, dict):
            return {k: self.public_data(v) for k, v in value.items()}
        return value

    def ask_access(self):
        # OrcaSlicer prompts for a new numeric destination on the UI thread at this audited call.
        socket.getaddrinfo(
            self.host,
            self.port,
            socket.AF_INET,
            socket.SOCK_STREAM,
            0,
            socket.AI_NUMERICHOST,
        )


class Store:
    def __init__(self, path):
        self.path = path
        self.devices = {}
        self.selected = ""
        self.revision = None
        if path is None:
            return
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_CONFIG_BYTES + 1)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise Fault("storage") from exc
        try:
            if len(data) > MAX_CONFIG_BYTES:
                raise ValueError()
            # Compare the complete file, including legacy records without a revision.
            self.revision = data
            data = json.loads(data)
            records = data["devices"]
            if (
                type(data.get("schema")) is not int
                or data["schema"] != 1
                or not isinstance(records, list)
                or len(records) > MAX_DEVICES
            ):
                raise ValueError()
            for record in records:
                entry = Device.create(record)
                if any(
                    d.label.casefold() == entry.label.casefold()
                    or (d.host, d.protocol, d.port)
                    == (entry.host, entry.protocol, entry.port)
                    for d in self.devices.values()
                ):
                    raise ValueError("Duplicate printer")
                key = record["id"]
                if (
                    not isinstance(key, str)
                    or not re.fullmatch("[0-9a-f]{32}", key)
                    or key in self.devices
                ):
                    raise ValueError()
                send_enabled = record.get("send_enabled", False)
                if (
                    type(record.get("enabled", False)) is not bool
                    or type(send_enabled) is not bool
                    or (send_enabled and entry.protocol != "moonraker")
                ):
                    raise ValueError()
                self.devices[key] = replace(
                    entry,
                    id=key,
                    enabled=record.get("enabled") is True,
                    send_enabled=send_enabled,
                )
            self.selected = data["selected"]
            if not isinstance(self.selected, str) or (
                self.selected not in self.devices
                if self.devices
                else bool(self.selected)
            ):
                raise ValueError()
        except (
            AttributeError,
            Fault,
            KeyError,
            RecursionError,
            TypeError,
            ValueError,
        ) as exc:
            raise Fault("storage") from exc

    @property
    def page_revision(self):
        # Keep private file contents opaque even for predictable legacy records.
        return hmac.digest(_REVISION_KEY, self.revision or b"", "sha256").hex()

    def refresh(self):
        current = Store(self.path)
        if current.revision != self.revision:
            self.devices, self.selected = current.devices, current.selected
            self.revision = current.revision
            return True
        return False

    def verify(self):
        if self.refresh():
            raise Fault("config_changed")

    @contextmanager
    def locked(self):
        if self.path is None:
            raise Fault("storage")
        # Lock a stable sibling. Replacing printers.json changes its inode.
        with ExitStack() as stack:
            try:
                lock = stack.enter_context(self.path.with_suffix(".lock").open("a+b"))
                if os.name == "nt":
                    import msvcrt

                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX)
            except OSError as exc:
                raise Fault("storage") from exc
            self.verify()
            yield

    def save(self, devices, selected, revision):
        with self.locked():
            if revision != self.page_revision:
                raise Fault("config_changed")
            self._write(devices, selected)

    def _write(self, devices, selected):
        # A revoke followed by re-enabling the same device still invalidates receipts.
        data = json.dumps(
            {
                "schema": 1,
                "revision": secrets.token_hex(16),
                "devices": [asdict(device) for device in devices.values()],
                "selected": selected,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        temp_path = None
        try:
            fd, temp_path = tempfile.mkstemp(prefix=".printers-", dir=self.path.parent)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.path)
            temp_path = None
        except OSError as exc:
            raise Fault("storage") from exc
        finally:
            if temp_path is not None:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
        self.devices, self.selected = devices, selected
        self.revision = data

    def public(self):
        return {
            "revision": self.page_revision,
            "printers": [device.public() for device in self.devices.values()],
            "selected": self.selected,
        }


@dataclass(frozen=True)
class Confirmation:
    token: str
    device: Device
    job: tuple
    state: str
    action: str
    expires: float


class Control:
    """One serialized page operation at a time. Confirmation state stays in memory."""

    def __init__(self, store, printer=None, clock=time.monotonic):
        self.store = store
        self.printer = printer if printer is not None else Printer()
        self.clock = clock
        self.confirmation = None
        self.closed = Event()
        self.revoked = Event()
        self.listed_paths = set()

    def _device(self, args):
        key = args.get("device")
        if not isinstance(key, str) or key not in self.store.devices:
            raise Fault("select_printer")
        return self.store.devices[key]

    def _selected(self, args):
        device = self._device(args)
        if device.id != self.store.selected:
            raise Fault("target_changed")
        return device

    def _save(self, args):
        existing = self.store.devices
        prior = self._device(args) if args.get("device") else None
        device = Device.create(args, prior)
        if len(existing) >= MAX_DEVICES and not prior:
            raise Fault("too_many")
        # Names compare as Spoolman locations do (case and spacing ignored); the label is saved as typed.
        # Stored twins stay loadable, and renaming one of them resolves the conflict.
        for other in existing.values():
            if other.id != device.id and (
                location_key(device.label) == location_key(other.label)
                or (device.host, device.protocol, device.port)
                == (other.host, other.protocol, other.port)
            ):
                raise Fault("duplicate_printer")
        self.store.save(
            {**existing, device.id: device}, device.id, args.get("revision")
        )

    def read_extra(self, device, kind, args):
        """Run optional reads without delaying status or printer controls."""
        if self.closed.is_set():
            raise Fault("closed")
        if device is not self._selected(args):
            raise Fault("target_changed")
        if kind == "history":
            result = self.printer.history(device)
        elif kind == "live":
            result = camera.exchange(device, args.get("sdp"))
        else:
            raise Fault("unsupported")
        if device is not self._selected(args):
            raise Fault("target_changed")
        return result

    def handle(self, kind, args):
        if self.closed.is_set():
            raise Fault("closed")
        try:
            return self._handle(kind, args)
        except Fault as exc:
            if str(exc) in ("config_changed", "storage"):
                self.confirmation = None
                self.listed_paths.clear()
            raise

    def _handle(self, kind, args):
        if kind == "config":
            if self.store.refresh():
                self.confirmation = None
                self.listed_paths.clear()
            return self.store.public()
        if kind in ("select", "remove", "save", "controls", "send_settings", "dismiss"):
            self.confirmation = None
            if kind == "dismiss":
                return {}
            self.listed_paths.clear()
            if kind == "save":
                self._save(args)
                return self.store.public()
            device = self._device(args)
            devices = self.store.devices.copy()
            selected = self.store.selected
            if kind == "select":
                selected = device.id
            elif kind == "remove":
                del devices[device.id]
                if device.id == selected:
                    selected = next(iter(devices), "")
            else:
                if device.id != selected:
                    raise Fault("target_changed")
                enabled = args.get("enabled") is True
                if kind == "send_settings":
                    if device.protocol != "moonraker":
                        raise Fault("unsupported")
                    devices[device.id] = replace(device, send_enabled=enabled)
                else:
                    devices[device.id] = replace(device, enabled=enabled)
            self.store.save(devices, selected, args.get("revision"))
            return self.store.public()

        if kind in ("status", "prepare", "run"):
            self.store.verify()
        device = self._selected(args)
        if kind == "status":
            try:
                view = self.printer.sample(device)
            except Exception:
                self.listed_paths.clear()
                raise
            return {
                key: device.public_data(value)
                if key in ("job", "boxes", "external", "diagnostics")
                else value
                for key, value in view.items()
                if key != "job_id" and (key != "actions" or device.enabled)
            }
        if kind == "info":
            return device.public_data(self.printer.info(device))
        if kind == "files":
            self.listed_paths.clear()
            listing = self.printer.files(device)
            # Keep metadata reads scoped to the exact unredacted list for this device.
            listing["files"] = [
                entry
                for entry in listing["files"]
                if device.public_data(entry["path"]) == entry["path"]
            ]
            self.listed_paths.update(entry["path"] for entry in listing["files"])
            return listing
        if kind == "metadata":
            path = args.get("path")
            if device.protocol != "moonraker":
                raise Fault("unsupported")
            if not isinstance(path, str) or path not in self.listed_paths:
                raise Fault("invalid_file")
            return device.public_data(self.printer.file_metadata(device, path))
        if kind == "camera":
            return {"jpeg": self.printer.camera(device)}
        if kind == "prepare":
            self.confirmation = None
            action = args.get("action")
            if not device.enabled:
                raise Fault("controls_off")
            view = self.printer.sample(device)
            self.store.verify()
            if self.closed.is_set() or self.revoked.is_set():
                raise Fault("confirmation")
            if action not in view["actions"] or view["job_id"] is None:
                raise Fault("job_changed")
            receipt = Confirmation(
                secrets.token_hex(24),
                device,
                view["job_id"],
                view["state"],
                action,
                self.clock() + CONFIRM_SECONDS,
            )
            self.confirmation = receipt
            return {
                "token": receipt.token,
                "label": device.label,
                "job": device.public_data(view["job"]),
                "action": action,
            }
        if kind == "run":
            receipt, self.confirmation = self.confirmation, None
            token = args.get("token")
            if (
                not device.enabled
                or not receipt
                or receipt.device != device
                or not isinstance(token, str)
                or token != receipt.token
            ):
                raise Fault("confirmation")
            if self.clock() >= receipt.expires:
                raise Fault("confirmation")

            def authorize(view):
                # Keep the lock from the final check through dispatch, after the LAN read.
                dispatch.enter_context(self.store.locked())
                if (
                    self.closed.is_set()
                    or self.revoked.is_set()
                    or self.clock() >= receipt.expires
                ):
                    raise Fault("confirmation")
                job = view["job_id"]
                if (
                    job is None
                    or job[:2] != receipt.job[:2]
                    or view["state"] != receipt.state
                    or receipt.action not in view["actions"]
                ):
                    raise Fault("job_changed")
                if device.protocol == "moonraker":
                    _, _, eventtime, duration = job
                    _, _, prepared_at, prepared_duration = receipt.job
                    # A replacement cannot already have been running at preparation.
                    if eventtime <= prepared_at or duration <= max(
                        prepared_duration, eventtime - prepared_at
                    ):
                        raise Fault("job_changed")

            with ExitStack() as dispatch:
                self.printer.sample(device, authorize, receipt.action)
            return {}
        raise Fault("unknown_request")
