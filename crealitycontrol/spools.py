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
  (FIRST_SOURCE and the Spooler version check in Reader.snapshot), added 2026-12-28; and at 052c9ca: the
  colour veto (DELTA_E_NEAR in _check) and the rule that a printer label of the model alone never counts
  (tray_ids), added later on 2026-12-28.
- Orca UI Foundation v6.1.1, https://github.com/bloodf/orca-ui-foundation, python/slim/filmatch.py, MIT,
  Copyright (c) 2026 bloodf: norm_colour, to_lab, ciede2000 and delta_e, copied through Flashforge Control.
Changes: only the mesh capability is read (no presence or stock files, no Spooler settings); positions
are Creality CFS S1-S16; every uncertain, stale, partial, duplicated or ambiguous reading is refused
instead of guessed; colour only refuses a spool whose every declared colour is far from the slot's, and
a missing or malformed colour is no evidence; a preset id is reported only for the exact "<model>
<nozzle>" printer label of the active preset.
"""

import hashlib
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
PROFILES_PENDING = object()
PRESET_PREFIX = "_local/spooler/"
PRESET_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")

_lock = threading.Lock()
_state = {"mesh": None, "users": 0}
_profiles_cache = (None, None)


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


# --- Copied unchanged on 2026-12-28 from Flashforge Control at 052c9ca, src/flashforgecontrol/spools.py, which
# copied it from Orca UI Foundation v6.1.1 python/slim/filmatch.py: norm_colour, to_lab, ciede2000, delta_e ---
# MIT License
#
# Copyright (c) 2026 bloodf
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

DELTA_E_UNKNOWN = 1000.0
DELTA_E_NEAR = 15.0


def norm_colour(value):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})([0-9a-fA-F]{2})?", str(value or "").strip())
    return "#" + m.group(1).upper() if m else None


def to_lab(value):
    hex_ = norm_colour(value)
    if not hex_:
        return None

    def linear(c):
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(int(hex_[i:i + 2], 16)) for i in (1, 3, 5))
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def ciede2000(lab1, lab2):
    L1, a1, b1 = lab1
    L2, a2, b2 = lab2
    if not all(map(math.isfinite, (L1, a1, b1, L2, a2, b2))):
        return DELTA_E_UNKNOWN
    c_bar = (math.hypot(a1, b1) + math.hypot(a2, b2)) / 2
    g = 0.5 * (1 - math.sqrt(c_bar ** 7 / (c_bar ** 7 + 25 ** 7)))
    a1p, a2p = a1 * (1 + g), a2 * (1 + g)
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360 if c1p else 0.0
    h2p = math.degrees(math.atan2(b2, a2p)) % 360 if c2p else 0.0
    dl, dc = L2 - L1, c2p - c1p
    dh = 0.0
    if c1p * c2p:
        dh = h2p - h1p
        if dh > 180:
            dh -= 360
        elif dh < -180:
            dh += 360
    dH = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dh) / 2)
    l_bar, cp_bar = (L1 + L2) / 2, (c1p + c2p) / 2
    if not c1p * c2p:
        h_bar = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        h_bar = (h1p + h2p) / 2
    else:
        h_bar = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    t = (1 - 0.17 * math.cos(math.radians(h_bar - 30)) + 0.24 * math.cos(math.radians(2 * h_bar))
         + 0.32 * math.cos(math.radians(3 * h_bar + 6)) - 0.20 * math.cos(math.radians(4 * h_bar - 63)))
    sl = 1 + 0.015 * (l_bar - 50) ** 2 / math.sqrt(20 + (l_bar - 50) ** 2)
    sc = 1 + 0.045 * cp_bar
    sh = 1 + 0.015 * cp_bar * t
    rt = -2 * math.sqrt(cp_bar ** 7 / (cp_bar ** 7 + 25 ** 7)) * math.sin(math.radians(60 * math.exp(-((h_bar - 275) / 25) ** 2)))
    return math.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dH / sh) ** 2 + rt * (dc / sc) * (dH / sh))


def delta_e(a, b):
    la, lb = to_lab(a), to_lab(b)
    if la is None or lb is None:
        return DELTA_E_UNKNOWN
    return ciede2000(la, lb)


# --- End of the code copied from Orca UI Foundation ---


def _colour_far(slot_colour, row):
    """True only when the slot colour and every colour the spool declares are valid and all are far apart.

    Colour never picks a spool and a near colour proves nothing: it only vetoes. Nothing to compare (the
    firmware sent no colour, or the spool has none) or a malformed value is no evidence, so it never vetoes."""
    extra = row.get("colours")
    declared = [row.get("colour"), *(extra if isinstance(extra, list) else ())]
    declared = [c for c in declared if c not in ("", None)]
    if not norm_colour(slot_colour) or not declared:
        return False
    return all(
        isinstance(c, str)
        and norm_colour(c)
        and delta_e(slot_colour, c) > DELTA_E_NEAR
        for c in declared
    )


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


def match(view, device, devices, source, *, annotate=True):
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
            elif _colour_far(slot.get("color"), row):
                problem = "colour"
            else:
                if annotate:
                    slot["spool"] = _public(sid, row)
                accepted[(box["id"], slot["id"])] = (sid, row)
                continue
            if annotate:
                slot["spool_state"] = problem
    summary["unplaced"] = sum(len(found) for found in places.values())
    return summary, accepted


def read_profiles(storage, started, *, cached_only=False):
    """Read the current session's profiles, or return PROFILES_PENDING on a cache miss in the UI."""
    global _profiles_cache
    root = _mesh.data_root(str(storage)) if storage else ""
    if not root or started is None:
        return None
    path = os.path.join(root, *PROFILES_FILE)
    try:
        info = os.stat(path)
        if info.st_size > PROFILES_MAX:
            return None
    except OSError:
        return None
    stamp = (
        path, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size
    )
    cached_stamp, doc = _profiles_cache
    if cached_stamp != stamp:
        if cached_only:
            return PROFILES_PENDING
        try:
            with open(path, "rb") as stream:
                doc = json.loads(stream.read(PROFILES_MAX + 1))
        except OSError:
            return None
        except (ValueError, RecursionError):
            doc = None
        _profiles_cache = (stamp, doc)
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
    """The one preset an entry names for exactly "<model> <nozzle>", else "".

    Spooler labels a printer by its model alone when it knows one preset of that model; that label, the
    preset name and "ids" carry no nozzle size, so a model-only label never counts (as in Flashforge
    Control's tray_ids)."""
    if not isinstance(entry, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in entry.items()
    ):
        return ""
    model, nozzle = location_key(model), location_key(nozzle)
    if not model or not nozzle:
        return ""
    want = f"{model} {nozzle}"
    found = {v for k, v in entry.items() if v and location_key(k) == want}
    return found.pop() if len(found) == 1 else ""


def tray_preset(profiles, sid, row, context):
    """Return the unique map candidate. The agent checks the installed ID on the UI thread."""
    if not profiles or not context:
        return None
    model, nozzle, _, root = context
    filament = row.get("filament_id")
    if type(filament) is not int or filament <= 0:
        return None
    spools = profiles.get("spools", {})
    if not isinstance(spools, dict):
        return None
    # In per-spool mode the filament table can name a different spool's preset.
    entry = spools.get(str(sid)) if spools else profiles["filaments"].get(str(filament))
    name = _label_lookup(entry, model, nozzle)
    value = profiles["ids"].get(name) if name.startswith(PRESET_PREFIX) else None
    if not isinstance(value, str) or not PRESET_ID.fullmatch(value):
        return None
    if spools:
        # Spooler v0.48.5's spooler_filament_id binds the ID to the filament, root and spool.
        key = f"{filament}|{root}|{sid}".encode()
        if value != "SPL" + hashlib.sha256(key).hexdigest()[:10].upper():
            return None
    return name, value
