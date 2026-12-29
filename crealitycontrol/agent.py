"""OrcaSlicer Device capability for saved LAN printers."""

import json
import re
from pathlib import Path
from threading import Event, RLock, Thread
from urllib.parse import urlsplit

try:
    import orca
except ModuleNotFoundError as exc:
    if exc.name != "orca":
        raise
    orca = None

_api = getattr(orca, "printer_agent", None)


def _preset_binding(preset=None):
    try:
        if preset is None:
            preset = orca.host.preset_bundle().current_printer_preset()
        selected = preset.config_value("printer_agent")
        if selected != AGENT_ID:
            return ("syncOther" if selected else "syncNone"), ""
        host = preset.config_value("print_host")
        if not host:
            return "syncAddress", ""
        if "://" not in host:
            host = "http://" + host
        address = urlsplit(host)
        port = preset.config_value("printhost_port") or address.port
        if address.port is not None and str(port) != str(address.port):
            return "syncAddress", ""
        if (
            address.scheme == "http"
            and address.hostname
            and address.username is None
            and address.path in ("", "/")
            and not address.query
            and not address.fragment
        ):
            return (
                "syncMatch",
                f"{address.hostname}:{port}" if port else address.hostname,
            )
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return "syncUnavailable", ""
    return "syncAddress", ""


def _devices_at(endpoint, devices):
    return [d for d in devices.values() if endpoint in (d.host, f"{d.host}:{d.port}")]


def sync_status(device, devices):
    """Read the active preset on the host thread, without sending its address."""
    if (
        CrealityAgent is None
        or getattr(getattr(_api, "FilamentSyncMode", None), "Subscription", None)
        is None
    ):
        return "syncUnavailable"
    state, endpoint = _preset_binding()
    if not endpoint:
        return state
    matches = _devices_at(endpoint, devices)
    if device not in matches:
        return "syncMismatch"
    return state if len(matches) == 1 else "syncAddress"


def _percent_fields(payload, view, fields):
    for dest, source, divisor in fields:
        value = view.get(source)
        if value is not None:
            payload[dest] = int(value / divisor)


from . import spools
from .control import Store
from .protocol import Fault, Printer

AGENT_ID = "crealitycontrol"
SEND_REGISTERED = False
_PROBE_ERRORS = (Fault, OSError, RuntimeError, TypeError, ValueError)
_STATES = {
    "idle": "IDLE",
    "printing": "RUNNING",
    "paused": "PAUSE",
    "preparing": "PREPARE",
    "complete": "FINISH",
    "cancelled": "FAILED",
    "error": "FAILED",
    "pausing": "PAUSE",
    "stopping": "RUNNING",
    "restoring": "PREPARE",
}


# OrcaFilamentLibrary @System presets and their inherited filament IDs.
_GENERIC = {
    "PLA": ("PLA", "OFDSrzZ8"),
    "PETG": ("PETG", "OFYPdQJh"),
    "ABS": ("ABS", "OFY9muEs"),
    "ASA": ("ASA", "OFLPAxz3"),
    "PC": ("PC", "OFLakOUI"),
    "PA": ("PA", "OFg8ndtj"),
    "PLA-CF": ("PLA-CF", "OFWbdGsC"),
    "PA-CF": ("PA-CF", "OFQLcbps"),
    "PETG-CF": ("PETG-CF", "OFoYSJKi"),
    "PCTG": ("PCTG", "OFu1evlr"),
    "PLA Silk": ("PLA", "OFesA6rF"),
    "PLA Matte": ("PLA", "OFmY0l6t"),
    "PLA High Speed": ("PLA", "OFmpMwxS"),
    "PETG HF": ("PETG", "OF7lOgYF"),
}
_MATERIAL_LABELS = {
    **{name.upper(): name for name in _GENERIC},
    "PLA-SILK": "PLA Silk",
    "PLA-MATTE": "PLA Matte",
    "PLA-HIGH SPEED": "PLA High Speed",
    "PETG-HF": "PETG HF",
}
_VARIANT_BASE = {
    "PLA-CF": "PLA",
    "PA-CF": "PA",
    "PETG-CF": "PETG",
    "PLA Silk": "PLA",
    "PLA Matte": "PLA",
    "PLA High Speed": "PLA",
    "PETG HF": "PETG",
}


