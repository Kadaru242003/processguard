#!/usr/bin/env bash
# Checks this repository before it goes on GitHub. Checking is all it does unless you ask for a publish in full.
#
#   bash deploy/github/publish_repo.sh            CHECK ONLY. Reads; writes no file, changes no Git state, contacts nothing.
#   bash deploy/github/publish_repo.sh --check    the same
#   bash deploy/github/publish_repo.sh --go --heldout=publish
#       PUBLISH. Runs the same check, then asks you to type the repository name, then pushes the current commit to main.
#       It commits nothing itself: the working tree must be clean. Needs the GitHub CLI (gh) signed in to that account.
#
# Any other arguments, or a mix of the two modes, stop before anything runs.
# The check (release_scan.py) does not search the text of the held-out questions file, and says so; it verifies that file's hash.
# --heldout=publish says you accept that publishing the history publishes those questions and answers.
# Exit code: 0 passed (or published), 1 a problem was found or the publish was stopped, 2 wrong use or a check could not run.
set -euo pipefail
usage() { echo "Usage: publish_repo.sh [--check]   or   publish_repo.sh --go --heldout=publish" >&2; echo "Nothing was run." >&2; exit 2; }
case "$#:$*" in
  "0:"|"1:--check") MODE=check;;
  "2:--go --heldout=publish"|"2:--heldout=publish --go") MODE=publish;;
  *) usage;;
esac
cd "$(cd "$(dirname "$0")/../.." && pwd)"
OWNER="${GH_OWNER:-Kadaru242003}"
NAME="${GH_REPO:-processguard}"
export GIT_OPTIONAL_LOCKS=0
PY="$(command -v python3.11 || command -v python3)" || { echo "CHECK DID NOT RUN: Python 3 was not found." >&2; exit 2; }
HEAD_ID="$(git rev-parse --verify HEAD 2>/dev/null)" || { echo "CHECK DID NOT RUN: not a Git repository, or no commit." >&2; exit 2; }

if [ "$MODE" = check ]; then echo "MODE: CHECK ONLY. Nothing will be changed or sent."; else echo "MODE: PUBLISH to github.com/$OWNER/$NAME. The check comes first."; fi
echo "Commit: $HEAD_ID"
code=0; "$PY" -I -B deploy/github/release_scan.py || code=$?
case "$code" in
  0) ;;
  1) echo "CHECK FOUND PROBLEMS. Nothing was changed or sent."; exit 1;;
  *) echo "CHECK INCOMPLETE: something could not be checked, so this is not a pass. Nothing was changed or sent."; exit 2;;
esac
echo "CHECK PASSED. Nothing was changed or sent."
[ "$MODE" = publish ] || exit 0

stop() { echo "Stopping: $*. Nothing was sent."; exit 1; }
DIRTY="$(git status --porcelain)" || stop "git status failed"
[ -z "$DIRTY" ] || stop "the working tree has uncommitted changes; commit them yourself first"
command -v gh >/dev/null || stop "the GitHub CLI is not installed (brew install gh, then gh auth login)"
WHO="$(gh api user --jq .login)" || stop "the GitHub CLI is not signed in (gh auth login)"
[ "$WHO" = "$OWNER" ] || stop "gh is signed in to another account, not $OWNER"
URL="https://github.com/$OWNER/$NAME.git"
gh repo view "$OWNER/$NAME" >/dev/null || stop "github.com/$OWNER/$NAME was not found; create it yourself first"
echo; echo "This pushes commit $HEAD_ID to main on github.com/$OWNER/$NAME."
printf 'Type %s to publish, anything else to stop: ' "$OWNER/$NAME"
read -r ANSWER || ANSWER=""
[ "$ANSWER" = "$OWNER/$NAME" ] || stop "not confirmed"
[ "$(git rev-parse HEAD)" = "$HEAD_ID" ] || stop "the current commit changed during the check"
git push "$URL" "$HEAD_ID:refs/heads/main"   # never forced: GitHub refuses it unless it is a fast-forward
echo "Pushed. CI: https://github.com/$OWNER/$NAME/actions"
