# Release tags for 2.4.0

The bundle tag is `v2.4.0`. Component tags use `<component>-v<version>` and point at the same commit as the bundle.

| Tag | Component |
|---|---|
| `v2.4.0` | Samvaad bundle |
| `likho-v0.4.0` | Samvaad Likho (writer) |
| `chuno-v1.1.0` | Samvaad Chuno (chooses) |
| `samjho-v2.3.0` | Samvaad Samjho (understands) |
| `suno-v0.2.0` | Samvaad Suno (listens, experimental) |
| `engine-v2.4.0` | Agent engine |
| `console-v2.4.0` | Operator console |
| `script-sop-v12.2.1` | Script: SOP family (`content/v9/`) |
| `script-own-v10.6.1` | Script: own family (`content/v10_own/`) |

Create them on the release commit with `scripts/tag_release.sh`, then push with `git push origin --tags`.

Scripts under `content/` are not tagged. They carry their own `script_version` and changelog in the repo.
