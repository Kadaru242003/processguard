#!/usr/bin/env bash
# Publishes the ProcessGuard public demo as a PUBLIC Hugging Face Docker Space on your own account.
# Run from the repository root on your Mac:   bash deploy/hf-space/publish.sh
# Needs: git, curl, python3, and a Hugging Face token with WRITE access (huggingface.co/settings/tokens).
# The token is read from HF_TOKEN if already exported, otherwise typed silently here. It is never printed,
# written to disk or put in a URL. This script sets no secrets. Until deploy/hf-space/enable_real_model.sh is run,
# the Space runs the rules-only (mock) interpreter.
set -euo pipefail
SPACE_NAME="${SPACE_NAME:-processguard}"
API="https://huggingface.co/api"
PY="$(command -v python3.11 || command -v python3)"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

if [ -z "${HF_TOKEN:-}" ]; then
  printf "Paste your Hugging Face WRITE token (nothing will show), then press Return: "
  read -rs HF_TOKEN; echo
fi
export HF_TOKEN
[ -n "$HF_TOKEN" ] || { echo "No token given, stopping."; exit 1; }
auth=(-H "Authorization: Bearer ${HF_TOKEN}")
json() { "$PY" -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

echo "1/6 Checking the token"
WHO="$(curl -sf "${auth[@]}" "$API/whoami-v2")" || { echo "The token was refused by Hugging Face."; exit 1; }
HF_USER="$(printf '%s' "$WHO" | json 'd["name"]')"
ROLE="$(printf '%s' "$WHO" | json '(d.get("auth") or {}).get("accessToken",{}).get("role","")')"
[ "$ROLE" = "read" ] && { echo "This token is read-only. Make a WRITE token and run this again."; exit 1; }
REPO_ID="$HF_USER/$SPACE_NAME"
HOST="$(printf '%s-%s' "$HF_USER" "$SPACE_NAME" | tr 'A-Z_.' 'a-z--')"
ORIGIN="https://$HOST.hf.space"
echo "    Space: $REPO_ID  ->  $ORIGIN"

echo "2/6 Creating the public Space (skipped if it exists)"
code="$(curl -s -o /tmp/pg_create.json -w '%{http_code}' "${auth[@]}" -H 'Content-Type: application/json' \
  -d "{\"name\":\"$SPACE_NAME\",\"type\":\"space\",\"private\":false,\"sdk\":\"docker\"}" "$API/repos/create")"
case "$code" in 200|201) echo "    created";; 409) echo "    already exists, updating it";;
  403) echo "    Hugging Face refused (403). This token cannot create repos. Make a token of type Write"
       echo "    at huggingface.co/settings/tokens (or give a fine-grained token write access to your repos) and run again."; exit 1;;
  *) echo "    Hugging Face answered $code:"; cat /tmp/pg_create.json; echo; exit 1;; esac

echo "3/6 Setting PG_PUBLIC_ORIGIN"
curl -sf -o /dev/null "${auth[@]}" -H 'Content-Type: application/json' \
  -d "{\"key\":\"PG_PUBLIC_ORIGIN\",\"value\":\"$ORIGIN\"}" "$API/spaces/$REPO_ID/variables" \
  || { echo "    Could not set the variable."; exit 1; }

echo "4/6 Staging the allowlisted files"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
bash deploy/hf-space/stage.sh "$WORK/stage" >/dev/null
CRED='!f() { echo username=hf; echo "password=$HF_TOKEN"; }; f'
git -c credential.helper= -c credential.helper="$CRED" clone -q "https://huggingface.co/spaces/$REPO_ID" "$WORK/space"
find "$WORK/space" -mindepth 1 -maxdepth 1 ! -name .git ! -name .gitattributes -exec rm -rf {} +
cp -R "$WORK/stage/." "$WORK/space/"

echo "5/6 Uploading"
cd "$WORK/space"
git config user.name >/dev/null || git config user.name "ProcessGuard deploy"
git config user.email >/dev/null || git config user.email "deploy@users.noreply.huggingface.co"
git add -A
if git diff --cached --quiet; then echo "    nothing changed"; else
  git commit -qm "ProcessGuard public demo"
  git -c credential.helper= -c credential.helper="$CRED" push -q origin HEAD:main
fi

echo "6/6 Waiting for the Space to build (up to 15 minutes)"
for i in $(seq 1 90); do
  stage="$(curl -s "${auth[@]}" "$API/spaces/$REPO_ID/runtime" | json 'd.get("stage","?")' 2>/dev/null || echo '?')"
  case "$stage" in
    RUNNING) break;;
    BUILD_ERROR|RUNTIME_ERROR|CONFIG_ERROR) echo "    Space stopped with $stage. Open https://huggingface.co/spaces/$REPO_ID?logs=build"; exit 1;;
  esac
  sleep 10
done
health="$(curl -s "$ORIGIN/healthz" | json '"ok" if d.get("status")=="ok" and d.get("public_demo") else "not ready"' 2>/dev/null || echo 'not ready')"
page="$(curl -s -o /dev/null -w '%{http_code}' "$ORIGIN/")"
echo
echo "Space stage: $stage   health: $health   home page: $page"
echo "Live demo: $ORIGIN"
