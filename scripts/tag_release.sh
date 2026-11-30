#!/usr/bin/env bash
# Create the annotated bundle and component tags for a release (see docs/releases/tags.md).
# Usage: scripts/tag_release.sh [commit]     (default: HEAD). Tags are local; push them yourself.
set -euo pipefail
commit="${1:-HEAD}"
tags=(
  "v2.4.0|Samvaad 2.4.0"
  "likho-v0.4.0|Samvaad Likho 0.4.0"
  "chuno-v1.1.0|Samvaad Chuno 1.1.0"
  "samjho-v2.3.0|Samvaad Samjho 2.3.0"
  "suno-v0.2.0|Samvaad Suno 0.2.0 (experimental)"
  "engine-v2.4.0|Agent engine 2.4.0"
  "console-v2.4.0|Operator console 2.4.0"
  "script-sop-v12.2.1|Script, SOP family 12.2.1"
  "script-own-v10.6.1|Script, own family 10.6.1"
)
for entry in "${tags[@]}"; do
  git tag -a "${entry%%|*}" -m "${entry#*|}" "$commit"
  echo "tagged ${entry%%|*}"
done
