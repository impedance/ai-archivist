#!/bin/bash
# Smoke: clean (AC01) or kept-data run: health -> upload -> review -> approve
# -> archive -> persistence (AC05-AC07).
# By default RESETS the local volume (clean-room check). Use --keep-data to skip.
set -euo pipefail
KEEP=""
[ "${1:-}" = "--keep-data" ] && KEEP=1
BASE="${BASE:-http://localhost:8080}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if [ -z "$KEEP" ]; then
  echo "== clean-room reset (docker compose down -v, up --build) =="
  docker compose down -v >/dev/null 2>&1 || true
  docker compose up -d --build >/dev/null
  sleep 10
fi

echo "== health =="
curl -sf "$BASE/healthz"; echo

echo "== upload =="
for f in fixtures/contract.docx fixtures/act_scan.png; do
  [ -f "$f" ] || { echo "missing $f — run: .venv/bin/python scripts/make_fixtures.py"; exit 1; }
done
UPLOAD_OUT="$TMP/upload.json"
curl -sf -F "files=@fixtures/contract.docx" -F "files=@fixtures/act_scan.png" "$BASE/api/documents" -o "$UPLOAD_OUT"
cat "$UPLOAD_OUT"; echo
ID="$(python3 -c "import json;print(json.load(open('$UPLOAD_OUT'))['accepted'][0]['id'])")"
echo "ID=$ID"

echo "== wait for review (60s) =="
for i in $(seq 1 30); do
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
curl -sf "$BASE/api/documents/$ID/files/content" | head -c 300; echo

echo "== restart persistence =="
docker compose restart app worker >/dev/null
sleep 6
curl -sf "$BASE/api/documents/$ID" | python3 -c "import json,sys;d=json.load(sys.stdin);assert d['status']=='archived', d['status'];print('persistence OK')"
curl -sf "$BASE/api/index.json" | python3 -c "import json,sys;assert any(e['id']=='$ID' for e in json.load(sys.stdin));print('index links valid')"
echo "SMOKE PASS"
