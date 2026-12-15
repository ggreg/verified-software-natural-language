#!/usr/bin/env bash
# Put an issue or pull request on the project board and set its Status.
# Usage: scripts/board.sh <issue-or-pr-url> <backlog|ready|in-progress|in-review|done>
set -euo pipefail
OWNER=ggreg
PROJECT_NUMBER=7
PROJECT_ID=PVT_kwHOAALpEs4Bv5aC
STATUS_FIELD=PVTSSF_lAHOAALpEs4Bv5aCzht32BA
url=${1:?issue or pull request URL}
case ${2:?status} in
  backlog)     opt=f75ad846 ;;
  ready)       opt=61e4505c ;;
  in-progress) opt=47fc9ee4 ;;
  in-review)   opt=df73e18b ;;
  done)        opt=98236657 ;;
  *) echo "unknown status: $2" >&2; exit 2 ;;
esac
# item-add is idempotent: it returns the existing item when the URL is already on the board.
item=$(gh project item-add "$PROJECT_NUMBER" --owner "$OWNER" --url "$url" --format json --jq .id)
gh project item-edit --project-id "$PROJECT_ID" --id "$item" \
  --field-id "$STATUS_FIELD" --single-select-option-id "$opt" >/dev/null
echo "$url -> $2"
