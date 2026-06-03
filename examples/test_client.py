#!/usr/bin/env python3
"""Small FMC003 Codec JSON handshake simulator."""

from __future__ import annotations

import argparse
import json
import socket
import struct
from pathlib import Path


FAKE_IMEI = "123456789012345"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 10560


def build_imei_frame(imei: str) -> bytes:
    imei_bytes = imei.encode("ascii")
    return struct.pack(">H", len(imei_bytes)) + imei_bytes


def load_payload(path: Path) -> bytes:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate an FMC003 TCP Codec JSON client")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Forwarder host")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Forwarder port")
    parser.add_argument("--imei", default=FAKE_IMEI, help="Fake numeric IMEI")
    parser.add_argument(
        "--payload",
        default=str(Path(__file__).with_name("sample_payload.json")),
        help="Path to sample JSON payload",
    )
    args = parser.parse_args()

    payload = load_payload(Path(args.payload))
    imei_frame = build_imei_frame(args.imei)

    with socket.create_connection((args.host, args.port), timeout=15) as sock:
        print(f"connected to {args.host}:{args.port}")
        sock.sendall(imei_frame)
        print(f"sent IMEI frame for {args.imei}")

        ack = sock.recv(1)
        print(f"handshake ACK: {ack.hex() or '<none>'}")
        if ack != b"\x01":
            raise SystemExit("expected handshake ACK 0x01")

        sock.sendall(payload)
        print(f"sent JSON payload bytes={len(payload)}")

        record_ack = sock.recv(4)
        print(f"record ACK: {record_ack.hex() or '<none>'}")
        if record_ack != b"\x00\x00\x00\x01":
            raise SystemExit("expected record ACK 00000001")

        print("test completed successfully")


if __name__ == "__main__":
    main()
