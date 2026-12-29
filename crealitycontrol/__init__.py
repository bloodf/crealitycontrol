"""Creality Control OrcaSlicer entry point."""

from pathlib import Path
from pkgutil import get_data
from threading import Lock, Thread

from . import agent, project, spools
from .control import Control, Device, Store
from .protocol import Fault

try:
    import orca
except ModuleNotFoundError as exc:
    if exc.name != "orca":
        raise
    orca = None

VERSION = "0.1.1"
CONFIG_FILE = "printers.json"


def installed_storage():
    """Orca's registration callback has no plugin.storage() context."""
    parts = Path(__file__).parts
    if "__whl_extracted__" not in parts:
        return None
    root = parts[: parts.index("__whl_extracted__")]
    if "orca_plugins" not in root:
        return None
    top = len(root) - 1 - root[::-1].index("orca_plugins")
    rel = root[top + 1 :]
    if len(rel) == 1:
        rel = (Path(rel[0]).stem,)
    elif len(rel) != 3 or rel[0] != "_subscribed":
        return None
    return Path(*root[: top + 1], "plugin_data", *rel, CONFIG_FILE)


def stored_permissions():
    try:
        devices = Store(installed_storage()).devices.values()
    except Fault:
        devices = ()
    permissions = {
        "threading": True,
        "network": sorted({"http://" + d.host for d in devices}),
    }
    if agent.CrealityAgent is not None and any(d.send_enabled for d in devices):
        from .transfer import job_read_grants

        grants = job_read_grants()
        if grants:
            permissions["fs_read"] = grants
    return permissions


class PageBridge:
    """The same request/reply transport as the sibling OrcaSlicer plugins."""

    def __init__(self, post, control):
        self.post = post
        self.control = control
        self.busy = Lock()
        self.read_locks = {"history": Lock(), "live": Lock()}

    def close(self):
        self.control.closed.set()

    def spooler_view(self, result, args):
        """Spooler's spools at this view's CFS positions, read from memory for the printer still selected."""
        devices = self.control.store.devices
        device = devices.get(args.get("device"))
        if device is None or device.id != self.control.store.selected:
            return {"state": "target"}
        try:
            summary, _ = spools.match(result, device, devices, spools.read_source())
        except Exception:  # noqa: BLE001 - another plugin's data must never break status.
            for box in result.get("boxes", []):
                for slot in box["slots"]:
                    slot.pop("spool", None)
                    slot.pop("spool_state", None)
            return {"state": "invalid"}
        return summary

    def receive(self, message):
        if self.control.closed.is_set() or not isinstance(message, dict):
            return
        id = message.get("id")
        kind = message.get("type")
        args = message.get("args", {})
        if (
            type(id) is not int
            or not 0 < id < 2**53
            or not isinstance(kind, str)
            or not isinstance(args, dict)
        ):
            return

        def reply(**values):
            if not self.control.closed.is_set():
                self.post({"type": "reply", "id": id, **values})

        if kind in ("select", "remove", "save", "controls", "send_settings", "dismiss"):
            self.control.revoked.set()
            self.control.confirmation = None
        operation_lock = self.read_locks.get(kind, self.busy)
        if not operation_lock.acquire(blocking=False):
            reply(error="busy")
            return

        if kind in ("project", "sync_status"):
            try:
                device = self.control._selected(args)
                if kind == "sync_status":
                    result = agent.sync_status(device, self.control.store.devices)
                else:
                    result = project.read(getattr(orca, "host", None))
            except Fault as exc:
                reply(error=str(exc))
            else:
                reply(result=result)
            finally:
                operation_lock.release()
            return
        if kind == "prepare":
            self.control.revoked.clear()

        def run():
            try:
                result = (
                    self.control.read_extra(read_device, kind, args)
                    if read_device is not None
                    else self.control.handle(kind, args)
                )
                if kind == "status":
                    for box in result.get("boxes", []):
                        for slot in box["slots"]:
                            slot["profile"] = agent.material_profile(slot)
                    result["spooler"] = self.spooler_view(result, args)
                elif kind in ("config", "save", "remove"):
                    spools.publish(self.control.store.devices)
            except Fault as exc:
                if str(exc) == "config_changed":
                    spools.publish(self.control.store.devices)
                values = {"error": str(exc)}
            except PermissionError:
                values = {"error": "permission"}
            except Exception:  # noqa: BLE001 - the page must receive a safe reply even on a host error.
                values = {"error": "command_unknown" if kind == "run" else "unexpected"}
            else:
                values = {"result": result}
            finally:
                operation_lock.release()
            reply(**values)

        try:
            read_device = (
                self.control._selected(args) if kind in self.read_locks else None
            )
            if read_device is not None and args.get("retry") is True:
                read_device.ask_access()
            if kind == "save" or (
                kind in ("status", "camera", "prepare", "files", "metadata", "info")
                and args.get("retry") is True
            ):
                if kind == "save":
                    # Refresh before the host prompt. Store.save still checks under lock.
                    current = self.control.handle("config", {})
                    if args.get("revision") != current["revision"]:
                        spools.publish(self.control.store.devices)
                        raise Fault("config_changed")
                    prior = self.control._device(args) if args.get("device") else None
                    device = Device.create(args, prior)
                else:
                    device = self.control._selected(args)
                device.ask_access()
            Thread(target=run, name="crealitycontrol-request", daemon=True).start()
        except (Fault, PermissionError, OSError, RuntimeError) as exc:
            operation_lock.release()
            reply(error=str(exc) if isinstance(exc, Fault) else "permission")


if orca is not None:

    class CrealityPage(orca.pages.PagesPluginCapabilityBase):
        def get_name(self):
            return "Creality Control"

        def get_icon(self):
            return str(Path(__file__).with_name("icon.png"))

        def get_default_config(self):
            return {}

        def get_ui(self):
            page = get_data(__package__, "app.html")
            # Whitelist before embedding anything issued by host. This attribute contains no printer data.
            try:
                language = (orca.host.app_info() or {}).get("language", "")
            except (AttributeError, OSError, RuntimeError, ValueError, TypeError):
                language = ""
            locale = (
                "pt-BR"
                if isinstance(language, str) and language.lower().startswith("pt")
                else "en"
            )
            return page.decode("utf-8").replace('lang="en"', 'lang="' + locale + '"', 1)

        def on_load(self):
            self.bridge = None
            self.joined = False
            try:
                directory = orca.host.plugin.storage()
            except (AttributeError, OSError, RuntimeError, ValueError, TypeError):
                directory = ""
            path = Path(directory) / CONFIG_FILE if directory else None
            try:
                self.bridge = PageBridge(self.post_message, Control(Store(path)))
            except Fault:
                return
            self.joined = spools.join(VERSION, self.bridge.control.store.devices)

        def on_unload(self):
            if getattr(self, "bridge", None):
                self.bridge.close()
            if getattr(self, "joined", False):
                self.joined = False
                spools.leave()

        def on_message(self, data):
            bridge = getattr(self, "bridge", None)
            if bridge:
                bridge.receive(data)
            elif isinstance(data, dict) and type(data.get("id")) is int:
                self.post_message(
                    {"type": "reply", "id": data["id"], "error": "storage"}
                )

    @orca.plugin
    class CrealityControl(orca.base):
        def register_capabilities(self):
            agent.SEND_REGISTERED = False
            permissions = stored_permissions()
            orca.request_permissions(**permissions)
            agent.SEND_REGISTERED = "fs_read" in permissions
            orca.register_capability(CrealityPage)
            if agent.CrealityAgent is not None:
                orca.register_capability(agent.CrealityAgent)
