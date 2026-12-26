# Spec Delta

## Purpose

Lets an item back up to Cloudflare R2 or to a Hetzner Storage Box over SFTP through one guarded transport, without ever letting rclone run an option the policy did not approve, leak a secret, or end a run as "success" when nothing was uploaded.

## ADDED Requirements

### Requirement: A cloud target is a target kind with a provider
A target SHALL be able to have `kind: cloud` with a `provider` of `cloudflare` or `hetzner_storagebox`. `rsync_flags` and `min_free_bytes` SHALL NOT be required for a cloud target. Existing drive and share targets SHALL load and behave unchanged.

#### Scenario: Old config
- **WHEN** a configuration with only drive and share targets is loaded
- **THEN** it loads and runs exactly as before

### Requirement: A Cloudflare target carries its bucket and a write-only key
A Cloudflare target SHALL carry an account id, a jurisdiction (default, EU or FedRAMP), a bucket, an access key id and a write-only secret.

#### Scenario: Valid Cloudflare target
- **WHEN** a Cloudflare target is saved with a well-formed account id, jurisdiction, bucket and key
- **THEN** it is stored, the secret is not returned by any API, and the endpoint shown is the derived one

### Requirement: A Storage Box target carries a pinned host key
A Storage Box target SHALL carry a host, a user, a write-only password, a pinned host key and a base folder, and SHALL connect over SFTP only to that host key.

#### Scenario: Valid Storage Box target
- **WHEN** a Storage Box target is saved with a well-formed host, user, password, host key and base folder
- **THEN** it is stored and the password is not returned by any API

### Requirement: The endpoint is derived and validated, never free text
The endpoint SHALL be derived from the provider and validated against that provider's host pattern; a free-text endpoint SHALL NOT be accepted.

#### Scenario: Endpoint outside the provider's hosts
- **WHEN** a target's host or endpoint does not match its provider's pattern (an IP address, a LAN name, `localhost`, a Supervisor address)
- **THEN** the save is refused with a readable message

### Requirement: The configuration version guards older add-ons
Adding the cloud kind to the configuration model SHALL bump `Config.version`, so an older add-on that cannot read a file holding a cloud target reports that the file was written by a newer version, runs with an empty configuration and does not overwrite the file.

#### Scenario: Downgrade with a cloud target
- **WHEN** an older add-on starts with a configuration that contains a cloud target
- **THEN** it shows the newer-version message, starts nothing, and leaves the file unchanged

### Requirement: Secrets never appear in argv, logs, API responses or the environment
The secret SHALL be stored only in a credentials file under the add-on's data folder created exclusively with mode 0600. At run time the core SHALL write an rclone configuration into the run's temporary folder (exclusive, 0600, removed when the run ends, and swept at start-up) and SHALL pass it only as the value of `--config=`. The secret SHALL NOT appear in any argv, the run log, the plan preview, an API response, the YAML file or a child process's environment.

#### Scenario: Run log and preview
- **WHEN** a cloud run completes
- **THEN** neither the log, the preview nor any API response contains the secret, and the argv shows the configuration placeholder, not its content

#### Scenario: File mode
- **WHEN** the credentials file or the run's configuration file is created
- **THEN** it exists with mode 0600 from creation, never wider, and creation fails rather than reuse an existing file

### Requirement: rclone options are validated default-deny
Every rclone invocation SHALL pass `rclone_error`, which accepts only an allow-list of subcommands (`copy`, `lsf`, `touch`, `deletefile`) and options (valued options written with `=`), refuses every other option and any connection string, and bounds the numeric options it accepts (`--max-duration`). It SHALL never accept `-L` or `--copy-links`.

#### Scenario: Option that runs a program or writes elsewhere
- **WHEN** an rclone argv contains an option that runs a program, starts a server, writes a file to a chosen path or reads configuration from the environment
- **THEN** the plan is refused

### Requirement: rclone operands are parsed strictly
The remote name SHALL be chosen by the core, never by the user. The source SHALL be an absolute path inside the item's real source. The destination SHALL be exactly `<remote>:<bucket or base folder>/<prefix>` with validated segments (no empty, `.` or `..` segment, no leading or trailing slash, no local path).

#### Scenario: Destination that is not a remote path
- **WHEN** the destination is a local path, a connection string such as `:s3:bucket`, or contains `..`
- **THEN** the plan is refused

#### Scenario: Symlink source
- **WHEN** the item's source resolves outside the mapped source roots
- **THEN** the plan is refused

#### Scenario: Link inside the source
- **WHEN** the source contains a symbolic link
- **THEN** rclone does not follow it and nothing is read through it

### Requirement: rclone runs with a minimal environment
rclone SHALL run with an allow-listed environment containing only what it needs (`PATH` and a throwaway `HOME`). The child's environment SHALL NOT contain `SUPERVISOR_TOKEN` or any `RCLONE_*` variable. The image SHALL contain the CA certificates needed for TLS.

