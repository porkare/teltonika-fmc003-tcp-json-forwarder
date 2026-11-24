# ThingsBoard Integration

This forwarder is intended to sit between a Teltonika FMC003 and a ThingsBoard TCP Integration.

## Architecture

```text
FMC003
  -> Python Forwarder
  -> ThingsBoard TCP Integration
  -> Uplink Converter
  -> Device Telemetry
```

## Why Use a Forwarder?

ThingsBoard TCP Integration with a JSON handler expects JSON payloads. The FMC003 sends a Teltonika IMEI handshake frame before JSON telemetry.

The forwarder handles the Teltonika handshake, then sends only clean JSON to ThingsBoard.

## ThingsBoard Setup

1. Create or select a TCP Integration with a JSON handler.
2. Configure its uplink converter for the codec JSON record below. Use the top-level `imei` for device identification as appropriate for your deployment. Measurements are under `state.reported`, and `ts` is the record timestamp in milliseconds.
3. Make the integration's TCP ingestion port reachable from the forwarder. If your handler requires a frame delimiter, configure it for newline (LF).
4. In the forwarder's `.env`, set `TARGET_HOST` to the integration listener's DNS name or IP and `TARGET_PORT` to its TCP ingestion port. Use the TCP listener, rather than the ThingsBoard web URL or HTTPS port.
5. Start the forwarder using the [deployment instructions](../README.md). Test with an isolated receiver or a synthetic test device and confirm that ThingsBoard stores the expected telemetry.

## FMC003 Setup

Configure the device to send:

```text
Protocol: TCP
Data Protocol: Codec JSON
Server: DNS name or IP address of the forwarder host
Port: HOST_PORT with Docker Compose, or LISTEN_PORT for direct Python/systemd
TLS: None (the forwarder uses plain TCP)
```

## Converter Input

The converter receives JSON similar to:

```json
{
  "imei": "123456789012345",
  "state": {
    "reported": {
      "ts": 1710000000000,
      "latlng": "51.000000,10.000000",
      "sp": 0,
      "sat": 6
    }
  }
}
```

The forwarder adds `imei` if the payload omits it and appends a newline when sending each object. The integration receives JSON without the binary IMEI handshake or the ACK bytes. Check integration events and device telemetry separately from the forwarder logs.
