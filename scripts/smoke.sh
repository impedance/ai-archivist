#!/bin/bash
# Smoke: isolated test project (AC01, AC05-AC07).
#
# Isolation contract (v0.2 safety checkpoint, issue #1):
#   - DEFAULT run uses an independent Compose project (aiarch-test-<random>),
#     its own volume and its own port (18080).
#   - It NEVER touches the live project/volume (ai-archivist_aiarch-data).
#   - Live archive+inbox fingerprint is taken BEFORE and AFTER; any
#     change aborts with FAIL (volatile /state excluded: heartbeat/WAL).
#   - Only fixtures/ are uploaded; no real documents, no external calls.
#   - Cleanup (`down -v`) removes ONLY the test volume. There is no flag
#     that resets the live volume — not even explicit clean mode.
# Usage:
#   scripts/smoke.sh              # isolated run, cleanup afterwards
#   scripts/smoke.sh --keep-data  # leave test stack up for debugging
set -euo pipefail

if [ -n "${TEST_PROJECT:-}" ]; then
  echo "REFUSAL: TEST_PROJECT is allocated by smoke" >&2
  exit 1
fi
TEST_PROJECT="aiarch-test-$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
TEST_PORT="${TEST_PORT:-18080}"
LIVE_PROJECT="ai-archivist"
LIVE_VOL="ai-archivist_aiarch-data"
EXPECTED_BASE="http://127.0.0.1:${TEST_PORT}"
export NO_PROXY="127.0.0.1,localhost" no_proxy="127.0.0.1,localhost"
if [ "${BASE:-$EXPECTED_BASE}" != "$EXPECTED_BASE" ]; then
  echo "REFUSAL: BASE must equal the isolated test URL ($EXPECTED_BASE)" >&2
  exit 1
fi
BASE="$EXPECTED_BASE"
TMP="$(mktemp -d)"
STARTED=0
KEEP=0
cleanup() {
  local status=$?
  if [ "$STARTED" = 1 ] && [ "$KEEP" = 0 ]; then
    docker compose -f compose.yaml -f compose.smoke.yaml -p "$TEST_PROJECT" down -v >&2 || status=1
  fi
  rm -rf "$TMP"
  exit "$status"
}
trap cleanup EXIT
# Use a single known local daemon for inspection, lifecycle and cleanup.
unset DOCKER_CONTEXT
export DOCKER_HOST=unix:///var/run/docker.sock

if [ "$TEST_PROJECT" = "$LIVE_PROJECT" ]; then
  echo "REFUSAL: TEST_PROJECT must not be the live project ($LIVE_PROJECT)" >&2
  exit 1
fi
if [ "$TEST_PORT" = "8080" ]; then
  echo "REFUSAL: TEST_PORT must not be the live port 8080" >&2
  exit 1
fi

# Which volume will the test project actually mount? Compose prefixes the
# top-level volume key with the project name: <project>_aiarch-data.
# Prove it is not the live volume — before (by name) and after up (inspect).
TEST_VOL="${TEST_PROJECT}_aiarch-data"
echo "== isolation: test volume=[$TEST_VOL] live volume=[$LIVE_VOL] =="
if [ "$TEST_VOL" = "$LIVE_VOL" ]; then
  echo "REFUSAL: test project would mount the live volume" >&2
  exit 1
fi

fingerprint_live() {
  local existing
  existing="$(docker volume ls -q --filter "name=^${LIVE_VOL}$")"
  if [ -z "$existing" ]; then
    echo "LIVE_VOLUME_ABSENT" > "$1"
    return
  fi
  docker volume inspect "$LIVE_VOL" >/dev/null
  docker run --rm --mount "type=volume,src=$LIVE_VOL,dst=/live,readonly" alpine \
    sh -ec 'find /live/archive /live/inbox -type f -exec sha256sum {} + > /tmp/hashes; sort /tmp/hashes' > "$1"
}

echo "== live fingerprint (before) =="
fingerprint_live "$TMP/live_before.txt"
wc -l < "$TMP/live_before.txt"

