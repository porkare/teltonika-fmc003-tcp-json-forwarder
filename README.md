# Teltonika FMC003 TCP JSON Forwarder

## 1. Project Purpose

Teltonika FMC003 devices can be configured for TCP with Codec JSON. In that mode the first bytes on the TCP connection are not JSON. The device first sends a Teltonika IMEI handshake frame, waits for an acknowledgement, and only then sends JSON telemetry.

Many TCP JSON receivers expect JSON immediately and reject or ignore the initial IMEI frame. This forwarder accepts the device handshake, replies correctly, receives Codec JSON, and forwards clean JSON to another TCP endpoint such as a ThingsBoard TCP Integration.

This project does not decode binary Codec8 or Codec8 Extended records. It is only for Codec JSON payloads after the Teltonika TCP IMEI handshake.

## Quick Start: Portainer

1. Open Portainer.
2. Go to `Stacks`.
3. Select `Add stack`.
4. Give the stack a name such as `fmc003-forwarder`.
5. Paste the contents of `docker-compose.yml` into the Web editor.
6. Add the environment variables in Portainer:

```env
HOST_PORT=10560
LISTEN_HOST=0.0.0.0
LISTEN_PORT=10560
TARGET_HOST=<receiver-address>
TARGET_PORT=10560
LOG_LEVEL=INFO
```

7. Replace `<receiver-address>` with the hostname or IP of the downstream TCP JSON receiver.
8. Deploy the Stack.
9. Check the container logs.
10. Point the FMC003 device to the Docker host address and `HOST_PORT`.

Data flow:

```text
FMC003
  -> Docker server:HOST_PORT
  -> container:LISTEN_PORT
  -> TARGET_HOST:TARGET_PORT
```

`HOST_PORT` is the port exposed on the Docker server. The FMC003 connects to this port.

`LISTEN_PORT` is the port on which the Python process listens inside the container.

`TARGET_HOST` is the hostname or IP address of the downstream TCP JSON receiver.

`TARGET_PORT` is the port of the downstream TCP JSON receiver.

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
| `HOST_PORT` | `10560` | No | TCP port exposed on the Docker host |
| `LISTEN_HOST` | `0.0.0.0` | No | Address the forwarder listens on |
| `LISTEN_PORT` | `10560` | No | TCP port inside the container |
| `TARGET_HOST` | none | Yes | Target TCP JSON endpoint |
| `TARGET_PORT` | `10560` | No | Target TCP port |
| `LOG_LEVEL` | `INFO` | No | Python logging level |

Create a real `.env` file from `.env.example` on the deployment host. Docker Compose automatically reads this file for variable interpolation. Do not commit it.

## 7. Run Directly With Python

```bash
cp .env.example .env
python3 src/fmc003_forwarder.py
```

The process exits immediately if `TARGET_HOST` is missing.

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
  ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:v1.0.0
```

Use your own target endpoint in `.env`.

## 10. Safe Test Configuration

Use this configuration when another production service already occupies host port `10560`:

```env
HOST_PORT=20560
LISTEN_HOST=0.0.0.0
LISTEN_PORT=10560
TARGET_HOST=<test-receiver-address>
TARGET_PORT=10560
LOG_LEVEL=INFO
```

This exposes port `20560` on the Docker host while the application continues listening on port `10560` inside the container.

Do not use host port `10560` if another production service already occupies it.

Before replacing an existing systemd service, test the container on a different host port:

```bash
docker build -t teltonika-fmc003-tcp-json-forwarder:aws-candidate .
docker run --rm --env-file .env -p 20560:10560/tcp teltonika-fmc003-tcp-json-forwarder:aws-candidate
```

The existing production listener can remain on host port `10560` while the candidate listens on host port `20560`.

## 11. Docker Compose Build Deployment

`docker-compose.build.yml` builds the current working tree. By default it maps host port `20560` to container port `10560` for safe validation:

```bash
docker compose -f docker-compose.build.yml up -d --build
docker compose -f docker-compose.build.yml logs -f
```

Override the host port or target endpoint through environment variables or a private `.env` file.

## 12. GHCR Image Deployment

For standard Docker Compose deployment:

```bash
cp .env.example .env
```

Edit `.env`, then run:

```bash
docker compose config
docker compose pull
docker compose up -d
docker compose logs -f
```

Use `docker compose config` to confirm the resolved host port, container port, target host, and target port before deployment.

The production Compose file is pinned to:

```text
ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:1.0.0
```

The GitHub Actions workflow also publishes `latest`, but `latest` is not the primary production recommendation.

## 13. Portainer Stack Deployment

Create a Portainer stack using `docker-compose.yml`, then configure environment variables in Portainer or upload a private `.env` file:

```yaml
services:
  fmc003-forwarder:
    image: ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:1.0.0
    environment:
      LISTEN_HOST: ${LISTEN_HOST:-0.0.0.0}
      LISTEN_PORT: ${LISTEN_PORT:-10560}
      TARGET_HOST: ${TARGET_HOST:?TARGET_HOST is required}
      TARGET_PORT: ${TARGET_PORT:-10560}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
    ports:
      - "${HOST_PORT:-10560}:${LISTEN_PORT:-10560}/tcp"
    restart: unless-stopped
    init: true
```

If the GHCR package is private, configure Portainer with a GitHub token that has only the minimum `read:packages` permission.

## 14. Updating the Container

```bash
docker compose pull
docker compose up -d
```

The production Compose file is pinned to a versioned image. To rollback, keep or restore:

```text
ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:1.0.0
```

## 15. Version Pinning

Pin a known-good image tag:

```yaml
image: ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:v1.0.0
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
