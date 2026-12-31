"""Video signaling uses a simulated native device and never opens a real socket."""

import base64
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import patch

from crealitycontrol import PageBridge, camera
from crealitycontrol.control import Control, Device, Store
from crealitycontrol.protocol import TIMEOUT, Fault

HOST = "192.168.2.100"
LOCAL = "192.168.2.3"
OTHER = "192.168.2.4"
VIDEO = (
    "v=0\r\no=- 321 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\n"
    "m=video 9 UDP/TLS/RTP/SAVPF 96\r\nc=IN IP4 0.0.0.0\r\na=rtcp-mux\r\n"
)
OFFER = VIDEO + "a=recvonly\r\n"
ANSWER = VIDEO + "a=sendonly\r\n"


def candidate(address):
    return f"a=candidate:1 1 udp 1076302079 {address} 5000 typ host\r\n"


def body(sdp, kind="answer"):
    return json.dumps({"type": kind, "sdp": sdp, "ignored": "private"}).encode()


class CameraTest(unittest.TestCase):
    def setUp(self):
        self.device = Device.create(
            {"label": "Test", "host": HOST, "camera_port": 8080}
        )
        self.open = self.enterContext(patch("crealitycontrol.camera.HTTPConnection"))
        self.client = self.open.return_value
        self.client.sock.getsockname.return_value = (LOCAL, 5001)
        self.response = self.client.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.length = 0

    def test_sends_one_receive_only_offer_to_saved_printer_without_key(self):
        self.response.read.return_value = base64.encodebytes(
            body(ANSWER + candidate(HOST) + candidate(OTHER))
        )
        result = camera.exchange(
            replace(self.device, api_key="DoNotForward"),
            OFFER + candidate(LOCAL) + candidate("masked.local") + candidate(OTHER),
        )
        self.open.assert_called_once_with(HOST, 8000, timeout=TIMEOUT)
        self.client.request.assert_called_once()
        args, kwargs = self.client.request.call_args
        self.assertEqual(args, ("POST", "/call/webrtc_local"))
        self.assertEqual(
            kwargs["headers"], {"Content-Type": "plain/text", "Connection": "close"}
        )
        data = json.loads(base64.b64decode(kwargs["body"], validate=True))
        self.assertEqual(data["type"], "offer")
        self.assertIn(candidate(LOCAL), data["sdp"])
        self.assertIn(candidate("masked.local"), data["sdp"])
        self.assertNotIn(OTHER, data["sdp"])
        self.assertNotIn("DoNotForward", str(data))
        self.assertEqual(set(result), {"type", "sdp"})
        self.assertEqual(result["type"], "answer")
        self.assertIn(candidate(HOST), result["sdp"])
        self.assertNotIn(OTHER, result["sdp"])
        self.response.read.assert_called_once_with(camera.REPLY_LIMIT + 1)
        self.client.close.assert_called_once()

    def test_dtls_role_and_fingerprint_survive_in_both_directions(self):
        fingerprint = "a=fingerprint:sha-256 " + ":".join(["AB"] * 32)
        for offer, role in (
            (o, "a=setup:" + r) for o in (True, False) for r in ("active", "passive")
        ):
            base = OFFER if offer else ANSWER
            lines = (
                base + role + "\r\n" + fingerprint + "\r\n" + candidate(HOST)
            ).splitlines()
            with self.subTest(offer=offer, role=role):
                sdp = camera._lan_sdp(lines, HOST, offer=offer).splitlines()
                self.assertIn(role, sdp)
                self.assertIn(fingerprint, sdp)

    def test_json_response_and_normalized_connection_addresses(self):
        data = ANSWER.replace("0.0.0.0", OTHER) + f"a=rtcp:9 IN IP4 {OTHER}\r\n"
        self.response.read.return_value = body(data + candidate(HOST))
        self.assertNotIn(OTHER, camera.exchange(self.device, OFFER)["sdp"])

    def test_invalid_offers_or_moonraker_never_connect(self):
        for offer in (
            None,
            "",
            [],
            "\0",
            OFFER + "m=audio 9 RTP/AVP 0\r\n",
            OFFER + "a=sendrecv\r\n",
            ANSWER,
            OFFER * camera.SDP_LIMIT,
        ):
            with (
                self.subTest(offer=type(offer)),
                self.assertRaisesRegex(Fault, "liveInvalid"),
            ):
                camera.exchange(self.device, offer)
        with self.assertRaisesRegex(Fault, "unsupported"):
            camera.exchange(replace(self.device, protocol="moonraker"), OFFER)
        self.open.assert_not_called()

    def test_rejects_remote_candidates_redirects_and_malformed_answers(self):
        for value in (
            b"bad-response",
            b" " * (camera.REPLY_LIMIT + 1),
            b'{"sdp":42}',
            body(ANSWER + candidate(HOST), kind="offer"),
            body(
                ANSWER
                + candidate(HOST)
                + "m=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n"
            ),
            body(ANSWER + candidate("not-the-printer.local")),
            body(ANSWER + candidate(OTHER)),
            body(ANSWER + candidate("203.0.113.5")),
            body(ANSWER + candidate(HOST).replace("udp", "tcp")),
            body(ANSWER + candidate(HOST).replace("typ host", "typ relay")),
            body(ANSWER + candidate(HOST).replace("5000", "99999")),
        ):
            self.response.read.return_value = value
            with (
                self.subTest(value=value[:80]),
                self.assertRaisesRegex(Fault, "liveInvalid"),
            ):
                camera.exchange(self.device, OFFER)
        self.response.read.return_value = b""
        with self.assertRaisesRegex(Fault, "liveUnavailable"):
            camera.exchange(self.device, OFFER)
        self.response.status = 302
        self.client.request.reset_mock()
        with self.assertRaisesRegex(Fault, "liveUnavailable"):
            camera.exchange(self.device, OFFER)
        self.client.request.assert_called_once()

    def test_safe_network_errors_and_cleanup(self):
        for error, code in (
            (TimeoutError, "liveUnavailable"),
            (PermissionError, "permission"),
        ):
            self.client.connect.side_effect = error("private")
            self.client.close.reset_mock()
            with self.assertRaisesRegex(Fault, f"^{code}$"):
                camera.exchange(self.device, OFFER)
            self.client.close.assert_called_once()

    def test_pending_video_does_not_block_status_or_follow_a_new_target(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        control = Control(Store(Path(folder) / "printers.json"))
        other = control.handle(
            "save",
            {"revision": control.store.page_revision, "label": "Other", "host": OTHER},
        )["selected"]
        device = control.handle(
            "save",
            {"revision": control.store.page_revision, "label": "Test", "host": HOST},
        )["selected"]
        entered, release = Event(), Event()
        done = {n: Event() for n in range(1, 5)}
        replies = {}

        def wait(limit):
            entered.set()
            self.assertTrue(release.wait(3))
            return body(ANSWER + candidate(HOST))

        def post(reply):
            replies[reply["id"]] = reply
            done[reply["id"]].set()

        self.response.read.side_effect = wait
        bridge = PageBridge(post, control)
        self.enterContext(
            patch.object(control.printer, "sample", return_value={"state": "idle"})
        )
        for n, kind in enumerate(("live", "live", "status", "select"), start=1):
            try:
                bridge.receive(
                    {
                        "id": n,
                        "type": kind,
                        "args": {
                            "revision": control.store.page_revision,
                            "device": device if n != 4 else other,
                            "sdp": OFFER,
                            "host": OTHER,
                            "port": 8081,
                            "path": "/ignored",
                        },
                    }
                )
                self.assertTrue((entered if n == 1 else done[n]).wait(2))
            finally:
                if n == 4:
                    release.set()
        self.assertTrue(done[1].wait(2))
        self.assertEqual(replies[1]["error"], "target_changed")
        self.assertEqual(replies[2]["error"], "busy")
        self.assertEqual(replies[3]["result"]["state"], "idle")
        self.assertEqual(replies[4]["result"]["selected"], other)
        self.open.assert_called_once_with(HOST, 8000, timeout=TIMEOUT)
