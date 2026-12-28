"""Read-only Spooler stock on the plugin mesh, matched to physical CFS positions.

Creality Control joins the in-memory plugin mesh of Orca UI Foundation v6.1.1 (mesh.py, MIT) as
"crealitycontrol" and reads Spooler's "spool_source" capability, version 1, from the same OrcaSlicer
process. A spool belongs to a CFS position only when its Spoolman location is exactly
"<printer name> S<n>": n = 4 x (module - 1) + slot, 1..16, case and spacing ignored. Nothing is written
to Spoolman, Spooler, a printer, the project or a preset, and nothing is booked.

Adapted on 2026-12-28 by Heitor Ramon Ribeiro (bloodf) from GPL-3.0-only code:
- U1 Control, https://github.com/bloodf/u1control at 1321e12: src/u1control/peers.py (parse_source,
  _stock_answer, _row) and src/u1control/spoolman.py (unique_active_spools).
- Spooler v0.48.4, https://github.com/bloodf/spooler, a fork of Spoolio by Dan J Moore, copyright 2026
  Dan J Moore, Heitor Ramon Ribeiro and Spooler contributors: plugin/spooler/moonraker.py
  (_location_key, location_for) and the spool_source contract in plugin/spooler/peers.py.
- Kobra Control, https://github.com/bloodf/kobracontrol at 3dfc5e9: src/kobracontrol/spooler_bridge.py
  (profiles_problem, profile_lookup, _label_lookup, tray_filament_id).
- Flashforge Control, https://github.com/bloodf/flashforgecontrol at 529cf9b: src/flashforgecontrol/spools.py
  (FIRST_SOURCE and the Spooler version check in Reader.snapshot), added 2026-12-28.
Changes: only the mesh capability is read (no presence or stock files, no Spooler settings); positions
are Creality CFS S1-S16; every uncertain, stale, partial, duplicated or ambiguous reading is refused
instead of guessed; a preset id is reported only for the exact printer label of the active preset.
"""

import json
import math
import os
import re
import threading
import time
from urllib.parse import urlsplit

from . import mesh as _mesh
from .protocol import label

MESH_ID = "crealitycontrol"
NAME = "Creality Control"
SPOOLER = "spooler"
STALE = 120.0
FUTURE_SLACK = 5.0
ROWS_MAX = 2000
POSITIONS = 16
BEAT = 5.0
FIRST_SOURCE = (0, 39, 17)  # the first Spooler release publishing "spool_source"
FAMILY = {"native": "creality-lan", "moonraker": "creality-moonraker"}
PROFILES_FILE = ("spooler", "profiles.json")
PROFILES_MAX = 2 * 1024 * 1024
PRESET_PREFIX = "_local/spooler/"
PRESET_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")

_lock = threading.Lock()
_state = {"mesh": None, "users": 0}
_profiles_cache = {}


def location_key(text):
    """Spooler's comparison of Spoolman locations: spacing collapsed, case folded."""
    return " ".join(str(text or "").split()).casefold()


def position(location, printer):
    """The CFS position 1..16 a location names for this printer key, else None."""
    match = re.fullmatch(r"(.*) s([0-9]{1,2})", location_key(location))
    if not match or match[1] != printer or match[2].startswith("0"):
        return None
    number = int(match[2])
    return number if 1 <= number <= POSITIONS else None


def published(devices):
    """Saved printers as mesh entries: the address with its port and the name their links use."""
    return [
        {
            "host": f"{d.host}:{d.port}",
            "name": d.label,
            "link_name": d.label,
            "family": FAMILY[d.protocol],
        }
        for d in devices.values()
    ]


def join(version, devices):
    """Join the mesh once per process; every join needs one leave. False when the mesh is unusable."""
    with _lock:
        if _state["mesh"] is None:
            handle = _mesh.Mesh(MESH_ID, NAME, version)
            try:
                handle.join(printers=published(devices))
                handle.start(every=BEAT)
            except (RuntimeError, TypeError, ValueError):
                handle.leave()
                return False
            _state["mesh"] = handle
        _state["users"] += 1
        return True


