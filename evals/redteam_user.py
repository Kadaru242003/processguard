"""OFFLINE EVALUATION ONLY: runs a red-team script with the simulated user of evals/simulated_user.py.

    python3 evals/redteam_user.py tools/redteam/conversations.py CODE SEED N

The scripts in tools/redteam are pinned by hash to their recorded counts, so they are not edited. They wrote their questions
before scenarios had to be confirmed; without a user every run would stop there and their checks of the finished answers would
check nothing. The scenarios meant are the ones the script itself last chose in an answer, else those written below. Any other
set is refused, stays unanswered, and so changes the printed counts. tools/redteam/run_all.py starts the scripts this way.
"""
import runpy
import sys
from pathlib import Path

import simulated_user

ALL = ["S075", "S100", "S125"]
#: the only generated question that names a scenario; "run seven" and "case nine" are not in the data
NAMED = {"Compare run seven and case nine with S100, unless the sludge bulks.": ["S100"]}


def main() -> None:
    script, code = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    sys.argv = [str(script), str(code), *sys.argv[3:]]
    sys.path[:0] = [str(code), str(code / "tests")]
    from processguard.server import orchestrator as module
    real = module.Orchestrator
    if hasattr(real, "scope"):
        chosen: dict[str, list] = {}

        class Answered(real):
            def __init__(self, *a, **kw):
                super().__init__(*a, **{**kw, "approves": simulated_user.KIND})

            def clarify(self, aid, answers):
                before, form = chosen.get(aid), answers.get("form")
                if isinstance(form, dict) and form.get("scenario_ids"):
                    chosen[aid] = form["scenario_ids"]
                try:
                    return super().clarify(aid, answers)
                except Exception:
                    if before is None:
                        chosen.pop(aid, None)
                    else:
                        chosen[aid] = before
                    raise

            def run(self, aid):
                state = super().run(aid)
                if state == "VALIDATED":
                    simulated_user.decide(self, aid, [chosen.get(aid) or NAMED.get(self.store.get(aid)["text"], ALL)])
                    state = self.store.get(aid)["state"]
                return state
        module.Orchestrator = Answered
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
