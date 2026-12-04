#!/usr/bin/env bash
# Copy the committed playbook (playbooks/deepdive/) to Drive gdrive:playbook/, with VERSION.txt saying which
# commit it is. Copies only (rclone copy): nothing on Drive is deleted. Refuses if the playbook has
# uncommitted edits, so the Drive copy is always a committed version.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
if [ -n "$(git status --porcelain -- playbooks/deepdive)" ]; then
  echo "playbooks/deepdive has uncommitted changes: commit them first" >&2; exit 1
fi
tmp="$(mktemp -d)"
cp -r playbooks/deepdive/. "$tmp/"
{ echo "commit $(git rev-parse HEAD)"; echo "branch $(git rev-parse --abbrev-ref HEAD)"
  echo "committed $(git log -1 --format=%cI -- playbooks/deepdive)"; echo "copied $(date -u +%Y-%m-%dT%H:%MZ)"; } > "$tmp/VERSION.txt"
rclone copy "$tmp" gdrive:playbook
rm -rf "$tmp"
echo "playbook copied to gdrive:playbook ($(git rev-parse --short HEAD))"
