#!/usr/bin/env python3
"""Teltonika FMC003 TCP Codec JSON ACK forwarder.

This implementation is based on a verified AWS deployment. It accepts the
Teltonika IMEI TCP handshake, acknowledges it, extracts one or more Codec JSON
objects from the session, and forwards only clean JSON to a target TCP endpoint.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import socket
import socketserver
import threading
import time
from datetime import datetime, timezone
from typing import Any


LISTEN_HOST = os.getenv("LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.getenv("LISTEN_PORT", "10560"))
TARGET_HOST = os.getenv("TARGET_HOST", "")
TARGET_PORT = int(os.getenv("TARGET_PORT", "10560"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

HANDSHAKE_ACK = b"\x01"
ONE_RECORD_ACK = b"\x00\x00\x00\x01"
MAX_IMEI_LENGTH = 20
MIN_IMEI_LENGTH = 10
MAX_BUFFER_BYTES = 1024 * 1024
READ_SIZE = 65535
SOCKET_TIMEOUT_SECONDS = 60
TARGET_TIMEOUT_SECONDS = 15

shutdown_event = threading.Event()


def configure_logging() -> None:
    logging.Formatter.converter = time.gmtime
    logging.basicConfig(
        level=getattr(logging, LOG_LEVEL, logging.INFO),
        format="%(asctime)sZ %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )


def utc_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def mask_imei(imei: str) -> str:
    if len(imei) <= 4:
        return "*" * len(imei)
    return "*" * (len(imei) - 4) + imei[-4:]


def validate_imei(imei: str) -> bool:
    return imei.isdigit() and MIN_IMEI_LENGTH <= len(imei) <= MAX_IMEI_LENGTH


def decode_imei_frame(data: bytes) -> tuple[str, bytearray]:
    if len(data) < 2:
        raise ValueError("IMEI frame shorter than 2-byte length")

    imei_len = int.from_bytes(data[:2], "big")
    if imei_len < MIN_IMEI_LENGTH or imei_len > MAX_IMEI_LENGTH:
        raise ValueError(f"invalid IMEI length {imei_len}")

    if len(data) < 2 + imei_len:
        raise ValueError(f"incomplete IMEI frame expected={imei_len} available={len(data) - 2}")

    imei = data[2 : 2 + imei_len].decode("ascii", errors="strict")
    if not validate_imei(imei):
        raise ValueError("invalid IMEI value")

    return imei, bytearray(data[2 + imei_len :])


def read_imei_frame(sock: socket.socket, initial: bytes) -> tuple[str, bytearray]:
    buffer = bytearray(initial)

    while len(buffer) < 2:
        chunk = sock.recv(2 - len(buffer))
        if not chunk:
            raise ConnectionError("connection closed while reading IMEI length")
        buffer.extend(chunk)

    imei_len = int.from_bytes(buffer[:2], "big")
    if imei_len < MIN_IMEI_LENGTH or imei_len > MAX_IMEI_LENGTH:
        raise ValueError(f"invalid IMEI length {imei_len}")

    required = 2 + imei_len
    while len(buffer) < required:
        chunk = sock.recv(required - len(buffer))
        if not chunk:
            raise ConnectionError("connection closed while reading IMEI")
        buffer.extend(chunk)

    return decode_imei_frame(bytes(buffer))


def extract_json_objects(buffer: bytearray) -> tuple[list[bytes], bytearray]:
    """Extract complete JSON objects and leave any partial object buffered.

    FMC003 Codec JSON can arrive fragmented or as multiple concatenated JSON
    objects. This parser tracks brace depth while respecting quoted strings.
    """
    objects: list[bytes] = []
    start: int | None = None
    depth = 0
    in_string = False
    escaped = False

    for index, byte in enumerate(buffer):
        char = chr(byte)
        if start is None:
            if char.isspace():
                continue
            if char != "{":
                raise ValueError(f"unexpected byte before JSON at offset {index}: 0x{byte:02x}")
            start = index
            depth = 1
            in_string = False
            escaped = False
            continue

        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                objects.append(bytes(buffer[start : index + 1]))
                start = None

    if start is None:
        return objects, bytearray()
    return objects, bytearray(buffer[start:])


def normalize_payload(raw_json: bytes, imei: str) -> dict[str, Any]:
    payload = json.loads(raw_json.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("top-level JSON value must be an object")
    payload.setdefault("imei", imei)
    return payload


def encode_payload(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def extract_record_ts(payload: dict[str, Any]) -> Any:
    state = payload.get("state")
    if not isinstance(state, dict):
        return None
    reported = state.get("reported")
    if not isinstance(reported, dict):
        return None
    return reported.get("ts")


def forward_payload(payload: dict[str, Any]) -> tuple[int, int, int]:
    if not TARGET_HOST:
        raise RuntimeError("TARGET_HOST environment variable is required")

    encoded = encode_payload(payload)
    started = utc_ms()
    with socket.create_connection((TARGET_HOST, TARGET_PORT), timeout=TARGET_TIMEOUT_SECONDS) as target:
        target.sendall(encoded)
    return len(encoded), 0, utc_ms() - started


class FMC003RequestHandler(socketserver.BaseRequestHandler):
    request: socket.socket

    def log(self, level: int, message: str, **fields: Any) -> None:
        field_text = " ".join(f"{key}={value}" for key, value in fields.items())
        logging.log(level, "client=%s:%s %s %s", self.client_address[0], self.client_address[1], message, field_text)

    def handle(self) -> None:
        self.request.settimeout(SOCKET_TIMEOUT_SECONDS)
        imei = ""
        masked_imei = ""
        accepted_records = 0

        try:
            first = self.request.recv(READ_SIZE)
            if not first:
                self.log(logging.WARNING, "connection closed before IMEI")
                return

            try:
                imei, buffer = read_imei_frame(self.request, first)
            except (ConnectionError, ValueError) as exc:
                self.log(logging.WARNING, "invalid IMEI frame", error=repr(exc), first_len=len(first))
                return

            masked_imei = mask_imei(imei)
            self.request.sendall(HANDSHAKE_ACK)
            self.log(logging.INFO, "imei accepted", imei=masked_imei, initial_extra_bytes=len(buffer))

            while not shutdown_event.is_set():
                if buffer:
                    try:
                        json_objects, buffer = extract_json_objects(buffer)
                    except ValueError as exc:
                        self.log(logging.ERROR, "json framing error", imei=masked_imei, error=repr(exc), buffer_len=len(buffer))
                        buffer.clear()
                        continue

                    for raw in json_objects:
                        if self.process_json(raw, imei):
                            accepted_records += 1
                            try:
                                self.request.sendall(ONE_RECORD_ACK)
                                self.log(logging.INFO, "sent device data ack", imei=masked_imei, ack_hex=ONE_RECORD_ACK.hex())
                            except Exception as exc:
                                self.log(logging.ERROR, "failed sending device data ack", imei=masked_imei, error=repr(exc))
                                return

                try:
                    data = self.request.recv(READ_SIZE)
                except socket.timeout:
                    self.log(logging.INFO, "connection idle timeout", imei=masked_imei, accepted_records=accepted_records)
                    return
                except ConnectionError as exc:
                    self.log(logging.INFO, "connection error", imei=masked_imei, error=repr(exc), accepted_records=accepted_records)
                    return

                if not data:
                    self.log(logging.INFO, "connection closed", imei=masked_imei, accepted_records=accepted_records)
                    return

                buffer.extend(data)
                if len(buffer) > MAX_BUFFER_BYTES:
                    self.log(logging.ERROR, "buffer too large, dropping connection", imei=masked_imei, buffer_len=len(buffer))
                    return
        except Exception as exc:
            self.log(logging.ERROR, "unhandled handler error", imei=masked_imei, error=repr(exc))

    def process_json(self, raw: bytes, imei: str) -> bool:
        masked_imei = mask_imei(imei)
        try:
            payload = normalize_payload(raw, imei)
        except Exception as exc:
            self.log(logging.ERROR, "invalid json", imei=masked_imei, payload_size=len(raw), error=repr(exc))
            return False

        try:
            sent_bytes, response_bytes, elapsed_ms = forward_payload(payload)
            record_ts = extract_record_ts(payload)
            self.log(
                logging.INFO,
                "forwarded json",
                imei=masked_imei,
                payload_size=len(encode_payload(payload)) - 1,
                sent_bytes=sent_bytes,
                target_response_bytes=response_bytes,
                elapsed_ms=elapsed_ms,
                record_ts=record_ts,
            )
            return True
        except Exception as exc:
            self.log(logging.ERROR, "forward failed", imei=masked_imei, payload_size=len(raw), error=repr(exc))
            return False


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def install_signal_handlers(server: ThreadedTCPServer) -> None:
    def stop(signum: int, _frame: Any) -> None:
        logging.info("signal received signum=%s", signum)
        shutdown_event.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)


def validate_configuration() -> None:
    if not TARGET_HOST:
        raise SystemExit("TARGET_HOST environment variable is required")


def main() -> None:
    configure_logging()
    validate_configuration()

    with ThreadedTCPServer((LISTEN_HOST, LISTEN_PORT), FMC003RequestHandler) as server:
        install_signal_handlers(server)
        logging.info("starting listener listen=%s:%s target=%s:%s", LISTEN_HOST, LISTEN_PORT, TARGET_HOST, TARGET_PORT)
        server.serve_forever(poll_interval=0.5)

    logging.info("stopping listener")


if __name__ == "__main__":
    main()
