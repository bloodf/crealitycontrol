import io
import json
import threading
import unittest
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from crealitycontrol.protocol import UPLOAD_BLOCK, UPLOAD_LIMIT, Fault, Printer


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.device = SimpleNamespace(
            host="127.0.0.1", port=7125, protocol="moonraker", api_key="test-key"
        )
        self.name = "part-0383d70f.gcode"
        self.content = b"G90\n" * (UPLOAD_BLOCK // 4 + 1)
        self.receipt = {
            "item": {"root": "gcodes", "path": self.name, "size": len(self.content)},
            "action": "create_file",
            "print_started": False,
            "print_queued": False,
        }

    def upload(
        self, *, stream=None, size=None, name=None, cancelled=None, progress=None
    ):
        return Printer().upload(
            self.device,
            self.name if name is None else name,
            io.BytesIO(self.content) if stream is None else stream,
            len(self.content) if size is None else size,
            cancelled or (lambda: False),
            progress or (lambda _: None),
        )

    def test_fixed_route_streams_exact_transfer_only_form(self):
        seen = []
        receipt = json.dumps(self.receipt).encode("ascii")

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                content_type = self.headers["Content-Type"]
                body = self.rfile.read(int(self.headers["Content-Length"]))
                message = BytesParser(policy=policy.default).parsebytes(
                    ("Content-Type: " + content_type + "\r\n\r\n").encode("ascii")
                    + body
                )
                seen.append(
                    (
                        self.path,
                        self.headers.get("X-Api-Key"),
                        list(message.iter_parts()),
                    )
                )
                self.send_response(201)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(receipt)))
                self.end_headers()
                self.wfile.write(receipt)

        content = io.BytesIO(self.content + b"do not read this tail")
        progress = []
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            self.device.port = server.server_port
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                self.assertIs(
                    self.upload(stream=content, progress=progress.append), True
                )
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(content.tell(), len(self.content))
        self.assertEqual(progress, [UPLOAD_BLOCK, len(self.content)])
        [(path, key, parts)] = seen
        self.assertEqual((path, key), ("/server/files/upload", "test-key"))
        fields = {
            part.get_param("name", header="content-disposition"): part for part in parts
        }
        self.assertEqual(set(fields), {"root", "file", "print", "checksum"})
        self.assertEqual(fields["root"].get_payload(decode=True), b"gcodes")
        self.assertEqual(fields["print"].get_payload(decode=True), b"false")
        self.assertEqual(fields["file"].get_filename(), self.name)
        self.assertEqual(fields["file"].get_payload(decode=True), self.content)
        self.assertEqual(
            fields["checksum"].get_payload(decode=True),
            sha256(self.content).hexdigest().encode(),
        )

    def test_invalid_input_and_pre_cancel_make_no_connection(self):
        with patch("crealitycontrol.protocol.HTTPConnection") as connection:
            for name in (
                "../part.gcode",
                'bad".gcode',
                "part.GCODE",
                "a" * 89 + ".gcode",
            ):
                with (
                    self.subTest(name=name),
                    self.assertRaisesRegex(Fault, "^invalid_file$"),
                ):
                    self.upload(name=name)
            for size in (0, True, UPLOAD_LIMIT + 1):
                with (
                    self.subTest(size=size),
                    self.assertRaisesRegex(Fault, "^invalid_file$"),
                ):
                    self.upload(size=size)
            with self.assertRaisesRegex(Fault, "^upload_cancelled$"):
                self.upload(cancelled=lambda: True)
            self.device.protocol = "native"
            with self.assertRaisesRegex(Fault, "^unsupported$"):
                self.upload()
            connection.assert_not_called()

    def test_cancel_and_short_source_leave_form_incomplete(self):
        with patch("crealitycontrol.protocol.HTTPConnection") as factory:
            connection = factory.return_value
            reported = []
            with self.assertRaisesRegex(Fault, "^upload_cancelled$"):
                self.upload(cancelled=lambda: bool(reported), progress=reported.append)
            self.assertEqual(reported, [UPLOAD_BLOCK])
            connection.send.assert_called_once_with(self.content[:UPLOAD_BLOCK])
            connection.getresponse.assert_not_called()
            connection.close.assert_called_once()
            connection.reset_mock()
            with self.assertRaisesRegex(Fault, "^upload_source$"):
                self.upload(stream=io.BytesIO(b"x"))
            connection.send.assert_called_once_with(b"x")
            connection.getresponse.assert_not_called()
            connection.close.assert_called_once()

    def test_requires_literal_false_flags_and_matching_item_without_retry(self):
        invalid_receipts = [
            {**self.receipt, "print_started": True},
            {**self.receipt, "print_queued": 0},
            {
                key: value
                for key, value in self.receipt.items()
                if key != "print_queued"
            },
            {**self.receipt, "action": "modify_file"},
            {**self.receipt, "item": {**self.receipt["item"], "root": "config"}},
            {**self.receipt, "item": {**self.receipt["item"], "path": "other.gcode"}},
            {
                **self.receipt,
                "item": {**self.receipt["item"], "size": len(self.content) + 1},
            },
        ]
        for receipt in invalid_receipts:
            with (
                self.subTest(receipt=receipt),
                patch("crealitycontrol.protocol.HTTPConnection") as factory,
            ):
                connection = factory.return_value
                response = connection.getresponse.return_value.__enter__.return_value
                response.status = 201
                response.headers.get_content_type.return_value = "application/json"
                response.read.return_value = json.dumps(receipt).encode()
                with self.assertRaisesRegex(Fault, "^upload_unknown$"):
                    self.upload()
                factory.assert_called_once()
                connection.putrequest.assert_called_once()
                connection.close.assert_called_once()

    def test_redirect_and_response_loss_do_not_retry(self):
        with patch("crealitycontrol.protocol.HTTPConnection") as factory:
            connection = factory.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 307
            with self.assertRaisesRegex(Fault, "^upload_unknown$"):
                self.upload()
            response.read.assert_not_called()
            connection.putrequest.assert_called_once()
            connection.reset_mock()
            connection.getresponse.side_effect = TimeoutError()
            with self.assertRaisesRegex(Fault, "^upload_unknown$"):
                self.upload()
            connection.putrequest.assert_called_once()
            connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