#### Scenario: Environment of the child
- **WHEN** a cloud run starts rclone
- **THEN** the recorded environment of the child holds neither `SUPERVISOR_TOKEN` nor any `RCLONE_*` variable

### Requirement: A cloud run never ends as success without uploading
A cloud plan has no mount and no unmount. The runner SHALL execute the copy step and SHALL decide the plan's end by step roles, not by position. rclone exit 0 SHALL be Success; exits that mean "partial, the next run continues" (including the time budget being reached) SHALL be Warning; every other exit SHALL be Failure. Progress and totals SHALL come from rclone's JSON statistics, and raw statistics lines SHALL NOT clutter the log.

#### Scenario: Copy step runs
- **WHEN** a cloud plan is run
- **THEN** its copy step is executed and its result decides the run, even though the plan has no unmount step

#### Scenario: Time budget reached
- **WHEN** the run reaches its time budget and rclone exits with the "maximum duration reached" code
- **THEN** the run ends as Warning, objects in flight were allowed to finish, and the next run continues the upload

### Requirement: Cloud items are copy-only
An item on a cloud target SHALL copy new and changed files and SHALL NOT delete anything from the target. `delete` on an item with a cloud target SHALL be refused with a readable message, and so SHALL `compress`.

#### Scenario: Delete refused
- **WHEN** an item with `delete` on is saved with a cloud target
- **THEN** the save is refused and the message says cloud targets are copy-only

### Requirement: Only built-in Generic items run on cloud targets
Items of the built-in `rsync` type SHALL run on cloud targets. Items of other types (Immich and user types) SHALL be refused with a readable message that names the type and the transport.

#### Scenario: Immich on a cloud target
- **WHEN** an Immich item is saved with a cloud target
- **THEN** the save is refused with a message that this combination is not supported yet

### Requirement: A time budget protects the queue
A cloud target SHALL have a run time budget (default six hours, adjustable), applied as `--max-duration` with a soft cut-off. A first upload that exceeds it SHALL end as Warning and continue on the next run.

#### Scenario: First upload larger than the budget
- **WHEN** an item's first upload does not finish within the budget
- **THEN** the run ends as Warning, other queued runs start afterwards, and the next run uploads the rest

### Requirement: Test target works without a mount
Test target for a cloud target SHALL list the target folder, write a probe object, and delete it, using the rclone policy, and SHALL report in readable messages a bad key, a missing bucket or folder, a refused host key, a signature or clock error, and an unreachable host. It SHALL NOT report a free-space figure and SHALL NOT use a real run's mount point (there is none).

#### Scenario: Wrong key
- **WHEN** Test target is pressed with a wrong access key
- **THEN** the result says the credentials were refused, without revealing the secret

#### Scenario: Unknown host key
- **WHEN** the Storage Box presents a host key that differs from the pinned one
- **THEN** the test fails with a message about the host key and no data is sent

### Requirement: Cloud targets have no network probe in the status check
The status of a cloud target SHALL be reported as OK without opening a connection, so listing targets or scheduling a due item does not contact the provider. An unreachable provider SHALL show up as a fast, readable failure of the run.

#### Scenario: Page load
- **WHEN** the Targets page loads with a cloud target configured
- **THEN** no connection to the provider is made

### Requirement: Overlap is judged by bucket or folder and prefix
The overlap check SHALL compare cloud destinations by (endpoint or host, bucket or base folder) first and prefix second, regardless of target ids, and SHALL treat names as case-sensitive.

#### Scenario: Two targets, one bucket
- **WHEN** two targets point at the same bucket with different ids and two items use the same prefix
- **THEN** the overlap check reports them as sharing a destination

### Requirement: Restore works from a cloud target
The restore action of `add-restore` SHALL work for items on a cloud target: rclone SHALL write only into an empty staging folder owned by the add-on, fetching from the item's remote prefix what differs from the item's source, and the staging folder SHALL be applied to the source by the same restore engine, with the same link checks, dry run, hold-to-confirm and undo folder. rclone SHALL NOT write into an item's source. Object names SHALL be treated as untrusted.

#### Scenario: Cloud item restored
- **WHEN** a restore is confirmed for an item on a cloud target
- **THEN** its files are copied back to its source, replaced files are in the undo folder, and nothing is deleted

#### Scenario: Hostile object name
- **WHEN** the bucket holds an object whose name contains `..` or an absolute path
- **THEN** nothing is written outside the item's source root and the undo folder

### Requirement: The privacy rule is reworded, not ignored
DOCS (Privacy), the OpenSpec project context and the ROADMAP rules SHALL say there is no telemetry and that outside connections go only to storage endpoints the user configured.

#### Scenario: Reading the rules
- **WHEN** a user reads the Privacy section
- **THEN** it names cloud targets as the only outside connections, and says HomeBackup itself sends nothing else
