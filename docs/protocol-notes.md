# Protocol Notes

These notes describe observed FMC003 behavior when configured for TCP + Codec JSON.

## Sequence

1. The FMC003 opens a TCP connection to the server.
2. The FMC003 sends an IMEI frame.
3. The server replies with `0x01`.
4. The FMC003 sends JSON telemetry.
5. The forwarder replies with a 4-byte accepted-record count for each JSON object it successfully sends downstream.

## IMEI Frame

The first frame is:

```text
2-byte big-endian IMEI length + ASCII IMEI
```

Example using a fake IMEI:

```text
00 0f 123456789012345
```

`00 0f` means the IMEI is 15 bytes long.

## Server ACK

The server should reply with one byte:

```text
0x01
```

If this ACK is not sent, the device may disconnect or avoid sending telemetry.

## JSON Payload

After the ACK, the device sends Codec JSON telemetry. Depending on device configuration and buffering, one TCP session may contain one JSON object or multiple concatenated JSON objects.

This forwarder splits concatenated JSON objects using brace-depth parsing and validates each object with `json.loads`.

## Record ACK

After a valid JSON object is forwarded, this example sends:

```text
00 00 00 01
```

That is a 4-byte big-endian count of one accepted record. It confirms that the downstream TCP send completed. The forwarder does not wait for confirmation that the receiver parsed or stored the record.

## Important

This behavior is based on practical observation and should be tested with the specific firmware and configuration in use.

This is not a binary Codec8 or Codec8 Extended decoder.
