# Teltonika FMC003 TCP JSON Forwarder

## 1. Project Purpose

Teltonika FMC003 devices can be configured for TCP with Codec JSON. In that mode the first bytes on the TCP connection are not JSON. The device first sends a Teltonika IMEI handshake frame, waits for an acknowledgement, and only then sends JSON telemetry.

Many TCP JSON receivers expect JSON immediately and reject or ignore the initial IMEI frame. This forwarder accepts the device handshake, replies correctly, receives Codec JSON, and forwards clean JSON to another TCP endpoint such as a ThingsBoard TCP Integration.

This project does not decode binary Codec8 or Codec8 Extended records. It is only for Codec JSON payloads after the Teltonika TCP IMEI handshake.

## Quick Start

Clone the repository or download and extract the ZIP from GitHub. From the project directory, copy the example configuration and set `TARGET_HOST` to the hostname or IP of your TCP JSON receiver. Set `TARGET_PORT` if the receiver uses a different port.

```bash
cp .env.example .env
# Edit .env before continuing.
docker compose config
docker compose pull
docker compose up -d
docker compose logs -f
```

On the FMC003, use the Docker host address and `HOST_PORT`. The default is TCP port `10560`. For a test deployment alongside an existing listener, choose an unused host port and a test receiver.

## 2. Source-of-Truth and Migration History

The implementation in `src/fmc003_forwarder.py` was aligned with a verified AWS Python service that was already receiving live FMC003 traffic and forwarding it successfully. The public version keeps the production protocol behavior while removing deployment-specific values.

Important public changes from the inspected AWS service:

- Runtime configuration is provided through environment variables.
- No target host, public IP, customer name, token, or real device identifier is hard-coded.
- IMEIs are masked in logs.
- Logs go to stdout/stderr for Docker and container platforms.

The old AWS systemd service should remain available until container traffic has been verified.

## 3. Architecture

```text
FMC003
  -> Docker host public IP/DNS and TCP port
  -> containerized Python forwarder
  -> configured target TCP JSON endpoint
  -> ThingsBoard TCP Integration or another JSON receiver
```

## 4. FMC003 IMEI Handshake

Observed handshake frame:

```text
2-byte big-endian IMEI length + ASCII IMEI
```

Fake example:

```text
00 0f 123456789012345
```

The server must reply:

```text
0x01
```

If the ACK is not sent, the FMC003 may disconnect or never send telemetry.

## 5. JSON Forwarding Behavior

After the IMEI ACK, the forwarder:

1. Receives one or more Codec JSON objects.
2. Supports fragmented TCP data.
3. Supports multiple concatenated JSON objects in one session.
4. Validates each JSON object with `json.loads`.
5. Adds a top-level `imei` field only when missing.
6. Forwards normalized JSON plus a newline to `TARGET_HOST:TARGET_PORT`.
7. Sends a 4-byte accepted-record ACK (`00 00 00 01`) to the device after successful forwarding.

## 6. Environment Variables

| Variable | Default | Required | Description |
| --- | --- | --- | --- |
| `LISTEN_HOST` | `0.0.0.0` | No | Address the forwarder listens on |
| `HOST_PORT` | `10560` (prebuilt), `20560` (local build) | No | Docker host TCP port the FMC003 connects to |
| `LISTEN_PORT` | `10560` | No | TCP port the forwarder listens on inside the container |
| `TARGET_HOST` | none | Yes | Target TCP JSON endpoint |
| `TARGET_PORT` | `10560` | No | Target TCP port |
| `LOG_LEVEL` | `INFO` | No | Python logging level |
| `FORWARDER_IMAGE` | public `1.0.0` image | No | Override the image used by the prebuilt Compose deployment |

Create a real `.env` file from `.env.example` on the deployment host. Do not commit it.

## 7. Run Directly With Python

```bash
TARGET_HOST=receiver.example TARGET_PORT=10560 python3 src/fmc003_forwarder.py
```

Replace `receiver.example` with your receiver. Python reads process environment variables and does not load `.env` itself. On PowerShell, set `$env:TARGET_HOST` and `$env:TARGET_PORT` before running `python src/fmc003_forwarder.py`.

## 8. Build Locally With Docker

```bash
docker build -t teltonika-fmc003-tcp-json-forwarder:local .
```

The image contains only the runtime source under `/app/src` and no `.env` file.

## 9. Run Using `docker run --env-file`

