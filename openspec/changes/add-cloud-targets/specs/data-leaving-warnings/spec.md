# Spec Delta

## Purpose

Tells the user, and records that they accepted it, when an item's data is about to leave the local network or contains data that is sensitive by location, without ever blocking a backup the user chose.

## ADDED Requirements

### Requirement: Every target is classified as local, LAN or Internet
A drive SHALL be local. A share SHALL be LAN when its host is a private address (RFC 1918 or link-local), a `.local` name or a single-label name, and Internet otherwise. A cloud target SHALL always be Internet.

#### Scenario: Storage Box over SMB
- **WHEN** a share's host is `u123456.your-storagebox.de`
- **THEN** it is classified Internet

#### Scenario: NAS by address
- **WHEN** a share's host is `192.168.1.20`
- **THEN** it is classified LAN

### Requirement: Sources are flagged by location, not by content
A source under `/homeassistant` SHALL be flagged as holding secrets in plain text (`secrets.yaml`, `.storage`, certificates). A source under `/backup` SHALL carry an information line that Home Assistant backups are encrypted only when encryption is on. A source under `/media` or `/share` SHALL carry a privacy note. HomeBackup SHALL NOT claim to know what is inside arbitrary files.

#### Scenario: Config folder to the Internet
- **WHEN** an item with source `/homeassistant` has an Internet target
- **THEN** the editor and the plan preview show the strongest warning, with the remedies (exclude the known secret files, copy HA's encrypted backup tars instead)

### Requirement: Plaintext SMB to an Internet host is a stronger warning
A share classified Internet whose mount options do not include `seal` SHALL show a stronger warning that data crosses the Internet unencrypted, whatever the source is.

#### Scenario: Storage Box without seal
- **WHEN** an SMB share to `uXXXXX.your-storagebox.de` has no `seal` option
- **THEN** the warning says the data travels unencrypted and names `seal`

### Requirement: Warnings are acknowledged once per combination
For an item whose combination of target class and flagged source needs a warning, the user SHALL acknowledge it with a hold-to-confirm. The acknowledgement SHALL be stored in the configuration with its date and SHALL be keyed by (item, target, source), so changing the source or the target asks again.

#### Scenario: Changing the target
- **WHEN** an acknowledged item is pointed at a different Internet target
- **THEN** the warning appears again and needs a new acknowledgement

### Requirement: Nothing the user chose is blocked, and existing backups keep running
Warnings SHALL NOT prevent saving an item or running it manually. A scheduled run of an item whose combination needs a warning and has not been acknowledged SHALL NOT start, and the item SHALL show why, **except** for items that existed before the version that introduced warnings: those SHALL keep running, SHALL show the warning as needing attention, and SHALL be treated as acknowledged-pending until the user acknowledges them.

#### Scenario: New unacknowledged item
- **WHEN** a scheduled new item with a flagged combination has not been acknowledged
- **THEN** its scheduled run does not start and the item says it needs an acknowledgement

#### Scenario: Item from before the upgrade
- **WHEN** an item that already existed and now needs a warning is due
- **THEN** it runs as before and shows the warning as needing attention

### Requirement: The run log says data leaves the network
A run whose target is classified LAN or Internet and whose combination needs a warning SHALL log, before copying, which data goes to which target and that it leaves the network.

#### Scenario: Log line
- **WHEN** a flagged run starts
- **THEN** the log's first lines state the source, the target and that data leaves your network

### Requirement: The Plan preview shows the warning
The Plan preview SHALL show the same warning banner and its acknowledgement state for the item, so the user sees it before a run.

#### Scenario: Preview
- **WHEN** a user opens the preview for a flagged item
- **THEN** the banner and the acknowledgement date, or the lack of one, are shown