def leave():
    with _lock:
        _state["users"] = max(0, _state["users"] - 1)
        handle = _state["mesh"]
        if _state["users"] or handle is None:
            return
        _state["mesh"] = None
    handle.leave()


def publish(devices):
    with _lock:
        handle = _state["mesh"]
        if handle is not None:
            try:
                handle.update(printers=published(devices))
            except (RuntimeError, TypeError, ValueError):
                pass


def _view():
    return _state["mesh"] or _mesh.Mesh(MESH_ID, NAME, "")


def _num(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def _origin_ok(value):
    if not isinstance(value, str) or not value or len(value) > 512:
        return False
    try:
        parts = urlsplit(value)
        return (
            parts.scheme in ("http", "https")
            and bool(parts.hostname)
            and parts.username is None
            and parts.password is None
        )
    except ValueError:
        return False


def read_source(now=None):
    """Spooler's current stock or the reason it can't be used. Never raises."""
    now = time.time() if now is None else now
    try:
        view = _view()
        peer = view.peer(SPOOLER, legacy=False)
        entry = view.entry(SPOOLER) or {}
    except Exception:  # noqa: BLE001 - another plugin's data must never break status
        return {"state": "invalid"}
    if peer is None:
        return {"state": "absent"}
    if peer.state != "running":
        return {"state": "stopped" if peer.state == "stale" else "incompatible"}
    cap = peer.cap("spool_source", 1)
    if cap is None:
        # Spooler 0.39.17+ publishes the capability with its first Spoolman read; older ones never do.
        state = peer.cap_state("spool_source", 1)
        version = tuple(int(n) for n in re.findall(r"\d+", str(peer.version))[:3])
        return {"state": "waiting" if state == "update" and version >= FIRST_SOURCE else state}
    gen, rows, ts = cap.get("gen"), cap.get("rows"), _num(cap.get("ts"))
    if type(gen) is not int or not isinstance(peer.session, str) or not peer.session:
        return {"state": "invalid"}
    if cap.get("source") != "spoolman":
        return {"state": "not_spoolman"}
    if not _origin_ok(cap.get("origin")):
        return {"state": "invalid"}
    if cap.get("error"):
        return {"state": "error"}
    if not isinstance(rows, list) or cap.get("count") != len(rows):
        return {"state": "incompatible"}
    if len(rows) >= ROWS_MAX:
        return {"state": "partial"}
    if not ts:
        return {"state": "waiting"}
    age = now - ts
    if age > STALE or age < -FUTURE_SLACK:
        return {"state": "stale", "age": int(max(0, age))}
    seen, duplicates, valid = set(), set(), []
    for row in rows:
        sid = row.get("id") if isinstance(row, dict) else None
        if type(sid) is not int or sid <= 0:
            continue
        (duplicates if sid in seen else seen).add(sid)
        valid.append((sid, row))
    return {
        "state": "ok",
        "key": f"{peer.session}:{gen}",
        "age": int(max(0, age)),
        "rows": valid,
        "duplicates": duplicates,
        "started": _num(entry.get("started")),
    }


def _other_names():
    names = set()
    for peer in _view().peers():
        if peer.id == MESH_ID or not peer.running:
            continue
        for printer in peer.printers:
            if isinstance(printer, dict):
                name = printer.get("link_name") or printer.get("name")
                if isinstance(name, str) and name.strip():
                    names.add(location_key(name))
    return names


def _family(text):
    found = re.match(r"[A-Z]+", text.strip().upper()) if isinstance(text, str) else None
    return found[0] if found else ""


def _public(sid, row):
    grams = _num(row.get("remaining"))
    return {
        "id": sid,
        "name": label(row.get("name"), 80) or label(row.get("material"), 32),
        "grams": round(grams) if grams is not None and 0 <= grams <= 1e6 else None,
    }


def match(view, device, devices, source):
    """Mark each CFS slot of a status view with its Spoolman spool or the reason none is shown.

    Returns (summary for the page, {(module, slot): (spool id, row)} accepted)."""
    summary = {"state": source["state"]}
    if "age" in source:
        summary["age"] = source["age"]
    if source["state"] != "ok":
        return summary, {}
    printer = location_key(device.label)
    if (
        not printer
        or any(
            other.id != device.id and location_key(other.label) == printer
            for other in devices.values()
        )
        or printer in _other_names()
    ):
        return {**summary, "state": "collision"}, {}
    places = {}
    for sid, row in source["rows"]:
        number = position(row.get("location"), printer)
        if number:
            places.setdefault(number, []).append((sid, row))
    accepted = {}
    native = device.protocol == "native"
    for box in view.get("boxes", []):
        slots = box.get("slots", [])
        complete = sorted(slot["id"] for slot in slots) == [0, 1, 2, 3]
        certain = box.get("connected") is True if native else True
        for slot in slots:
            found = places.pop(4 * box["id"] + slot["id"] + 1, None)
            if not found:
                continue
            sid, row = found[0]
            if not certain:
                problem = "module"
            elif not complete:
                problem = "partial"
            elif any(s in source["duplicates"] for s, _ in found):
                problem = "duplicate"
            elif len(found) > 1:
                problem = "ambiguous"
            elif slot.get("state") == 0:
                problem = "empty"
            elif slot.get("state") not in (1, 2):
                problem = "uncertain"
            elif (
                _family(slot.get("type"))
                and _family(row.get("material"))
                and _family(slot.get("type")) != _family(row.get("material"))
            ):
                problem = "mismatch"
            else:
                slot["spool"] = _public(sid, row)
                accepted[(box["id"], slot["id"])] = (sid, row)
                continue
            slot["spool_state"] = problem
    summary["unplaced"] = sum(len(found) for found in places.values())
    return summary, accepted


def read_profiles(storage, started):
    """Spooler's profiles.json v1 when written during the running Spooler session, else None."""
    root = _mesh.data_root(str(storage)) if storage else ""
    if not root or started is None:
        return None
    path = os.path.join(root, *PROFILES_FILE)
    try:
        info = os.stat(path)
        if info.st_size > PROFILES_MAX:
            return None
        stamp = (path, info.st_mtime_ns, info.st_size)
        if _profiles_cache.get("stamp") != stamp:
            with open(path, "rb") as stream:
                doc = json.loads(stream.read(PROFILES_MAX + 1))
            _profiles_cache.update(stamp=stamp, doc=doc)
        doc = _profiles_cache["doc"]
    except (OSError, ValueError, RecursionError):
        return None
    updated = _num(doc.get("updated")) if isinstance(doc, dict) else None
    if (
        not isinstance(doc, dict)
        or type(doc.get("version")) is not int
        or doc["version"] != 1
        or not isinstance(doc.get("filaments"), dict)
        or not isinstance(doc.get("ids"), dict)
        or updated is None
        or updated < int(started)
    ):
        return None
    return doc


def _label_lookup(entry, model, nozzle):
    if not isinstance(entry, dict):
        return ""
    names = {
        location_key(k): v
        for k, v in entry.items()
        if isinstance(k, str) and isinstance(v, str)
    }
    if len(names) != len(entry):
        return ""
    want = location_key(model)
    if not want:
        return ""
    exact = names.get(f"{want} {location_key(nozzle)}") if nozzle else None
    if exact:
        return exact
    if names.get(want) and not any(key.startswith(want + " ") for key in names):
        return names[want]
    return ""


def tray_id(profiles, sid, row, context):
    """The filament_id of Spooler's preset for this spool on the active printer label, else ""."""
    if not profiles or not context:
        return ""
    model, nozzle = context
    filament = row.get("filament_id")
    spools = profiles.get("spools") if isinstance(profiles.get("spools"), dict) else {}
    for table, key in ((spools, sid), (profiles["filaments"], filament)):
        if type(key) is not int or key <= 0:
            continue
        name = _label_lookup(table.get(str(key)), model, nozzle)
        if name:
            value = (
                profiles["ids"].get(name) if name.startswith(PRESET_PREFIX) else None
            )
            return (
                value if isinstance(value, str) and PRESET_ID.fullmatch(value) else ""
            )
    return ""
