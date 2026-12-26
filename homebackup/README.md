# HomeBackup

Back up Home Assistant, Immich and media folders to USB drives and network shares (SMB and NFS) with rsync, or to cloud storage with rclone, and see every run from a panel in the sidebar.

- Copies your folders to a target you choose. Targets are USB drives (found by UUID or label) and SMB/NFS shares, which HomeBackup mounts itself, and Cloudflare R2 or a Hetzner Storage Box (copy only, Generic folders only).
- Warns when data leaves your network. Where it is sensitive, scheduled runs wait until you accept.
- Can store an item as one compressed archive (`tar.zst`, latest only, checked by reading it back) instead of a copy, to save space.
- Runs on a schedule, in the Home Assistant time zone, one run at a time. Calls a Home Assistant script when a run ends.
- Presets for Generic folders and for Immich (database dumps first, then the media). You can add your own backup types.
- Shows a plan before it runs (dry run included), a history of runs with their logs, and what needs attention.
- English and Dutch. Follows the Home Assistant theme and language.
- Opens only through Home Assistant (Ingress), for administrators. No telemetry; outside connections only to storage endpoints you configure.

## Privileges

This add-on asks for more than most. They are needed to mount drives and shares, and they lower the add-on's security rating.

| Setting | Why |
|---|---|
| `full_access` and `udev` | See and open the USB block devices to mount them. |
| `SYS_ADMIN` | `mount` and `umount` of the drive or share inside the add-on (under `/mnt/hb/`). |
| `DAC_READ_SEARCH` | Bypasses file read permission checks, so rsync can read files that belong to other users. |
| AppArmor off | The default profile blocks mounting. |
| Maps `homeassistant_config`, `backup`, `media`, `share` (read and write) | The folders that get backed up. They are writable for Restore: HomeBackup only writes to a source during a restore that you confirm (one known limit with untrusted network shares: see the Restore guide in `DOCS.md`). |
| `addon_config` (read and write) | Its own `homebackup.yaml` and your backup types. |
| `homeassistant_api` | Lists your scripts and calls the ones you choose as hooks. |

HomeBackup only runs `mount`, `umount`, `blkid`, `df`, `rsync`, `find`, for compressed items `tar` (which starts `zstd`), and for cloud targets `rclone`, never through a shell. Share passwords and cloud secrets are kept in the add-on's private `/data`, never in `homebackup.yaml` or a log.

## More

[Documentation](DOCS.md) (what each version does, why the privileges, access, privacy) and the [changelog](CHANGELOG.md).
