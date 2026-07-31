from __future__ import annotations

import json
import socket
import threading
import unittest
from unittest import mock

from src import fmc003_forwarder as forwarder


FAKE_IMEI = "123456789012345"


def imei_frame(imei: str = FAKE_IMEI) -> bytes:
    encoded = imei.encode("ascii")
    return len(encoded).to_bytes(2, "big") + encoded


class ForwarderUnitTests(unittest.TestCase):
    def test_validate_imei_accepts_reasonable_numeric_value(self) -> None:
        self.assertTrue(forwarder.validate_imei("1234567890"))
        self.assertTrue(forwarder.validate_imei("12345678901234567890"))

    def test_validate_imei_rejects_invalid_values(self) -> None:
        self.assertFalse(forwarder.validate_imei("123"))
        self.assertFalse(forwarder.validate_imei("123456789012345678901"))
        self.assertFalse(forwarder.validate_imei("12345abc9012345"))

    def test_decode_imei_frame_returns_extra_bytes(self) -> None:
        imei, remaining = forwarder.decode_imei_frame(imei_frame() + b'{"state":{}}')
        self.assertEqual(imei, FAKE_IMEI)
        self.assertEqual(remaining, bytearray(b'{"state":{}}'))

    def test_read_imei_frame_handles_fragmented_frame(self) -> None:
        server_sock, client_sock = socket.socketpair()
        try:
            client_sock.sendall(imei_frame()[:1])
            client_sock.sendall(imei_frame()[1:7])
            client_sock.sendall(imei_frame()[7:] + b'{"state":{}}')
            imei, remaining = forwarder.read_imei_frame(server_sock, server_sock.recv(1))
        finally:
            server_sock.close()
            client_sock.close()

        self.assertEqual(imei, FAKE_IMEI)
        self.assertEqual(remaining, bytearray())

    def test_decode_imei_frame_rejects_malformed_length(self) -> None:
        with self.assertRaises(ValueError):
            forwarder.decode_imei_frame(b"\x00\x09" + b"123456789")

    def test_decode_imei_frame_rejects_incomplete_frame(self) -> None:
        with self.assertRaises(ValueError):
            forwarder.decode_imei_frame(b"\x00\x0f12345")

    def test_extracts_single_json_object(self) -> None:
        objects, remaining = forwarder.extract_json_objects(bytearray(b'{"state":{"reported":{"sp":0}}}'))
        self.assertEqual(objects, [b'{"state":{"reported":{"sp":0}}}'])
        self.assertEqual(remaining, bytearray())

    def test_extracts_concatenated_json_objects(self) -> None:
        objects, remaining = forwarder.extract_json_objects(bytearray(b'{"a":1}{"b":2}'))
        self.assertEqual(objects, [b'{"a":1}', b'{"b":2}'])
        self.assertEqual(remaining, bytearray())

    def test_keeps_partial_json_buffered(self) -> None:
        objects, remaining = forwarder.extract_json_objects(bytearray(b'{"a":{"b":'))
        self.assertEqual(objects, [])
        self.assertEqual(remaining, bytearray(b'{"a":{"b":'))

    def test_handles_braces_inside_strings(self) -> None:
        objects, remaining = forwarder.extract_json_objects(bytearray(b'{"msg":"value with { brace }"}{"ok":true}'))
        self.assertEqual(objects, [b'{"msg":"value with { brace }"}', b'{"ok":true}'])
        self.assertEqual(remaining, bytearray())

    def test_handles_escaped_quotes_inside_strings(self) -> None:
        objects, remaining = forwarder.extract_json_objects(bytearray(b'{"msg":"quoted \\" brace { text"}'))
        self.assertEqual(objects, [b'{"msg":"quoted \\" brace { text"}'])
        self.assertEqual(remaining, bytearray())

    def test_normalize_payload_inserts_missing_imei(self) -> None:
        payload = forwarder.normalize_payload(b'{"state":{"reported":{}}}', FAKE_IMEI)
        self.assertEqual(payload["imei"], FAKE_IMEI)

    def test_normalize_payload_preserves_existing_imei(self) -> None:
        payload = forwarder.normalize_payload(b'{"imei":"999999999999999","state":{}}', FAKE_IMEI)
        self.assertEqual(payload["imei"], "999999999999999")

    def test_normalize_payload_rejects_non_object_json(self) -> None:
        with self.assertRaises(ValueError):
            forwarder.normalize_payload(b'["not","an","object"]', FAKE_IMEI)

    def test_missing_target_host_fails_configuration(self) -> None:
        with mock.patch.object(forwarder, "TARGET_HOST", ""):
            with self.assertRaises(SystemExit):
                forwarder.validate_configuration()

    def test_record_ts_extraction_is_defensive(self) -> None:
        self.assertIsNone(forwarder.extract_record_ts({"state": None}))
        self.assertIsNone(forwarder.extract_record_ts({"state": {"reported": None}}))
        self.assertEqual(forwarder.extract_record_ts({"state": {"reported": {"ts": 1710000000000}}}), 1710000000000)

    def test_process_json_acks_after_forward_when_state_is_not_object(self) -> None:
        class HandlerStub:
            client_address = ("127.0.0.1", 12345)
            log = forwarder.FMC003RequestHandler.log

        handler = HandlerStub()
        with mock.patch.object(forwarder, "forward_payload", return_value=(17, 0, 1)):
            result = forwarder.FMC003RequestHandler.process_json(handler, b'{"state":null}', FAKE_IMEI)

        self.assertTrue(result)

    def test_handler_processes_multiple_records_on_one_connection(self) -> None:
        forwarded: list[dict[str, object]] = []

        def fake_forward(payload: dict[str, object]) -> tuple[int, int, int]:
            forwarded.append(payload)
            return len(forwarder.encode_payload(payload)), 0, 1

        server = forwarder.ThreadedTCPServer(("127.0.0.1", 0), forwarder.FMC003RequestHandler)
        thread = threading.Thread(target=server.handle_request, daemon=True)
        thread.start()

        first_payload = json.dumps({"state": {"reported": {"sp": 1}}}, separators=(",", ":")).encode()
        second_payload = json.dumps({"state": {"reported": {"sp": 2}}}, separators=(",", ":")).encode()

        try:
            with mock.patch.object(forwarder, "forward_payload", side_effect=fake_forward):
                with socket.create_connection(server.server_address, timeout=5) as client:
                    client.settimeout(5)
                    client.sendall(imei_frame() + first_payload + second_payload)
                    self.assertEqual(client.recv(1), forwarder.HANDSHAKE_ACK)
                    self.assertEqual(client.recv(4), forwarder.ONE_RECORD_ACK)
                    self.assertEqual(client.recv(4), forwarder.ONE_RECORD_ACK)
        finally:
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual([item["state"]["reported"]["sp"] for item in forwarded], [1, 2])
        self.assertEqual([item["imei"] for item in forwarded], [FAKE_IMEI, FAKE_IMEI])

    def test_handler_processes_fragmented_imei_handshake(self) -> None:
        forwarded: list[dict[str, object]] = []

        def fake_forward(payload: dict[str, object]) -> tuple[int, int, int]:
            forwarded.append(payload)
            return len(forwarder.encode_payload(payload)), 0, 1

        server = forwarder.ThreadedTCPServer(("127.0.0.1", 0), forwarder.FMC003RequestHandler)
        thread = threading.Thread(target=server.handle_request, daemon=True)
        thread.start()
        payload = json.dumps({"state": {"reported": {"sp": 3}}}, separators=(",", ":")).encode()
        frame = imei_frame()

        try:
            with mock.patch.object(forwarder, "forward_payload", side_effect=fake_forward):
                with socket.create_connection(server.server_address, timeout=5) as client:
                    client.settimeout(5)
                    client.sendall(frame[:1])
                    client.sendall(frame[1:5])
                    client.sendall(frame[5:])
                    self.assertEqual(client.recv(1), forwarder.HANDSHAKE_ACK)
                    client.sendall(payload)
                    self.assertEqual(client.recv(4), forwarder.ONE_RECORD_ACK)
        finally:
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual(forwarded[0]["imei"], FAKE_IMEI)


if __name__ == "__main__":
    unittest.main()