# Do not claim an existing project or volume, even in the unlikely event of a collision.
EXISTING_CONTAINERS="$(docker ps -aq --filter "label=com.docker.compose.project=$TEST_PROJECT")"
[ -z "$EXISTING_CONTAINERS" ] || { echo "REFUSAL: project exists" >&2; exit 1; }
EXISTING_VOLUMES="$(docker volume ls -q --filter "name=^${TEST_VOL}$")"
[ -z "$EXISTING_VOLUMES" ] || { echo "REFUSAL: volume exists" >&2; exit 1; }
echo "== test stack up (project=$TEST_PROJECT, port=$TEST_PORT) =="
STARTED=1
APP_PORT="$TEST_PORT" docker compose -f compose.yaml -f compose.smoke.yaml -p "$TEST_PROJECT" up -d --build >/dev/null
echo "== verify mounted volume is the test one =="
MOUNTED="$(docker inspect "$TEST_PROJECT-app-1" --format '{{range .Mounts}}{{.Name}} {{end}}')"
echo "mounted: $MOUNTED"
case "$MOUNTED" in
  *"$LIVE_VOL"*) echo "REFUSAL: test container mounts live volume" >&2; exit 1;;
  *"$TEST_VOL"*) echo "mount OK";;
  *) echo "REFUSAL: unexpected mount [$MOUNTED]" >&2; exit 1;;
esac
sleep 12

echo "== health =="
curl -sf "$BASE/healthz"; echo

echo "== upload (fixtures only) =="
for f in fixtures/contract.docx fixtures/act_scan.png; do
  [ -f "$f" ] || { echo "missing $f — run: .venv/bin/python scripts/make_fixtures.py"; exit 1; }
done
UPLOAD_OUT="$TMP/upload.json"
curl -sf -F "files=@fixtures/contract.docx" -F "files=@fixtures/act_scan.png" "$BASE/api/documents" -o "$UPLOAD_OUT"
cat "$UPLOAD_OUT"; echo
ID="$(python3 -c "import json;print(json.load(open('$UPLOAD_OUT'))['accepted'][0]['id'])")"
echo "ID=$ID"

echo "== wait for review (60s) =="
ST=""
for _ in $(seq 1 30); do
  ST="$(curl -sf "$BASE/api/documents/$ID" | python3 -c "import json,sys;print(json.load(sys.stdin)['status'])")"
  echo "status=$ST"
  [ "$ST" = "awaiting_review" ] && break
  [ "$ST" = "failed" ] && { echo "doc failed"; curl -sf "$BASE/api/documents/$ID"; exit 1; }
  sleep 2
done
[ "$ST" = "awaiting_review" ] || { echo "TIMEOUT waiting awaiting_review"; exit 1; }

echo "== approve to finance =="
curl -sf -X POST "$BASE/api/documents/$ID/approve" -H 'Content-Type: application/json' \
  -d '{"category_id":"finance","title":"Smoke test","summary":"smoke"}'; echo

echo "== index contains doc =="
curl -sf "$BASE/api/index.json" | python3 -c "import json,sys;idx=json.load(sys.stdin);assert any(e['id']=='$ID' and e['category']=='finance' for e in idx), 'not in index';print('index OK:',len(idx),'entries')"

echo "== download content =="
curl -sf "$BASE/api/documents/$ID/files/content" > "$TMP/content.md"
head -c 300 "$TMP/content.md"; echo
curl -sf "$BASE/api/documents/$ID/files/original" > "$TMP/original"
cmp fixtures/contract.docx "$TMP/original"
echo "original bytes unchanged: OK"

echo "== restart persistence (test project only) =="
docker compose -f compose.yaml -f compose.smoke.yaml -p "$TEST_PROJECT" restart app worker >/dev/null
sleep 6
curl -sf "$BASE/api/documents/$ID" | python3 -c "import json,sys;d=json.load(sys.stdin);assert d['status']=='archived', d['status'];print('persistence OK')"
curl -sf "$BASE/api/index.json" | python3 -c "import json,sys;assert any(e['id']=='$ID' for e in json.load(sys.stdin));print('index links valid')"

echo "== live fingerprint (after) — must be unchanged =="
fingerprint_live "$TMP/live_after.txt"
if ! diff -q "$TMP/live_before.txt" "$TMP/live_after.txt" >/dev/null; then
  echo "FAIL: live volume changed during isolated run!" >&2
  diff "$TMP/live_before.txt" "$TMP/live_after.txt" | head -n 20 >&2
  exit 1
fi
echo "live archive untouched: OK ($(wc -l < "$TMP/live_after.txt") files, identical hash list)"

if [ "${1:-}" = "--keep-data" ]; then
  KEEP=1
  echo "SMOKE PASS (test stack left up: $TEST_PROJECT on :$TEST_PORT)"
else
  echo "== cleanup test project only =="
  echo "SMOKE PASS (cleanup on exit)"
fi
