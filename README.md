# Teltonika FMC003 TCP JSON Forwarder

The forwarder accepts the FMC003's TCP IMEI handshake and relays Codec JSON records to a TCP JSON receiver such as ThingsBoard. It sends the IMEI acknowledgment before reading telemetry, adds an `imei` field if missing, and forwards each object as a newline-terminated JSON record. It supports fragmented TCP data and concatenated JSON objects. For frame and acknowledgment details, see [Protocol Notes](docs/protocol-notes.md).

The forwarder uses plain TCP and supports Codec JSON. Binary Codec 8/8 Extended and TLS are outside its scope.

## Get the Project

Clone the repository or [download and extract the ZIP](https://github.com/Alpha-Omega-Technology/teltonika-fmc003-tcp-json-forwarder/archive/refs/heads/main.zip).

```bash
git clone https://github.com/Alpha-Omega-Technology/teltonika-fmc003-tcp-json-forwarder.git
cd teltonika-fmc003-tcp-json-forwarder
cp .env.example .env
```

On PowerShell, use `Copy-Item .env.example .env`. Run the remaining commands from the project directory. Edit `.env` and replace `replace-with-target-host` with the receiver's DNS name or IP address, without a scheme or URL path. Set `TARGET_PORT` to the receiver's TCP ingestion port. Use simple, unquoted `KEY=value` lines and keep `.env` private.

## Configure the Ports

```text
FMC003 -> forwarder host:HOST_PORT -> container:LISTEN_PORT -> TARGET_HOST:TARGET_PORT
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `TARGET_HOST` | Required | DNS name or IP of the downstream TCP JSON receiver, reachable from the forwarder. |
| `TARGET_PORT` | `10560` | TCP ingestion port on that receiver. |
| `LISTEN_HOST` | `0.0.0.0` | Local bind address. Keep this default inside Docker so published ports can reach the process. |
| `LISTEN_PORT` | `10560` | TCP port the Python process listens on. Without Docker, the tracker connects to this port directly. |
| `HOST_PORT` | `10560` for the prebuilt Compose file, `20560` for the build file | Published TCP port on the Docker host. |
| `LOG_LEVEL` | `INFO` | Python logging level. |
| `FORWARDER_IMAGE` | `ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:1.0.0` | Image override for the prebuilt Compose file only. |

For example, with `HOST_PORT=20560`, `LISTEN_PORT=10560`, and `TARGET_PORT=10600`, the tracker connects to the Docker host on `20560`, the process listens inside the container on `10560`, and the forwarder connects to the receiver on `10600`.

## Configure the FMC003

In Teltonika Configurator, set **Protocol** to **TCP**, **Data Protocol** to **Codec JSON**, and **TLS Encryption** to **None**. Set the server address to the forwarder host as reachable from the tracker. Set the port to `HOST_PORT` for Compose or `LISTEN_PORT` for a direct Python or systemd deployment. Save the settings to the device.

Ensure the tracker can reach the forwarder port and that the forwarder can reach the receiver port. For ThingsBoard, use its [TCP integration endpoint](docs/thingsboard-integration.md).

## Run With Docker Compose

With Docker Engine and the Compose plugin installed, run these commands after editing `.env`:

```bash
docker compose config
docker compose pull
docker compose up -d
docker compose logs -f
```

Compose automatically reads `.env` for interpolation. Both Compose files pass the listener, target, and log settings explicitly to the container. They publish `HOST_PORT:LISTEN_PORT/tcp`, require a nonempty `TARGET_HOST`, use an init process and the `unless-stopped` restart policy, and rotate JSON logs. Shell environment variables can override the corresponding `.env` values. Check the rendered settings with `docker compose config` before deployment.

The default is the public GHCR image `ghcr.io/porkare/teltonika-fmc003-tcp-json-forwarder:1.0.0`. Its registry tag is `1.0.0`, without the `v` used in the Git tag. The prebuilt images target `linux/amd64`. GitHub Actions publishes current organization builds separately under `ghcr.io/alpha-omega-technology/teltonika-fmc003-tcp-json-forwarder`. For example, with package read access and an authenticated GHCR session, set:

```dotenv
FORWARDER_IMAGE=ghcr.io/alpha-omega-technology/teltonika-fmc003-tcp-json-forwarder:latest
```

Use a known-good version or digest for repeatable deployments. After changing the image, run `docker compose pull` and `docker compose up -d`. To roll back, restore the previous image reference and repeat those commands.

For Portainer, paste the full `docker-compose.yml` into **Stacks > Add stack** and supply `TARGET_HOST` and any overrides in the stack environment variables. Configure GHCR credentials in Portainer if the selected image requires them.

## Build Locally With Docker

Use the build Compose file when GHCR is unavailable or to run the exact checkout you downloaded:

```bash
docker compose -f docker-compose.build.yml config
docker compose -f docker-compose.build.yml up -d --build
docker compose -f docker-compose.build.yml logs -f
```

This builds the included Dockerfile using `python:3.13-slim` and tags the result locally as `teltonika-fmc003-tcp-json-forwarder:aws-candidate`. It does not need GHCR access. Docker needs access to the upstream Python base image unless that image is already cached. The build file defaults to host port `20560` when `HOST_PORT` is unset. Choose an unused host port for testing alongside another forwarder.

For Docker without Compose, build and run the same source. The command below assumes `LISTEN_PORT=10560`; adjust the second number in `-p` if the listener port differs.

```bash
docker build -t teltonika-fmc003-tcp-json-forwarder:local .
docker run --rm --env-file .env -p 20560:10560/tcp teltonika-fmc003-tcp-json-forwarder:local
```

Here `-p` controls the published port. Passing `HOST_PORT` in `.env` does not change `docker run` port mappings.

## Run Directly With Python

Use Python 3.13 to match the current build. The forwarder uses the Python standard library and reads process environment variables. Load `.env` before starting it.

In a POSIX shell, source only a trusted `.env` file with shell-compatible assignments:

```bash
(
  set -a
  . ./.env
  set +a
  python3 src/fmc003_forwarder.py
)
```

In PowerShell, load the simple unquoted assignments used in the example file:

```powershell
Get-Content .env | ForEach-Object {
    if ($_ -match '^\s*(LISTEN_HOST|LISTEN_PORT|TARGET_HOST|TARGET_PORT|LOG_LEVEL)\s*=\s*(.*)$') {
        Set-Item -Path "Env:$($Matches[1])" -Value $Matches[2].Trim()
    }
}
python src/fmc003_forwarder.py
```

For systemd, use the [included unit template](systemd/fmc003-forwarder.service). Set its `Environment=` entries and installation paths for your host. The template does not load `.env`.

## Verify and Troubleshoot

- Confirm the startup log lists the intended listener and target.
- With an isolated test receiver configured, use `python examples/test_client.py --host 127.0.0.1 --port 20560` against a local build deployment. Adjust host and port to match your test setup. The client sends synthetic telemetry and expects ACKs `01` and `00000001`.
- Confirm the receiver sees the newline-terminated JSON. A record ACK confirms the forwarder completed its TCP send. Verify storage separately at the receiver.
- If startup reports a missing `TARGET_HOST`, check the rendered Compose configuration or confirm you exported the variable before launching Python. For connection failures, verify the tracker-facing port and the downstream endpoint independently.
- Run the existing tests with `python -m unittest discover -s tests -v`.