```bash
docker run --name teltonika-fmc003-forwarder \
  --env-file .env \
  -p 10560:10560/tcp \
  --restart unless-stopped \
  ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:1.0.0
```

Use your own target endpoint in `.env`. If you change either port, update the `-p HOST_PORT:LISTEN_PORT/tcp` mapping in this direct Docker command, or use Compose to resolve it automatically.

## 10. AWS Candidate Deployment

Before replacing an existing systemd service, test the container on a different host port:

```bash
docker build -t teltonika-fmc003-tcp-json-forwarder:aws-candidate .
docker run --rm --env-file .env -p 20560:10560/tcp teltonika-fmc003-tcp-json-forwarder:aws-candidate
```

The existing production listener can remain on host port `10560` while the candidate listens on host port `20560`.

## 11. Docker Compose Build Deployment

`docker-compose.build.yml` builds the current working tree and maps host port `20560` to container port `10560` for safe validation:

```bash
docker compose -f docker-compose.build.yml up -d --build
docker compose -f docker-compose.build.yml logs -f
```

## 12. GHCR Image Deployment

The default Compose image is the public release `ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:1.0.0`. Its forwarder source matches this checkout.

GitHub Actions publishes current builds to `ghcr.io/alpha-omega-technology/teltonika-fmc003-tcp-json-forwarder`. To use that registry image, authenticate to GHCR with an account that has package access and set `FORWARDER_IMAGE` to the desired organization image and tag. To build the current checkout without pulling the organization package, use `docker-compose.build.yml`.

## 13. Portainer Stack Deployment

In **Stacks > Add stack**, paste the full `docker-compose.yml` into the Web editor. Set `TARGET_HOST` in the stack environment variables. Override `HOST_PORT`, `LISTEN_PORT`, or `TARGET_PORT` as needed. Deploy the stack, check its logs, and point the tracker at the Docker host and `HOST_PORT`.

For an image that requires GHCR authentication, configure the registry in Portainer with credentials that have package read access.

## 14. Updating the Container

```bash
docker compose pull
docker compose up -d
docker image prune
```

For production, prefer a versioned tag instead of only `latest`.

## 15. Version Pinning

Pin a known-good image tag in `.env`:

```dotenv
FORWARDER_IMAGE=ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:1.0.0
```

This makes rollbacks deterministic.

## 16. Rollback

If the container deployment fails, restore the previous systemd service:

```bash
sudo systemctl stop fmc003-forwarder-container
sudo systemctl start fmc003-forwarder
sudo systemctl status fmc003-forwarder --no-pager
```

If using Compose:

```bash
docker compose down
sudo systemctl start fmc003-forwarder
```

## 17. Troubleshooting

Check listener status:

```bash
ss -lntp
docker ps
docker logs teltonika-fmc003-forwarder
```

Common failures:

- Missing `TARGET_HOST`: the container exits with a clear configuration error.
- FMC003 connects but sends no JSON: verify the IMEI ACK is being returned.
- JSON reaches the forwarder but not the target: verify `TARGET_HOST`, `TARGET_PORT`, firewalls, and target TCP Integration logs.
- Device replays old buffered telemetry: compare record timestamps inside `state.reported.ts` with server receive time.

## 18. Security

- Do not commit `.env`, keys, tokens, IMEIs, public server IPs, or customer-specific domains.
- The Docker image has no customer-specific values.
- The real `.env` remains on the deployment server.
- The container runs as a non-root user.
- The Docker socket is not mounted.
- Host networking and privileged mode are not used.

## 19. Migration From the Old AWS Service

Recommended controlled migration:

1. Back up the current systemd service and source.
2. Build and test the candidate container on port `20560`.
3. Verify IMEI ACK, JSON forwarding, record ACK, and logs.
4. Schedule a short cutover window.
5. Stop the old systemd service.
6. Start the container on host port `10560`.
7. Verify live FMC003 telemetry end to end.
8. Keep rollback commands ready until the new deployment is stable.

Do not stop the current service before verification.

## 20. Verification Checklist

- `python -m unittest discover -s tests -v` passes.
- Docker image builds successfully.
- `docker run` exits clearly when `TARGET_HOST` is missing.
- Container process runs as non-root.
- No `.env`, keys, or logs are inside `/app`.
- Candidate container starts on an alternate host port.
- Test client receives `0x01` IMEI ACK.
- Test client receives `00000001` record ACK.
- Safe downstream receiver gets clean JSON with `imei`.
- Production target receives clean JSON after migration.
