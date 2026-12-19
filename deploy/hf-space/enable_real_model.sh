#!/usr/bin/env bash
# Switches the public demo Space to the real, selected model, with its own spending cap, then republishes it.
# Run from the repository root on your Mac, after tools/finalize_model.sh:   bash deploy/hf-space/enable_real_model.sh
#
# You will paste two tokens, nothing shows and neither is printed, saved or put in a URL:
#   1. your WRITE token (the one publish.sh uses), to change the Space's settings and upload the code;
#   2. a separate INFERENCE token for the Space to call the model with. Make it at
#      huggingface.co/settings/tokens as "Fine-grained" with only "Make calls to Inference Providers" ticked,
#      so the Space never holds a token that can change your account.
# The Space stores the inference token as its secret HF_TOKEN. It sets PG_LLM_MODE=hf and PG_DEPLOYMENT_CAP_USD
# (default 5 USD): every paid call is reserved against that cap first and the Space falls back to the rules-only
# interpreter when it is reached. The cap is counted from the Space's last restart (its storage is not kept),
# so a restart allows another 5 USD at most. To switch the real model off again: bash deploy/hf-space/enable_real_model.sh --off
set -euo pipefail
SPACE_NAME="${SPACE_NAME:-processguard}"
CAP="${PG_DEMO_CAP_USD:-5}"
API="https://huggingface.co/api"
PY="$(command -v python3.11 || command -v python3)"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
OFF=0; [ "${1:-}" = "--off" ] && OFF=1

if [ $OFF -eq 0 ]; then
  SEL="$("$PY" -c 'from processguard import model_config as m; print(m.SELECTED or "")')"
  [ -n "$SEL" ] || { echo "No model is selected yet. Run: bash tools/finalize_model.sh first."; exit 1; }
  echo "Selected model: $SEL   demo cap: $CAP USD"
fi

if [ -z "${HF_TOKEN:-}" ]; then
  printf "Paste your Hugging Face WRITE token (nothing will show), then press Return: "
  read -rs HF_TOKEN; echo
fi
export HF_TOKEN
[ -n "$HF_TOKEN" ] || { echo "No token given, stopping."; exit 1; }
auth=(-H "Authorization: Bearer ${HF_TOKEN}")
WHO="$(curl -sf "${auth[@]}" "$API/whoami-v2")" || { echo "The write token was refused by Hugging Face."; exit 1; }
HF_USER="$(printf '%s' "$WHO" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["name"])')"
REPO_ID="$HF_USER/$SPACE_NAME"

setvar() {  # key value
  "$PY" -c 'import json,sys; print(json.dumps({"key": sys.argv[1], "value": sys.argv[2]}))' "$1" "$2" \
    | curl -sf -o /dev/null "${auth[@]}" -H 'Content-Type: application/json' -d @- "$API/spaces/$REPO_ID/variables" \
    || { echo "    Could not set $1."; exit 1; }
}

if [ $OFF -eq 1 ]; then
  echo "Switching the Space back to the rules-only interpreter"
  setvar PG_LLM_MODE mock
  curl -sf -o /dev/null -X POST "${auth[@]}" "$API/spaces/$REPO_ID/restart" || true
  echo "Done. The Space restarts with no paid calls."
  exit 0
fi

printf "Paste the separate INFERENCE token for the Space (nothing will show), then press Return: "
read -rs PG_INFER_TOKEN; echo
[ -n "$PG_INFER_TOKEN" ] || { echo "No inference token given, stopping."; exit 1; }
[ "$PG_INFER_TOKEN" != "$HF_TOKEN" ] || { echo "That is the write token. Make a separate fine-grained inference token."; exit 1; }
curl -sf -o /dev/null -H "Authorization: Bearer ${PG_INFER_TOKEN}" "$API/whoami-v2" \
  || { echo "The inference token was refused by Hugging Face."; exit 1; }
export PG_INFER_TOKEN

echo "1/3 Storing the inference token as the Space secret HF_TOKEN"
"$PY" -c 'import json,os; print(json.dumps({"key": "HF_TOKEN", "value": os.environ["PG_INFER_TOKEN"],
  "description": "Inference-only token for the ProcessGuard demo"}))' \
  | curl -sf -o /dev/null "${auth[@]}" -H 'Content-Type: application/json' -d @- "$API/spaces/$REPO_ID/secrets" \
  || { echo "    Could not store the secret."; exit 1; }
unset PG_INFER_TOKEN

echo "2/3 Setting PG_LLM_MODE=hf and PG_DEPLOYMENT_CAP_USD=$CAP"
setvar PG_LLM_MODE hf
setvar PG_DEPLOYMENT_CAP_USD "$CAP"

echo "3/3 Republishing the code with the selected model"
bash deploy/hf-space/publish.sh
ORIGIN="https://$(printf '%s-%s' "$HF_USER" "$SPACE_NAME" | tr 'A-Z_.' 'a-z--').hf.space"
curl -s "$ORIGIN/healthz" | "$PY" -c 'import json,sys; d=json.load(sys.stdin)
print("Model in use:", d.get("provider"), d.get("model") or "", "| note:", d.get("provider_note") or "none")'