def material_profile(slot):
    """Describe an Orca generic preset supported by this normalized CFS slot."""
    profile = {"status": "unreported", "name": "", "id": "", "type": ""}
    state = slot.get(
        "state", 1
    )  # Legacy Moonraker slots only included recognized material.
    if state == 0:
        return dict(profile, status="empty")
    if state not in (1, 2):
        return profile

    raw_type, raw_name = slot.get("type", ""), slot.get("name", "")
    profile["status"] = "unknown"
    if not slot.get("labels_valid", True) or any(
        not isinstance(label, str)
        or len(label) > limit
        or (label and not label.isprintable())
        for label, limit in ((raw_type, 32), (raw_name, 80))
    ):
        return profile

    kind = _MATERIAL_LABELS.get(raw_type.strip().upper())
    if not kind:
        return profile
    label = raw_name.strip().upper()
    vendor, _, material_name = label.partition(" ")
    if vendor in ("GENERIC", "CREALITY") and material_name:
        label = material_name
    material = _MATERIAL_LABELS.get(label) if label else kind
    if not material:
        return profile
    if kind != material and _VARIANT_BASE.get(material) != kind:
        return dict(profile, status="conflict")

    preset_type, preset_id = _GENERIC[material]
    name = f"Generic {material} @System"
    color = slot.get("color", "")
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        return dict(profile, status="missing_color", name=name, type=preset_type)
    return {
        "status": "matched",
        "name": name,
        "id": preset_id,
        "type": preset_type,
        "material": material,
    }


def _tray(index, profile=None, color=""):
    preset = profile["id"] if profile else ""
    tray = {
        "id": str(index),
        "tag_uid": "0000000000000000",
        "tray_type": profile["type"] if preset else "",
        "tray_info_idx": preset,
        "tray_color": color[1:].upper() + "FF" if color else "00000000",
    }
    if color:
        tray.update(cols=[tray["tray_color"]], ctype=1)
    if not preset:
        tray["tray_slot_placeholder"] = "1"
    return tray


def _first_nozzle(preset):
    nozzle = preset.config_value("nozzle_diameter")
    return re.split(r"[,;]", str(nozzle or ""), maxsplit=1)[0].strip()


def _preset_context(device):
    """Model, nozzle, active preset and system root for Spooler, read on the UI thread."""
    try:
        bundle = orca.host.preset_bundle()
        preset = bundle.current_printer_preset()
        state, endpoint = _preset_binding(preset)
        if state != "syncMatch" or endpoint not in (
            device.host,
            f"{device.host}:{device.port}",
        ):
            return None
        root = bundle.printers.get_selected_preset() if preset.is_system else preset
        if root is None or (preset.is_system and root.name != preset.name):
            return None
        seen = set()
        while not root.is_system:
            seen.add(root.name)
            parent = root.config_value("inherits")
            root = bundle.printers.find_preset(parent) if parent else None
            if root is None or root.name in seen:
                return None
        nozzle = _first_nozzle(preset)
        if not nozzle or nozzle != _first_nozzle(root):
            return None
        model = root.config_value("printer_model")
        model = " ".join(model.split()) if isinstance(model, str) else ""
        return (model, nozzle, preset.name, root.name) if model and root.name else None
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return None


def _spooler_candidates(device, view, devices, folder, context, *, cached_only=False):
    """Spooler preset name, ID and spool ID for each matched slot. None means the map needs a read."""
    try:
        if not context:
            return {}
        source = spools.read_source()
        _, accepted = spools.match(view, device, devices, source, annotate=False)
        if not accepted:
            return {}
        profiles = spools.read_profiles(
            folder, source.get("started"), cached_only=cached_only
        )
        if profiles is spools.PROFILES_PENDING:
            return None
        candidates = {}
        for place, (sid, row) in accepted.items():
            value = spools.tray_preset(profiles, sid, row, context)
            if value:
                candidates[place] = (*value, sid)
        return candidates
    except Exception:  # noqa: BLE001 - keep the Generic profile when Spooler data is unusable.
        return {}


