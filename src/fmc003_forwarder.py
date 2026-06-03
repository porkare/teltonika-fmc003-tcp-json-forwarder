#!/usr/bin/env python3
"""Teltonika FMC003 TCP Codec JSON ACK forwarder.

The FMC003 can send an IMEI frame before Codec JSON telemetry. This service
accepts that handshake, acknowledges it, then forwards clean JSON objects to a
plain TCP JSON endpoint such as a ThingsBoard TCP Integration.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import socket
import socketserver
import struct
import threading
from typing import Any, Iterable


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
READ_SIZE = 8192
SOCKET_TIMEOUT_SECONDS = 60

shutdown_event = threading.Event()


def configure_logging() -> None:
    logging.basicConfig(
        level=getattr(logging, LOG_LEVEL, logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
    )


def mask_imei(imei: str) -> str:
    if len(imei) <= 4:
        return "*" * len(imei)
    return "*" * (len(imei) - 4) + imei[-4:]


def validate_imei(imei: str) -> bool:
    return imei.isdigit() and MIN_IMEI_LENGTH <= len(imei) <= MAX_IMEI_LENGTH


def recv_exact(sock: socket.socket, byte_count: int) -> bytes:
    chunks: list[bytes] = []
    remaining = byte_count
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise ConnectionError("connection closed while reading")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def read_imei_frame(sock: socket.socket) -> str:
    length_bytes = recv_exact(sock, 2)
    imei_length = struct.unpack(">H", length_bytes)[0]
    if imei_length < MIN_IMEI_LENGTH or imei_length > MAX_IMEI_LENGTH:
        raise ValueError(f"invalid IMEI length: {imei_length}")

    imei = recv_exact(sock, imei_length).decode("ascii", errors="strict")
    if not validate_imei(imei):
        raise ValueError("invalid IMEI value")
    return imei


def extract_json_objects(buffer: str) -> tuple[list[str], str]:
    """Return complete JSON objects and the remaining partial text.

    FMC003 Codec JSON may arrive as concatenated objects without a newline or
    comma separator. This parser tracks braces while respecting quoted strings.
    """
    objects: list[str] = []
    start: int | None = None
    depth = 0
    in_string = False
    escape = False

    for index, char in enumerate(buffer):
        if start is None:
            if char.isspace():
                continue
            if char != "{":
                raise ValueError("unexpected non-JSON data before object")
            start = index
            depth = 0

        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and start is not None:
                objects.append(buffer[start : index + 1])
                start = None
        elif depth < 0:
            raise ValueError("unbalanced JSON braces")

    if start is None:
        return objects, ""
    return objects, buffer[start:]


def normalize_payload(raw_json: str, imei: str) -> dict[str, Any]:
    payload = json.loads(raw_json)
    if not isinstance(payload, dict):
        raise ValueError("top-level JSON value must be an object")
    payload.setdefault("imei", imei)
    return payload


def forward_payload(payload: dict[str, Any]) -> None:
    if not TARGET_HOST:
        raise RuntimeError("TARGET_HOST is required")

    encoded = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
    with socket.create_connection((TARGET_HOST, TARGET_PORT), timeout=15) as target:
        target.sendall(encoded)


class FMC003RequestHandler(socketserver.BaseRequestHandler):
    request: socket.socket

    def handle(self) -> None:
        remote = f"{self.client_address[0]}:{self.client_address[1]}"
        imei = ""
        self.request.settimeout(SOCKET_TIMEOUT_SECONDS)

        try:
            imei = read_imei_frame(self.request)
            masked_imei = mask_imei(imei)
            logging.info("accepted connection remote=%s imei=%s", remote, masked_imei)
            self.request.sendall(HANDSHAKE_ACK)
            logging.info("sent IMEI ACK remote=%s imei=%s", remote, masked_imei)
        except Exception as exc:
            logging.warning("handshake failed remote=%s error=%s", remote, exc)
            return

        text_buffer = ""
        accepted_records = 0
        masked_imei = mask_imei(imei)

        while not shutdown_event.is_set():
            try:
                chunk = self.request.recv(READ_SIZE)
                if not chunk:
                    logging.info(
                        "client disconnected remote=%s imei=%s accepted_records=%s",
                        remote,
                        masked_imei,
                        accepted_records,
                    )
                    return

                text_buffer += chunk.decode("utf-8", errors="strict")
                if len(text_buffer.encode("utf-8")) > MAX_BUFFER_BYTES:
                    raise ValueError("buffer limit exceeded")

                objects, text_buffer = extract_json_objects(text_buffer)
                for raw_object in objects:
                    payload = normalize_payload(raw_object, imei)
                    payload_size = len(raw_object.encode("utf-8"))
                    forward_payload(payload)
                    accepted_records += 1
                    self.request.sendall(ONE_RECORD_ACK)
                    logging.info(
                        "forwarded JSON remote=%s imei=%s payload_size=%s target=%s:%s",
                        remote,
                        masked_imei,
                        payload_size,
                        TARGET_HOST,
                        TARGET_PORT,
                    )
            except socket.timeout:
                logging.info("connection timed out remote=%s imei=%s", remote, masked_imei)
                return
            except json.JSONDecodeError as exc:
                logging.warning(
                    "invalid JSON remote=%s imei=%s error=%s",
                    remote,
                    masked_imei,
                    exc,
                )
            except Exception as exc:
                logging.exception(
                    "connection error remote=%s imei=%s error=%s",
                    remote,
                    masked_imei,
                    exc,
                )
                return


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def install_signal_handlers(server: ThreadedTCPServer) -> None:
    def stop(signum: int, _frame: Any) -> None:
        logging.info("received signal=%s, shutting down", signum)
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
        logging.info(
            "starting forwarder listen=%s:%s target=%s:%s",
            LISTEN_HOST,
            LISTEN_PORT,
            TARGET_HOST,
            TARGET_PORT,
        )
        server.serve_forever(poll_interval=0.5)

    logging.info("forwarder stopped")


if __name__ == "__main__":
    main()
