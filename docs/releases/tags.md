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

Create them on the release commit with `scripts/tag_release.sh`, then push with `git push origin --tags`.

Scripts under `content/` and the operator console are not tagged. Scripts carry their own `script_version` and changelog, and the console version is in `console/package.json`.
