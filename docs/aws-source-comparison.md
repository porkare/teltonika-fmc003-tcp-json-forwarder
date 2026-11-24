# AWS Source Comparison

This is a historical comparison from before containerization. For current setup instructions, see the [README](../README.md).

## Files Existing on AWS

| AWS file | Repository result |
| --- | --- |
| Forwarder Python entry point | Merged into `src/fmc003_forwarder.py` |
| systemd unit | Existing generic template preserved in `systemd/fmc003-forwarder.service` |
| runtime log file | Not copied; logs are runtime data |
| deployment-specific configuration | Not copied; configuration must be provided by environment variables |

## Files Existing Only in GitHub

| Repository file | Decision |
| --- | --- |
| `README.md` | Rewritten to include Docker, GHCR, Portainer, migration, and rollback documentation |
| `docs/protocol-notes.md` | Preserved |
| `docs/thingsboard-integration.md` | Preserved |
| `examples/sample_payload.json` | Preserved with fake data |
| `examples/test_client.py` | Preserved as a local simulator |

## Important Behavioral Differences

| Area | AWS behavior | Repository behavior |
| --- | --- | --- |
| IMEI frame | Reads first packet and preserves bytes after IMEI | Reads across TCP fragments when needed and preserves bytes after the IMEI |
| IMEI ACK | Sends `0x01` | Same |
| JSON parsing | Handles concatenated JSON using brace-depth parsing | Same |
| Record ACK | Sends `00 00 00 01` after successful forwarding | Same |
| Target endpoint | Deployment-specific hardcoded value | Environment variables |
| Logging | Logs full IMEI and file log | Masked IMEI and stdout/stderr |
| Runtime | systemd Python process | Python, Docker, Compose, or systemd |

## Selected Implementation

The final source keeps the verified AWS protocol flow and makes deployment configuration generic and public-safe. Hardcoded deployment values and full IMEI logging were intentionally not preserved because they are not safe for a public reusable repository.
