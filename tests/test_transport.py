import base64
import json
import re
import threading
import unittest
from hashlib import sha1
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from crealitycontrol.control import Device
from crealitycontrol.protocol import MOONRAKER_QUERY, WS_GUID, Fault, Printer


class RecordingSocket:
    def __init__(self, *, redirect=False, fragmented=False):
        self.redirect = redirect
        self.fragmented = fragmented
        self.closed = False
        self.incoming = b""
        self.messages = []

    def settimeout(self, value):
        pass

    def close(self):
        self.closed = True

    def recv(self, _):
        if not self.incoming:
            raise TimeoutError()
        part, self.incoming = self.incoming[:64], self.incoming[64:]
        return part

    def sendall(self, data):
        if data.startswith(b"GET"):
            key = re.search(rb"Sec-WebSocket-Key: ([^\r\n]+)", data)[1]
            accept = base64.b64encode(
                sha1(key + WS_GUID, usedforsecurity=False).digest()
            )
            if self.redirect:
                self.incoming = (
                    b"HTTP/1.1 302 Found\r\nLocation: http://example.test/\r\n\r\n"
                )
                return
            self.incoming = (
                b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                b"Connection: keep-alive, Upgrade\r\nSec-WebSocket-Accept: "
                + accept
                + b"\r\n\r\n"
            )
            status = b'{"state":1,"printStartTime":1540,"printFileName":"part.gcode"}'
            if self.fragmented:
                self.incoming += (
                    bytes((1, 20))
                    + status[:20]
                    + b"\x89\x01?"
                    + bytes((0x80, len(status) - 20))
                    + status[20:]
                )
            else:
                self.incoming += bytes((0x81, len(status))) + status
            return
        n = data[1] & 0x7F
        assert data[1] & 0x80 and n < 126
        mask = data[2:6]
        body = bytes(value ^ mask[i % 4] for i, value in enumerate(data[6:]))
        assert len(body) == n
        self.messages.append(json.loads(body) if data[0] == 0x81 else (data[0], body))


class TransportTests(unittest.TestCase):
    def test_native_receives_fragmented_status_and_sends_one_masked_command(self):
        device = Device.create({"label": "Test", "host": "192.168.2.100"})
        sock = RecordingSocket(fragmented=True)
        approvals = []
        with patch(
            "crealitycontrol.protocol.socket.create_connection", return_value=sock
        ) as connect:
            Printer().sample(
                device, lambda view: approvals.append(view["job_id"]), "pause"
            )
        connect.assert_called_once_with((device.host, 9999), 4)
        self.assertEqual(approvals, [("part.gcode", 1540)])
        self.assertEqual(sock.messages[0]["ModeCode"], "heart_beat")
        self.assertEqual(sock.messages[1], {"method": "get", "params": {"boxsInfo": 1}})
        self.assertEqual(
            sock.messages[2:], [(0x8A, b"?"), {"method": "set", "params": {"pause": 1}}]
        )
        self.assertTrue(sock.closed)

    def test_native_upgrade_never_redirects(self):
        device = Device.create({"label": "Test", "host": "192.168.2.100"})
        sock = RecordingSocket(redirect=True)
        with (
            patch(
                "crealitycontrol.protocol.socket.create_connection", return_value=sock
            ) as connect,
            self.assertRaisesRegex(Fault, "incompatible"),
        ):
            Printer().sample(device)
        connect.assert_called_once()
        self.assertEqual(sock.messages, [])
        self.assertTrue(sock.closed)

    def test_moonraker_fixed_routes_and_camera_does_not_receive_key(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send(self, body, media):
                self.send_response(200)
                self.send_header("Content-Type", media)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                seen.append(("GET", self.path, self.headers.get("X-Api-Key")))
                if self.path == "/webcam/?action=snapshot":
                    self.send(b"\xff\xd8\xff\xe0\xff\xd9", "image/jpeg")
                else:
                    self.send(
                        b'{"result":{"eventtime":150,"status":{"print_stats":{"filename":"part.gcode","state":"printing","total_duration":10}}}}',
                        "application/json",
                    )

            def do_POST(self):
                seen.append(("POST", self.path, self.headers.get("X-Api-Key")))
                self.send(b'{"result":"ok"}', "application/json")

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            device = SimpleNamespace(
                host="127.0.0.1",
                protocol="moonraker",
                api_key="fake-key",
                port=server.server_port,
                camera_port=server.server_port,
            )
            try:
                approvals = []
                Printer().sample(
                    device, lambda view: approvals.append(view["job_id"]), "cancel"
                )
                self.assertEqual(approvals, [("part.gcode", 140, 150, 10)])
                self.assertTrue(Printer().camera(device))
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(
            seen,
            [
                ("GET", MOONRAKER_QUERY, "fake-key"),
                ("POST", "/printer/print/cancel", "fake-key"),
                ("GET", "/webcam/?action=snapshot", None),
            ],
        )


if __name__ == "__main__":
    unittest.main()
