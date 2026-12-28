"""Transfer one OrcaSlicer plate to Moonraker. Never start a print."""

import os
import re
import secrets
import stat
from contextlib import contextmanager, suppress
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .protocol import UPLOAD_LIMIT, Fault, Printer

PLATE = re.compile(r"Metadata/plate_([1-9][0-9]*)\.gcode")
CANCELLED = -18
FAILED = -5010
UNSUPPORTED = -7020


def model_root():
    # tempfile.gettempdir() can write a probe before registration has permissions.
    if os.name == "nt":
        base = next(
            (
                os.environ[k]
                for k in ("TMP", "TEMP", "USERPROFILE")
                if os.environ.get(k)
            ),
            r"C:\Windows\Temp",
        )
        root = Path(base)
    else:
        base = next(
            (
                os.environ[k]
                for k in ("TMPDIR", "TMP", "TEMP", "TEMPDIR")
                if os.environ.get(k)
            ),
            "/tmp",
        )
        root = Path(base) / f"orcaslicer_{os.getuid()}"
    return root / "orcaslicer_model"


def job_read_grants():
    root = model_root()
    if not root.is_absolute() or ".." in root.parts or "*" in str(root):
        return []
    # Allow the platform's temp directory alias, never a redirected job directory.
    if root.is_symlink() or (os.name != "nt" and root.parent.is_symlink()):
        return []
    return list(
        dict.fromkeys(p.as_posix().rstrip("/") + "/*" for p in (root.resolve(), root))
    )


def _job_path(filename):
    path = Path(filename)
    if (
        not path.is_absolute()
        or ".." in path.parts
        or path.suffix not in (".3mf", ".gcode")
    ):
        raise ValueError
    for grant in job_read_grants():
        root = Path(grant[:-2])
        if path.is_relative_to(root):
            parts = path.relative_to(root).parts
            # Model::get_backup_path and PartPlate::get_tmp_gcode_path.
            if (
                len(parts) == 4
                and parts[2] == "Metadata"
                and re.fullmatch(r"[0-9]{2}_[0-9]{2}_[0-9]{2}#[0-9]+#[0-9]+", parts[1])
                and re.fullmatch(r"\.[0-9]+\.[0-9]+\.(?:3mf|gcode)", parts[3])
                and path.resolve(strict=True) == root.resolve() / Path(*parts)
                and path.is_file()
            ):
                return path
    raise ValueError


def _member(archive, index):
    plates = {}
    for entry in archive.infolist():
        if not entry.filename.lower().endswith(".gcode"):
            continue
        match = PLATE.fullmatch(entry.filename)
        if (
            not match
            or entry.orig_filename != entry.filename
            or match[1] in plates
            or entry.flag_bits & 1
            or stat.S_ISLNK(entry.external_attr >> 16)
            or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
        ):
            raise ValueError
        plates[match[1]] = entry
    if index == 0 and len(plates) == 1:
        return next(iter(plates.values()))
    if str(index) not in plates:
        raise ValueError
    return plates[str(index)]


@contextmanager
def _source(params):
    index = params.plate_index
    if type(index) is not int or index < 0:
        raise ValueError
    path = _job_path(params.filename)
    with path.open("rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 2 * UPLOAD_LIMIT:
            raise ValueError
        if path.suffix == ".gcode":
            if index not in (0, 1) or info.st_size > UPLOAD_LIMIT:
                raise ValueError
            yield file, info.st_size
        else:
            with ZipFile(file) as archive:
                entry = _member(archive, index)
                if not 0 < entry.file_size <= UPLOAD_LIMIT:
                    raise ValueError
                with archive.open(entry) as stream:
                    yield stream, entry.file_size


def _remote_name(project):
    name = re.split(r"[/\\]", project)[-1]
    stem = re.sub(r"(?i)(?:\.gcode)?\.3mf$|\.gcode$", "", name)
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", stem).strip("-_")[:68] or "plate"
    return f"{stem}-{secrets.token_hex(8)}.gcode"


def send(device, params, update_fn, cancelled):
    """Use only Orca's explicit LAN Send path. Verification is handled by the agent."""
    if (
        device.protocol != "moonraker"
        or not device.send_enabled
        or params.project_name == "verify_job"
        or params.connection_type != "lan"
    ):
        return UNSUPPORTED

    def update(stage, code, message):
        if update_fn is not None:
            update_fn(stage, code, message)

    try:
        if cancelled():
            return CANCELLED
        update(0, 0, "")
        with _source(params) as (stream, size):
            if cancelled():
                return CANCELLED
            header = stream.read(min(8192, size))
            if b"\x00" in header or not re.match(
                rb"(?:\xef\xbb\xbf)?\s*(?:;|[GMT][0-9])", header
            ):
                raise ValueError
            stream.seek(0)
            previous = -1

            def progress(sent):
                nonlocal previous
                percent = min(99, sent * 100 // size)
                if percent > previous:
                    previous = percent
                    update(1, percent, f"{percent}%")

            confirmed = Printer().upload(
                device,
                _remote_name(params.project_name),
                stream,
                size,
                cancelled,
                progress,
            )
            if cancelled():
                return CANCELLED
            if confirmed is not True:
                raise Fault("upload_unknown")
        update(6, 100, "3")
        return 0
    except Exception as exc:  # noqa: BLE001 - never leak paths or printer data across the host callback.
        if isinstance(exc, Fault) and str(exc) == "upload_cancelled":
            return CANCELLED
        # The host may already have discarded the progress callback on disconnect.
        with suppress(Exception):
            update(7, FAILED, "")
        return FAILED
