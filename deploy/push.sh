#!/usr/bin/env bash
# Release and deploy. Only a commit that is pushed to main and passed CI goes live, copied from git (never
# uncommitted edits). After a good deploy it is tagged vYYYY.MM.DD.N and published as a GitHub Release.
# Builds only our own services, without attestations (they change the image ID on every build and force a restart):
# rebuilding the simulator would restart it and cut every charging session. Never copies .env or server data.
set -euo pipefail
HOST="${TRUCKROLL_SERVER:?set TRUCKROLL_SERVER, e.g. deploy@your-server}"
WORKFLOWS=(ci supply-chain)
CI_WAIT_S=1200
cd "$(dirname "$0")/.."

[ -z "$(git status --porcelain)" ] || { echo "uncommitted changes: commit and push first" >&2; exit 1; }
git fetch -q origin main
SHA=$(git rev-parse HEAD)
[ "$SHA" = "$(git rev-parse origin/main)" ] || { echo "HEAD is not origin/main: push (or pull) first" >&2; exit 1; }

for wf in "${WORKFLOWS[@]}"; do
  waited=0
  while :; do
    state=$(gh run list --workflow "$wf.yml" --commit "$SHA" --json status,conclusion --jq '.[0] | "\(.status) \(.conclusion)"')
    case "$state" in
      "completed success") echo "$wf: passed on ${SHA:0:7}"; break ;;
      completed*) echo "$wf failed on ${SHA:0:7} ($state): not deploying" >&2; exit 1 ;;
    esac
    [ "$waited" -lt "$CI_WAIT_S" ] || { echo "$wf not finished after $((CI_WAIT_S / 60)) min: not deploying" >&2; exit 1; }
    echo "$wf: ${state:-not started yet}, waiting…"
    sleep 15; waited=$((waited + 15))
  done
done

SRC=$(mktemp -d)
trap 'rm -rf "$SRC"' EXIT
git archive "$SHA" | tar -x -C "$SRC"
rsync -az --delete --exclude '.env*' --exclude observability/data "$SRC/" "$HOST:/opt/truckroll/"
ssh "$HOST" 'cd /opt/truckroll && C="docker compose -f compose.yaml -f compose.server.yaml" &&
  BUILDX_NO_DEFAULT_ATTESTATIONS=1 $C build control csms && $C up -d --remove-orphans &&
  $C exec -T caddy caddy reload --config /etc/caddy/conf/Caddyfile'

if TAG=$(git tag --points-at "$SHA" | grep -m1 '^v'); then
  echo "redeployed ${SHA:0:7}, already released as $TAG"
  exit 0
fi
DAY=$(date +%Y.%m.%d)
N=$(( $(git tag -l "v$DAY.*" | wc -l) + 1 ))
TAG="v$DAY.$N"
PREV=$(git describe --tags --abbrev=0 --match 'v*' "$SHA" 2>/dev/null || true)
RANGE=${PREV:+$PREV..}$SHA
NOTES=$(git log -n 40 --pretty='- %s' "$RANGE")  # not `| head`: with pipefail its early exit aborts the script
COUNT=$(git rev-list --count "$RANGE")
[ "$COUNT" -le 40 ] || NOTES="$NOTES"$'\n'"- and $((COUNT - 40)) earlier commits"
git tag -a "$TAG" -m "Release $TAG" "$SHA"
git push -q origin "$TAG"
gh release create "$TAG" --title "$TAG" --notes "Deployed to the live server.${PREV:+ Changes since $PREV:}"$'\n\n'"$NOTES" >/dev/null
echo "deployed and released $TAG (${SHA:0:7})"