def _compatible_spooler_ids(candidates, context):
    if not candidates or context is None:
        return {}
    _, _, _, root = context
    # Spooler writes one root. The host serializes string lists with quotes and C-style escapes.
    escaped = root.translate(
        str.maketrans({'"': r"\"", "\\": r"\\", "\r": r"\r", "\n": r"\n"})
    )
    scopes = {f'"{escaped}"'}
    if escaped == root and ";" not in root:
        scopes.add(root)
    try:
        filaments = orca.host.preset_bundle().filaments
        selected_name = filaments.get_selected_preset_name()
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return {}
    ids = {}
    for place, (name, value, _) in candidates.items():
        try:
            # AMS sync uses saved collection presets, even if the selected one has unsaved edits.
            preset = (
                filaments.get_selected_preset()
                if selected_name == name
                else filaments.find_preset(name)
            )
            if (
                preset is not None
                and preset.name == name
                and preset.is_compatible
                and not preset.config_value("inherits")
                and preset.config_value("compatible_printers") in scopes
                and preset.config_value("filament_id") in (None, value)
            ):
                ids[place] = value
        except (AttributeError, RuntimeError, TypeError, ValueError):
            continue
    return ids


def _ams(device, view, ids=None):
    units = []
    modules = loaded = 0
    for box in view.get("boxes", []):
        if device.protocol == "native" and not box["connected"]:
            continue
        module = box["id"]
        trays = [_tray(i) for i in range(4)]
        for slot in box["slots"]:
            state = slot.get("state", 1 if device.protocol != "native" else None)
            if state not in (1, 2):
                continue
            index = slot["id"]
            profile = material_profile(slot)
            spooler = (ids or {}).get((module, index))
            # A Spooler preset replaces the generic one only for a confirmed, compatible reading.
            if spooler and profile["status"] == "matched":
                profile = dict(profile, id=spooler)
            trays[index] = _tray(index, profile, slot["color"])
            loaded |= 1 << (module * 4 + index)
        modules |= 1 << module
        units.append(
            {
                "id": str(module),
                "info": "0002",
                "display_name": f"CFS {module + 1}",
                "tray": trays,
            }
        )
    return {
        "ams": units,
        "ams_exist_bits": f"{modules:X}",
        "tray_exist_bits": f"{loaded:X}",
        "calibrate_remain_flag": False,
    }


def _probe(device):
    view = Printer().sample(device)
    if view.get("state") in (None, "unknown"):
        raise Fault("incompatible")
    return view


def _firmware_version(device):
    try:
        value = Printer().info(device).get("firmware_version", "")
    except (AttributeError, *_PROBE_ERRORS):
        return ""
    if not isinstance(value, str):
        return ""
    return value.replace(device.api_key, "[redacted]") if device.api_key else value


def _transfer():
    try:
        from .transfer import send
    except ImportError:
        return None
    return send


def _send_enabled(device):
    return (
        SEND_REGISTERED
        and device.protocol == "moonraker"
        and getattr(device, "send_enabled", False) is True
    )


def _storage_ready(device):
    if not _send_enabled(device) or _transfer() is None:
        return False
    try:
        result = Printer().files(device)
        return (
            isinstance(result, dict)
            and isinstance(result.get("files"), list)
            and type(result.get("truncated")) is bool
        )
    except (AttributeError, *_PROBE_ERRORS):
        return False


def _status(device, view, storage, ids=None):
    payload = {
        "command": "push_status",
        "ams": _ams(device, view, ids),
        "msg": 0,
        "sequence_id": "0",
        "support_mqtt_alive": True,
        "sdcard": storage,
        "home_flag": (1 << 8) if storage else 0,
        "support_send_to_sd": storage,
    }
    state = _STATES.get(view["state"])
    if state:
        payload["gcode_state"] = state
    filename = view["job"]
    if device.api_key:
        filename = filename.replace(device.api_key, "[redacted]")
    payload["subtask_name"] = payload["gcode_file"] = filename
    _percent_fields(payload, view, (("mc_percent", "progress", 1),))
    _percent_fields(
        payload,
        view.get("timing", {}),
        (
            ("mc_remaining_time", "remaining_seconds", 60),
            ("layer_num", "current_layer", 1),
            ("total_layer_num", "total_layers", 1),
        ),
    )
    for prefix, (current, target) in view["temps"].items():
        if current is not None:
            payload[prefix + "_temper"] = current
        if target is not None:
            payload[prefix + "_target_temper"] = target
    return json.dumps({"print": payload})


