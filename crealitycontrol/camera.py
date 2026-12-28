"""One user-initiated, video-only exchange with a saved native LAN printer."""

import base64
import json
import re
from http.client import HTTPConnection, HTTPException
from threading import Timer

from .protocol import TIMEOUT, Fault, abort

SDP_LIMIT = 32 * 1024
REPLY_LIMIT = 64 * 1024


def _video_lines(sdp, *, offer):
    if (
        not isinstance(sdp, str)
        or not 0 < len(sdp) <= SDP_LIMIT
        or not re.fullmatch(r"[\x20-\x7e\r\n]+", sdp)
    ):
        raise Fault("liveInvalid")
    lines = sdp.splitlines()
    media = [line for line in lines if line.startswith("m=")]
    if (
        lines[0] != "v=0"
        or len(media) != 1
        or not media[0].startswith("m=video ")
        or not all(re.match("[a-z]=", line) for line in lines)
        or "a=rtcp-mux" not in lines
    ):
        raise Fault("liveInvalid")
    if offer and (
        "a=recvonly" not in lines
        or any(line in ("a=sendonly", "a=sendrecv", "a=inactive") for line in lines)
    ):
        raise Fault("liveInvalid")
    return lines


def _lan_sdp(lines, address, *, offer):
    # Keep only direct UDP media. Never resolve a printer-supplied name or
    # send candidates for the computer's other network interfaces.
    output = []
    candidates = 0
    for line in lines:
        lower = line.lower()
        if lower.startswith("a=candidate:"):
            parts = line.split()
            if (
                len(parts) < 8
                or not re.fullmatch(r"a=candidate:[a-zA-Z0-9+/]{1,32}", parts[0])
                or parts[1] != "1"
                or parts[2].lower() != "udp"
                or not re.fullmatch("[0-9]{1,10}", parts[3])
                or not re.fullmatch("[0-9]{1,5}", parts[5])
                or not 1 <= int(parts[5]) <= 65535
                or parts[6:8] != ["typ", "host"]
            ):
                continue
            # Preserve the browser's own mDNS privacy masking on the offer.
            if parts[4] != address and not (
                offer and re.fullmatch(r"[A-Za-z0-9-]{1,63}\.local", parts[4])
            ):
                continue
            line = " ".join(parts[:8])
            candidates += 1
        elif lower.startswith("c="):
            line = "c=IN IP4 0.0.0.0"
        elif lower.startswith(("a=rtcp:", "a=remote-candidates:")):
            continue
        elif lower.startswith("o="):
            fields = line.split()
            if len(fields) != 6:
                raise Fault("liveInvalid")
            line = " ".join(fields[:3]) + " IN IP4 0.0.0.0"
        output.append(line)
    if not offer and not candidates:
        raise Fault("liveInvalid")
    return "\r\n".join(output) + "\r\n"


def exchange(device, offer):
    if device.protocol != "native":
        raise Fault("unsupported")
    lines = _video_lines(offer, offer=True)
    connection = HTTPConnection(device.host, 8000, timeout=TIMEOUT)
    try:
        connection.connect()
        local = connection.sock.getsockname()[0]
        payload = {"type": "offer", "sdp": _lan_sdp(lines, local, offer=True)}
        timer = Timer(TIMEOUT, abort, (connection.sock,))
        timer.daemon = True
        timer.start()
        try:
            # Creality firmware expects the literal plain/text MIME type.
            connection.request(
                "POST",
                "/call/webrtc_local",
                body=base64.b64encode(json.dumps(payload).encode("ascii")),
                headers={"Content-Type": "plain/text", "Connection": "close"},
            )
            with connection.getresponse() as reply:
                if reply.status != 200:
                    raise Fault("liveUnavailable")
                raw = reply.read(REPLY_LIMIT + 1)
                if len(raw) > REPLY_LIMIT or reply.length not in (0, None):
                    raise Fault("liveInvalid")
        finally:
            timer.cancel()
    except PermissionError as exc:
        raise Fault("permission") from exc
    except (HTTPException, OSError) as exc:
        raise Fault("liveUnavailable") from exc
    finally:
        connection.close()

    raw = raw.strip()
    if not raw:
        raise Fault("liveUnavailable")
    try:
        if not raw.startswith(b"{"):
            raw = base64.b64decode(b"".join(raw.splitlines()), validate=True)
        answer = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise Fault("liveInvalid") from exc
    if not isinstance(answer, dict) or answer.get("type") != "answer":
        raise Fault("liveInvalid")
    lines = _video_lines(answer.get("sdp"), offer=False)
    return {"type": "answer", "sdp": _lan_sdp(lines, device.host, offer=False)}
