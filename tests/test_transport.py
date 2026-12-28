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
from crealitycontrol.protocol import (
    FILE_LIMIT,
    MOONRAKER_QUERY,
    WS_GUID,
    Fault,
    Printer,
    moonraker_view,
    native_view,
)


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
    def test_native_timing_and_diagnostics_do_not_change_job_authority(self):
        raw = {
            "state": 1,
            "deviceState": 5,
            "printStartTime": 1540,
            "printFileName": "part.gcode",
            "printJobTime": "15",
            "printLeftTime": 180,
            "layer": 1.5,
            "TotalLayer": "18",
            "err": 42,
        }
        view = native_view(raw)
        self.assertEqual(view["state"], "printing")
        self.assertEqual(view["actions"], ["pause", "cancel"])
        self.assertEqual(view["job_id"], ("part.gcode", 1540))
        self.assertEqual(
            view["timing"],
            {
                "elapsed_seconds": 15,
                "remaining_seconds": 180,
                "current_layer": None,
                "total_layers": 18,
            },
        )
        self.assertEqual(view["diagnostics"]["error_code"], "42")
        self.assertEqual(
            native_view({"err": {"errcode": "99"}})["diagnostics"]["error_code"], "99"
        )

    def test_moonraker_timing_only_uses_reported_values(self):
        view = moonraker_view(
            {
                "eventtime": 150,
                "status": {
                    "print_stats": {
                        "filename": "part.gcode",
                        "state": "printing",
                        "total_duration": 10,
                        "message": "job\nmessage",
                        "info": {"current_layer": 2, "total_layer": 15},
                    },
                    "webhooks": {"state": "ready", "state_message": "Ready"},
                },
            }
        )
        self.assertEqual(view["job_id"], ("part.gcode", 140, 150, 10))
        self.assertEqual(
            view["timing"],
            {
                "elapsed_seconds": 10,
                "remaining_seconds": None,
                "current_layer": 2,
                "total_layers": 15,
            },
        )
        self.assertEqual(
            view["diagnostics"],
            {
                "state_message": "Ready",
                "job_message": "jobmessage",
                "error_code": "",
            },
        )

    def test_native_reads_file_list_without_sending_a_mutation(self):
        device = Device.create({"label": "Test", "host": "192.168.2.100"})
        replies = [
            {
                "retGcodeFileInfo2": [
                    {
                        "path": "/private/names/part.gcode",
                        "name": "part.gcode",
                        "size": 512,
                    },
                    {"name": "../hidden.gcode", "size": 7},
                    {"name": "unprepared.3mf", "size": 256},
                ],
            },
            {"retGcodeFileInfo": {"fileInfo": "/private:part.gcode:512::1700000000;"}},
        ]
        for reply in replies:
            with (
                self.subTest(reply=reply),
                patch("crealitycontrol.protocol.NativeSocket") as socket_factory,
            ):
                client = socket_factory.return_value.__enter__.return_value
                client.read_message.side_effect = [
                    b"ok",
                    b'{"state":1}',
                    json.dumps(reply),
                ]
                result = Printer().files(device)
                self.assertEqual(
                    result,
                    {
                        "files": [
                            {
                                "path": "part.gcode",
                                "size_bytes": 512,
                                "modified_at": None,
                            }
                        ],
                        "truncated": False,
                    },
                )
                self.assertEqual(client.send.call_count, 2)
                client.send.assert_called_with(
                    {"method": "get", "params": {"reqGcodeFile": 1}}
                )
                with self.assertRaisesRegex(Fault, "^unsupported$"):
                    Printer().file_metadata(device, "part.gcode")

    def test_native_info_collects_identity_from_status_pushes(self):
        device = Device.create({"label": "Test", "host": "192.168.2.100"})
        with patch("crealitycontrol.protocol.NativeSocket") as socket_factory:
            client = socket_factory.return_value.__enter__.return_value
            client.deadline = float("inf")
            client.read_message.side_effect = [
                b'{"state":0,"model":"K2 Pro"}',
                b'{"hostname":"printer","modelVersion":"1.2.3"}',
                TimeoutError(),
            ]
            self.assertEqual(
                Printer().info(device),
                {
                    "model": "K2 Pro",
                    "hostname": "printer",
                    "firmware_version": "1.2.3",
                    "state": "idle",
                    "state_message": "",
                },
            )

    def test_moonraker_reads_bounded_file_list_and_encoded_metadata(self):
        device = SimpleNamespace(protocol="moonraker", port=7125)
        part = "models/Part & #.gcode"
        reply = [
            {"path": "../hidden.gcode"},
            {"path": "/absolute.gcode"},
            {"path": "config.cfg"},
            {"path": part, "size": 512, "modified": 1700000000.5},
            {"path": part},
            *({"path": f"model-{i}.gcode"} for i in range(FILE_LIMIT)),
        ]
        with patch("crealitycontrol.protocol.http_request") as request:
            request.return_value = json.dumps({"result": reply})
            result = Printer().files(device)
            request.assert_called_once_with(
                device, 7125, "/server/files/list?root=gcodes"
            )
            self.assertTrue(result["truncated"])
            self.assertEqual(len(result["files"]), FILE_LIMIT)
            self.assertEqual(
                result["files"][0],
                {
                    "path": part,
                    "size_bytes": 512,
                    "modified_at": 1700000000.5,
                },
            )
            request.reset_mock()
            for path in (
                "../part.gcode",
                "models/./part.gcode",
                "x\\y.gcode",
                "x\ny.gcode",
            ):
                with (
                    self.subTest(path=path),
                    self.assertRaisesRegex(Fault, "^invalid_file$"),
                ):
                    Printer().file_metadata(device, path)
            request.assert_not_called()
            request.return_value = json.dumps(
                {
                    "result": {
                        "filename": part,
                        "estimated_time": 90,
                        "filament_total": 515.5,
                        "slicer": "OrcaSlicer",
                        "thumbnails": [{"relative_path": "secret"}],
                    }
                }
            )
            metadata = Printer().file_metadata(device, part)
            request.assert_called_once_with(
                device,
                7125,
                "/server/files/metadata?filename=models%2FPart+%26+%23.gcode",
            )
            self.assertEqual(
                metadata,
                {
                    "path": part,
                    "size_bytes": None,
                    "modified_at": None,
                    "estimated_seconds": 90,
                    "total_layers": None,
                    "filament_mm": 515.5,
                    "slicer": "OrcaSlicer",
                },
            )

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
