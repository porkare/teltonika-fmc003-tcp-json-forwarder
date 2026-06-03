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

1. Create a TCP Integration.
2. Use a JSON handler.
3. Configure an uplink converter for the FMC003 JSON structure.
4. Point the forwarder target to the ThingsBoard TCP Integration host and port.
5. Point the FMC003 device to the forwarder host and port.

## FMC003 Setup

Configure the device to send:

```text
Protocol: TCP
Data Protocol: Codec JSON
Server: forwarder host
Port: forwarder port
TLS: disabled unless your forwarder explicitly supports TLS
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

The `imei` field is added by the forwarder if the device payload does not include it.