if isinstance(getattr(_api, "PrinterAgentBase", None), type) and callable(
    getattr(_api, "AgentInfo", None)
):

    class CrealityAgent(_api.PrinterAgentBase):
        """Publish saved LAN devices and monitor the one selected in OrcaSlicer."""

        def __init__(self):
            super().__init__()
            self._lock = RLock()
            self._wake = Event()
            self._worker = None
            self._generation = 0
            self._target = None
            self._selected = ""
            self._firmware = ""
            self._folder = None
            self._closed = False
            self._callbacks = {}
            self._context = None
            self._joined = False

        def get_name(self):
            return "Creality Control LAN"

        def get_filament_sync_mode(self):
            return _api.FilamentSyncMode.Subscription

        def get_agent_info(self):
            from . import VERSION

            return _api.AgentInfo(
                AGENT_ID, self.get_name(), VERSION, "Creality Control device monitoring"
            )

        def on_load(self):
            try:
                storage = orca.host.plugin.storage()
                self._folder = Path(storage) if storage else None
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
                self._folder = None
            from . import VERSION

            self._joined = spools.join(VERSION, self._devices())

        def on_unload(self):
            with self._lock:
                self._closed = True
                self._detach()
                self._callbacks.clear()
                joined, self._joined = self._joined, False
            if joined:
                spools.leave()

        def _devices(self):
            folder = self._folder
            if folder is None:
                return {}
            try:
                return Store(folder / "printers.json").devices
            except _PROBE_ERRORS:
                return {}

        def _lookup(self, dev_id, devices):
            if dev_id in devices:
                return devices[dev_id]
            # The host creates an address-based device for a preset with a print host.
            matches = _devices_at(dev_id, devices)
            return matches[0] if len(matches) == 1 else None

        def _set_callback(self, name, fn):
            with self._lock:
                if not self._closed:
                    self._callbacks[name] = fn
            return 0

        def set_on_ssdp_msg_fn(self, fn):
            return self._set_callback("discovery", fn)

        def set_on_local_connect_fn(self, fn):
            return self._set_callback("connection", fn)

        def set_on_local_message_fn(self, fn):
            return self._set_callback("status", fn)

        def set_queue_on_main_fn(self, fn):
            return self._set_callback("queue", fn)

        def _unused_callback(self, fn):
            return 0

        set_on_message_fn = _unused_callback
        set_on_user_message_fn = _unused_callback
        set_on_printer_connected_fn = _unused_callback
        set_on_subscribe_failure_fn = _unused_callback
        set_server_callback = _unused_callback

        def _emit(self, generation, name, *args, context=False, candidates=None):
            # A CFS status carries its sampled view until the UI checks the preset context.
            with self._lock:
                queue = self._callbacks.get("queue")

            def deliver():
                with self._lock:
                    if self._closed or generation != self._generation:
                        return
                    if name == "status" or (name == "connection" and args[0] == 0):
                        device = self._target
                        if device is None:
                            return
                        devices = self._devices()
                        if self._lookup(self._selected, devices) != device:
                            return
                        if queue is not None and context is not False:
                            # Orca runs this on its UI thread and changes the printer preset there, often without
                            # reconnecting or asking for pushall. Drop a status built for another preset or nozzle;
                            # the woken worker sends one for the active preset.
                            fresh = _preset_context(device)
                            if fresh != context:
                                self._context = (generation, fresh)
                                self._wake.set()
                                return
                    fn = self._callbacks.get(name)
                    if fn is not None:
                        if context is False:
                            fn(*args)
                        else:
                            dev_id, view, storage = args
                            ids = {}
                            if queue is not None and candidates:
                                ids = _compatible_spooler_ids(candidates, context)
                                current = _spooler_candidates(
                                    device,
                                    view,
                                    devices,
                                    self._folder,
                                    context,
                                    cached_only=True,
                                )
                                if current is None:
                                    self._wake.set()
                                    return
                                if current != candidates:
                                    self._wake.set()
                                    ids = {
                                        place: value
                                        for place, value in ids.items()
                                        if current.get(place) == candidates[place]
                                    }
                            fn(dev_id, _status(device, view, storage, ids))

            try:
                if queue is None:
                    deliver()
                else:
                    queue(deliver)
            except (RuntimeError, TypeError, ValueError):
                return

        def start_discovery(self, start, sending):
            if not start:
                return True
            _, preset_endpoint = _preset_binding()
            devices = self._devices()
            bound = _devices_at(preset_endpoint, devices)
            for device in devices.values():
                address = f"{device.host}:{device.port}"
                # Let Orca establish the preset's binding and its required access marker.
                if bound == [device]:
                    continue
                payload = json.dumps(
                    {
                        "dev_id": device.id,
                        "dev_name": device.label,
                        "dev_ip": address,
                        "dev_type": "",
                        "dev_signal": "0",
                        "connect_type": "lan",
                        "bind_state": "free",
                        "sec_link": "secure",
                        "ssdp_version": "v1",
                    }
                )
                with self._lock:
                    callback = self._callbacks.get("discovery")
                    if self._closed:
                        return False
                    if callback is not None:
                        callback(payload)
            return True

        def bind_detect(self, dev_ip, sec_link, detect):
            if self._closed:
                return -1
            matches = _devices_at(dev_ip, self._devices())
            if len(matches) != 1:
                return -1
            device = matches[0]
            try:
                _probe(device)
            except _PROBE_ERRORS:
                return -1
            if self._closed or self._devices().get(device.id) != device:
                return -1
            detect.dev_id = device.id
            detect.dev_name = device.label
            detect.model_id = ""
            detect.version = ""
            detect.connect_type = "lan"
            detect.bind_state = "free"
            return 0

        def get_user_selected_machine(self):
            with self._lock:
                return self._selected

        def set_user_selected_machine(self, dev_id):
            if dev_id and self._lookup(dev_id, self._devices()) is None:
                return -1
            with self._lock:
                if self._closed:
                    return -1
                if self._selected != dev_id:
                    self._detach()
                    self._selected = dev_id
            return 0

        def connect_printer(self, params):
            device = self._lookup(params.dev_id, self._devices())
            if (
                device is None
                or device.host != params.host
                or params.port not in ("", str(device.port))
                or params.use_ssl
            ):
                return -1
            context = _preset_context(device)
            with self._lock:
                if self._closed:
                    return -1
                if self._target == device and self._selected == params.dev_id:
                    self._context = (self._generation, context)
                    return 0
                self._detach()
                self._selected = params.dev_id
                self._target = device
                self._context = (self._generation, context)
                if self._worker is None:
                    worker = Thread(
                        target=self._poll, daemon=True, name=AGENT_ID + "-device"
                    )
                    self._worker = worker
                    try:
                        worker.start()
                    except (PermissionError, RuntimeError):
                        self._worker = None
                        self._detach()
                        return -1
            return 0

        def _detach(self):
            self._generation += 1
            self._target = None
            self._firmware = ""
            self._context = None
            self._wake.set()

        def disconnect_printer(self):
            with self._lock:
                self._detach()
                self._selected = ""
            return 0

        def _poll(self):
            generation = -1
            while True:
                with self._lock:
                    self._wake.clear()
                    device = self._target
                    if device is None or self._closed:
                        self._worker = None
                        return
                    if generation != self._generation:
                        generation = self._generation
                        connected = None
                        storage = False
                    dev_id = self._selected
                    context = self._context
                    context = (
                        context[1] if context and context[0] == generation else None
                    )
                if self._lookup(dev_id, self._devices()) != device:
                    self._emit(
                        generation, "connection", 2 if connected else 1, dev_id, ""
                    )
                    with self._lock:
                        if generation == self._generation:
                            self._target = None
                    continue
                try:
                    view = _probe(device)
                    if not self._current(device, generation):
                        continue
                    if connected is not True:
                        storage = _storage_ready(device)
                        firmware = _firmware_version(device)
                    devices = self._devices()
                    candidates = _spooler_candidates(
                        device, view, devices, self._folder, context
                    )
                except _PROBE_ERRORS:
                    if connected is not False:
                        self._emit(
                            generation, "connection", 2 if connected else 1, dev_id, ""
                        )
                    connected = False
                else:
                    if self._devices().get(device.id) != device:
                        continue
                    if connected is not True:
                        with self._lock:
                            if generation == self._generation:
                                self._firmware = firmware
                        self._emit(generation, "connection", 0, dev_id, "")
                    connected = True
                    self._emit(
                        generation,
                        "status",
                        dev_id,
                        view,
                        storage,
                        context=context,
                        candidates=candidates,
                    )
                self._wake.wait(3)

        def _job_target(self, params):
            if params.connection_type != "lan":
                return None
            with self._lock:
                device = self._target
                generation = self._generation
                if device is None or params.dev_id != self._selected:
                    return None
                if params.dev_ip not in (device.host, f"{device.host}:{device.port}"):
                    return None
            if not self._current(device, generation):
                return None
            return device, generation

        def _current(self, device, generation):
            with self._lock:
                return (
                    self._generation == generation
                    and self._target == device
                    and self._lookup(self._selected, self._devices()) == device
                )

        def _unsupported(self, *args):
            return -7020

        check_cert = _unsupported
        ping_bind = _unsupported
        bind = _unsupported
        unbind = _unsupported
        start_print = _unsupported
        start_local_print = _unsupported
        start_local_print_with_record = _unsupported
        start_sdcard_print = _unsupported

        def send_message(self, dev_id, json_str, qos, flag):
            return -7010

        def send_message_to_printer(self, dev_id, json_str, qos, flag):
            # Orca automatically requests these on each successful LAN connection.
            if not isinstance(json_str, str) or len(json_str) > 4096:
                return -7010
            try:
                payload = json.loads(json_str)
            except (ValueError, RecursionError):
                return -7010
            if not isinstance(payload, dict) or len(payload) != 1:
                return -7010
            section, body = next(iter(payload.items()))
            if not isinstance(body, dict):
                return -7010
            command = section, body.get("command")
            if command not in (("pushing", "pushall"), ("info", "get_version")):
                return -7010
            with self._lock:
                if self._target is None or self._selected != dev_id:
                    return -1
                generation = self._generation
                firmware = self._firmware
                target = self._target
            if section == "pushing":
                # Orca asks on the host thread: refresh the active preset's label for Spooler presets.
                context = _preset_context(target)
                with self._lock:
                    if generation == self._generation:
                        self._context = (generation, context)
                        self._wake.set()
                return 0
            reply = {
                "command": "get_version",
                "module": [{"name": "ota", "sw_ver": firmware}] if firmware else [],
                "result": "success" if firmware else "fail",
            }
            self._emit(generation, "status", dev_id, json.dumps({"info": reply}))
            return 0

        def start_send_gcode_to_sdcard(self, params, update_fn, cancel_fn, wait_fn):
            target = self._job_target(params)
            if target is None:
                return -1
            device, generation = target
            if params.project_name == "verify_job":
                try:
                    _probe(device)
                except _PROBE_ERRORS:
                    return -1
                return 0 if self._current(device, generation) else -1
            transfer = _transfer() if _send_enabled(device) else None
            if transfer is None:
                return -7020

            def cancelled():
                return (cancel_fn is not None and cancel_fn()) or not self._current(
                    device, generation
                )

            if cancelled():
                return -18
            if not _storage_ready(device):
                return -4020
            if cancelled():
                return -18

            def update(stage, code, message):
                if self._current(device, generation):
                    update_fn(stage, code, message)

            try:
                return transfer(
                    device, params, update if update_fn else None, cancelled
                )
            except _PROBE_ERRORS:
                return -4020

else:
    CrealityAgent = None
