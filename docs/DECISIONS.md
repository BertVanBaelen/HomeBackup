# Product and technical decisions

Settled with the product owner on 2026-11-19. Specs and code follow these. Change them here first.

## Product
| Topic | Decision |
|---|---|
| Hooks | Home Assistant scripts only (`script.*`), called through the HA API with variables `item`, `result`, `files`, `bytes`, `deleted`, `exit_code`, `message`. No shell scripts. The Settings screen picks from HA's script list. |
| Concurrency | One run at a time, add-on wide. Scheduled and manual runs that arrive meanwhile wait in a FIFO queue, which the Dashboard shows. A second request for an item that is already queued or running is refused. |
| Mounting | HomeBackup mounts targets itself (USB by UUID/label, SMB, NFS). The add-on is privileged (`SYS_ADMIN`, device access), and DOCS.md explains why. This lands in phase 2. |
| Needs attention | An item is overdue when the first scheduled run after its last good run (success **or** warning) is more than `overdue_days` late. "No successful run for N days" counts from that last good run. |
| Identity | Items and targets have a stable hidden `id`. The name is a label that can be renamed. Logs, history and references use the id. |
| Backup types | Built-in types ship in the image. Users can add their own by dropping a folder (`type.json` + `plan.py`) into `/addon_configs/<slug>/types/`. `TYPES_AUTHORING.md` explains to an AI (or a person) how to write one. A Refresh button in the UI reloads the types. |
| Missed runs | Catch up once on start-up, or when the target appears (drive plugged in). |
| Access | Admins only (`panel_admin: true`). |
| Language | Settings offers Automatic (follow HA, the default), English or Nederlands. |
| Home Assistant entities | **Provisional (2026-12-08), until spike 4.1 of `release-0-6` on a real HA records its result in `docs/VERIFICATION.md`.** Each item gets three sensors set through Core's REST states API via the Supervisor proxy (`POST /core/api/states/<id>`, `homeassistant_api: true`): `sensor.homebackup_<slug>_last_result`, `_last_success`, `_next_run`. `<slug>` is the item's stable id if it is already lowercase letters and digits joined by single underscores, else that id made safe (lowercase, other characters to single `_`) plus `_h` and 8 hex of its SHA-256; a safe id that itself ends in `_h` and 8 hex is hashed too, so the two forms never meet, two items never share an entity and adding an item never renames another's. `friendly_name` follows the item's name. Published after every run and every scheduler minute (so a Core restart is healed within a minute), off the event loop, one pass at a time; a failure is a warning in the add-on log and never touches a run. A deleted item's states are removed (`DELETE`) on the next pass. Dry runs never change the state; a cancelled run is `failure` with message `cancelled`. No MQTT and no other host. If the spike finds REST states unusable, switch to MQTT (only the broker the Supervisor's services API reports) and change this row first. |
| Cloud targets | **Built 2026-12-26 (0.9.0) at the design defaults; the product owner has not confirmed them** (`add-cloud-targets` task 13.1). Cloudflare R2 (S3) and a Hetzner Storage Box (SFTP, port 23, pinned host key) through rclone; no free-text endpoints. Built-in Generic rsync items only, **copy only**: nothing is deleted on the target and there is no Compress. One run at a time stays; each cloud target has a **time budget** per run (default 6 hours) after which the next run continues. **Acknowledgement:** data that goes to the Internet needs a one-time yes per item, target and source when it comes from `/homeassistant`, or travels over a share without encryption; without it only scheduled runs wait, nothing else is blocked. Items older than the warnings keep running and show as pending. The privacy rule is now: no telemetry; outside connections only to storage endpoints you configure. Detail: design D13. |

## Technical (from the plan review)
- Only the Supervisor Ingress proxy (`172.30.32.2`) may reach the API, plus localhost in dev. No `ports:` are exposed.
- The API returns raw values and message codes with parameters, never preformatted or English-only text. The client formats and translates. Step commands are lists of arguments with secrets redacted.
- Fixtures use a frozen clock (`HOMEBACKUP_FAKE_NOW`, default `2026-11-10T14:09+01:00`, as drawn in the design) so screenshots and tests stay stable.
- HA paths: HA config is `/homeassistant`, the add-on's own config is `/config` (= `/addon_configs/<slug>`), and the other sources are `/backup`, `/media` and `/share`. The source folders are mapped read and write since 0.8.0: HomeBackup only writes to a source during a restore that you confirm.
- Screenshot widths are 1024 (the laptop frame minus the HA sidebar), 820 and 390.
- Live updates use SSE with a heartbeat and event ids, with polling as the fallback. Phase 1a includes a spike on a real HA instance.
- Images: prebuilt multi-arch in CI and published to GHCR, with `image:` in config.yaml from phase 7. Until then the Supervisor builds locally.
