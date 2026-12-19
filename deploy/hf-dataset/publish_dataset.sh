#!/usr/bin/env bash
# Uploads the ProcessGuard evidence and results to a PRIVATE Hugging Face dataset on your own account.
# Run from the repository root on your Mac:   bash deploy/hf-dataset/publish_dataset.sh
# Make it public later, only when you decide to:   bash deploy/hf-dataset/publish_dataset.sh --public
# Needs a Hugging Face token with WRITE access. It is read from HF_TOKEN if exported, otherwise typed silently;
# it is never printed, saved or put in a URL. Free: storage only, no model calls.
set -euo pipefail
NAME="${DATASET_NAME:-processguard-bsm2-evidence}"
API="https://huggingface.co/api"
PY="$(command -v python3.11 || command -v python3)"
cd "$(cd "$(dirname "$0")/../.." && pwd)"
if [ -z "${HF_TOKEN:-}" ]; then
  printf "Paste your Hugging Face WRITE token (nothing will show), then press Return: "
  read -rs HF_TOKEN; echo
fi
export HF_TOKEN
[ -n "$HF_TOKEN" ] || { echo "No token given, stopping."; exit 1; }
auth=(-H "Authorization: Bearer ${HF_TOKEN}")
WHO="$(curl -sf "${auth[@]}" "$API/whoami-v2")" || { echo "The token was refused by Hugging Face."; exit 1; }
HF_USER="$(printf '%s' "$WHO" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["name"])')"
REPO_ID="$HF_USER/$NAME"

if [ "${1:-}" = "--public" ]; then
  curl -sf -o /dev/null -X PUT "${auth[@]}" -H 'Content-Type: application/json' -d '{"private":false}' \
    "$API/datasets/$REPO_ID/settings" || { echo "Could not change the visibility."; exit 1; }
  echo "Public now: https://huggingface.co/datasets/$REPO_ID"; exit 0
fi

echo "1/3 Creating the PRIVATE dataset $REPO_ID (skipped if it exists)"
code="$(curl -s -o /tmp/pg_ds.json -w '%{http_code}' "${auth[@]}" -H 'Content-Type: application/json' \
  -d "{\"name\":\"$NAME\",\"type\":\"dataset\",\"private\":true}" "$API/repos/create")"
case "$code" in 200|201) echo "    created";; 409) echo "    already exists, updating it";;
  *) echo "    Hugging Face answered $code:"; cat /tmp/pg_ds.json; echo; exit 1;; esac

echo "2/3 Staging the allowlisted files"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
CRED='!f() { echo username=hf; echo "password=$HF_TOKEN"; }; f'
git -c credential.helper= -c credential.helper="$CRED" clone -q "https://huggingface.co/datasets/$REPO_ID" "$WORK/ds"
find "$WORK/ds" -mindepth 1 -maxdepth 1 ! -name .git ! -name .gitattributes -exec rm -rf {} +
bash deploy/hf-dataset/stage_dataset.sh "$WORK/stage"
cp -R "$WORK/stage/." "$WORK/ds/"

echo "3/3 Uploading"
cd "$WORK/ds"
git config user.name >/dev/null || git config user.name "ProcessGuard"
git config user.email >/dev/null || git config user.email "deploy@users.noreply.huggingface.co"
git add -A
if git diff --cached --quiet; then echo "    nothing changed"; else
  git commit -qm "ProcessGuard evidence and results"
  git -c credential.helper= -c credential.helper="$CRED" push -q origin HEAD:main
fi
echo "Done (private): https://huggingface.co/datasets/$REPO_ID"
