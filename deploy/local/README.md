# Local kind cluster

| script | what it does |
|---|---|
| `up.sh` / `down.sh` | build and deploy the voice-agent (console on :9305) / remove it |
| `postgres-up.sh` | Postgres 16 for the training corpus (localhost:9306; `DATABASE_URL` goes in `.env`) |
| `backup.sh` | `pg_dump` of the corpus + a tar of the app's `/data` volume into `~/voice-agent-backups` (newest 48 of each kept, mode 600) |
| `backup.sh --install` / `--uninstall` | install / remove a launchd job that runs the backup hourly |
| `restore.sh <ts> [--dry-run]`, `restore.sh --list` | restore a backup (asks you to type the namespace name first) |

## Where the data lives, and what loses it

The database and the app's `/data` volume are PersistentVolumes provisioned by kind's local-path storage, and **they live inside the kind node
container** (`platform-local-control-plane`), not on the Mac's disk. Restarting the cluster or Docker keeps them; **`kind delete cluster`, deleting the
node container, or a Docker Desktop reset loses them**. `down.sh` also deletes the namespace and its PVCs.

So the backups are the safety net: take one before anything risky (`deploy/local/backup.sh`), and install the hourly job once
(`deploy/local/backup.sh --install`). Backups are plain files in `~/voice-agent-backups` and contain real customer call data: keep them on this Mac.

Rehearse a restore without touching the live data by pointing it at a scratch namespace (see the header of `restore.sh`).

## After the demo

Move both PVCs to a directory on the Mac (kind `extraMounts` + a hostPath-backed storage class), so the data lives on the Mac's disk directly and survives
`kind delete cluster`. Until then, rely on the backups.
