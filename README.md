# Teltonika FMC003 TCP Codec JSON Forwarder

This project documents a practical interoperability issue with Teltonika FMC003 devices configured for TCP + Codec JSON.

## Problem

When the FMC003 is configured to send Codec JSON over TCP, the first bytes sent by the device are not JSON. The device first sends a Teltonika IMEI handshake frame:

```text
2-byte IMEI length + ASCII IMEI
```

Example using a fake IMEI:

```text
00 0f 123456789012345
```

The server must reply with:

```text
0x01
```

Only after this ACK does the FMC003 send JSON telemetry.

A plain TCP JSON server may fail because it expects JSON immediately, but receives the IMEI frame first.

## Solution

This forwarder:

1. Accepts the Teltonika IMEI frame.
2. Replies with `0x01`.
3. Receives one or more JSON telemetry objects.
4. Adds a top-level `imei` field if it is missing.
5. Forwards clean JSON to another TCP endpoint such as ThingsBoard.

## Architecture

```text
FMC003
  -> Python Forwarder
  -> ThingsBoard TCP Integration
```

The ThingsBoard TCP Integration can then use a JSON handler/converter because it receives clean JSON, not the Teltonika handshake frame.

## Scope

This code is for Teltonika FMC003 **Codec JSON payloads after the TCP IMEI handshake**.

It does not decode binary Codec8 or Codec8 Extended records.

## Configuration

The forwarder is configured with environment variables:

| Variable | Default | Description |
| --- | --- | --- |
| `LISTEN_HOST` | `0.0.0.0` | Address the forwarder listens on |
| `LISTEN_PORT` | `10560` | TCP port the FMC003 connects to |
| `TARGET_HOST` | required | Target TCP JSON endpoint |
| `TARGET_PORT` | `10560` | Target TCP port |
| `LOG_LEVEL` | `INFO` | Python logging level |

Example:

```bash
export LISTEN_HOST=0.0.0.0
export LISTEN_PORT=10560
export TARGET_HOST=example.thingsboard.local
export TARGET_PORT=10560
python3 src/fmc003_forwarder.py
```

## Local Test

Start the forwarder in one terminal:

```bash
TARGET_HOST=localhost python3 src/fmc003_forwarder.py
```

Then run the simulated device client in another terminal:

```bash
python3 examples/test_client.py
```

For a full end-to-end test, set `TARGET_HOST` to your TCP JSON receiver.

## Production

A generic systemd service template is provided in:

```text
systemd/fmc003-forwarder.service
```

Copy the project to `/opt/teltonika-fmc003-tcp-json-forwarder/`, adjust the environment placeholders, then enable the service.

## License

MIT
