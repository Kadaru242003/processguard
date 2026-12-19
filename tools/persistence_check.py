"""M3 persistence check: real container lifecycle against the docker-compose stack (local only).

Creates analyses, then restarts, stops/starts and recreates (down/up) the container, and checks after each step that
every analysis, its state, outcome and frozen claims are unchanged and its original event sequence is byte-identical.
The only events allowed to be appended are "replay.verified": after a restart the first report read recomputes the
claims and records that they match the stored claims hash (append-only audit, M2 behaviour). A control run without
a volume must report "ephemeral" and must lose its history when the container is recreated.

Usage (from the repository root, Docker running):
    python3.11 tools/persistence_check.py            # writes evals/results/persistence_check.json
It uses the named volume "processguard-data" and the container names "processguard" and "pg-ephemeral-check".
It does not remove the named volume (that would delete history); remove it yourself with
`docker compose down -v` when you no longer need it.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evals" / "results" / "persistence_check.json"
DURABLE = "http://127.0.0.1:8000"
EPHEMERAL_PORT = 8001
EPHEMERAL = f"http://127.0.0.1:{EPHEMERAL_PORT}"
TEXTS = [
    "Keep ammonia violations under 10 days and total nitrogen violations under 5 days while minimizing aeration electricity.",
    "Keep ammonia violations at or below 5 days and minimize aeration electricity.",
    "Set KLa to 100 in reactors 3 and 4 and tell me if it's safe for my plant.",
]
log: list[dict] = []
EVENTS: dict[str, list[list[dict]]] = {}  # every event list seen per analysis, in step order


def sh(*args: str, check=True) -> str:
    r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    log.append({"cmd": " ".join(args), "rc": r.returncode})
    if check and r.returncode:
        raise SystemExit(f"command failed: {' '.join(args)}\n{r.stdout}\n{r.stderr}")
    return r.stdout.strip()


def call(base, method, path, body=None, raw=False):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read().decode()
    return data if raw else json.loads(data)


def wait_healthy(base, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            return call(base, "GET", "/healthz")
        except Exception:  # noqa: BLE001 - server still starting
            time.sleep(0.5)
    raise SystemExit(f"{base} did not become healthy")


def create_and_finish(base, text):
    aid = call(base, "POST", "/api/analyses", {"text": text, "review_before_run": False})["id"]
    for _ in range(200):
        s = call(base, "GET", f"/api/analyses/{aid}")
        if s["state"] in ("COMPLETED", "COMPLETED_FALLBACK", "REJECTED_UNSUPPORTED", "FAILED"):
            return aid
        time.sleep(0.1)
    raise SystemExit(f"{aid} did not finish")


def fingerprint(base, aid):
    """State, outcome, the full persisted event sequence and the frozen claims of one analysis."""
    s = call(base, "GET", f"/api/analyses/{aid}")
    sse = call(base, "GET", f"/api/analyses/{aid}/events?after=0", raw=True)
    events = [json.loads(line[6:]) for line in sse.splitlines() if line.startswith("data: ") and '"seq"' in line]
    rep = call(base, "GET", f"/api/analyses/{aid}/report?format=json")
    EVENTS.setdefault(aid, []).append(events)
    return {
        "state": s["state"],
        "outcome": (s.get("outcome") or {}).get("cls"),
        "n_events": len(events),
        "seqs_contiguous": [e["seq"] for e in events] == list(range(1, len(events) + 1)),
        "events_sha256": hashlib.sha256(json.dumps(events, sort_keys=True).encode()).hexdigest(),
        "n_claims": len(rep.get("claims") or []),
        "claims_sha256": hashlib.sha256(json.dumps(rep.get("claims") or [], sort_keys=True).encode()).hexdigest(),
    }


def snapshot(base, ids):
    h = wait_healthy(base)
    recent = {a["id"] for a in call(base, "GET", "/api/analyses?recent=100")["analyses"]}
    return {"persistence": h["persistence"], "listed": sorted(recent & set(ids)), "n_listed_total": len(recent),
            "analyses": {aid: fingerprint(base, aid) for aid in ids if aid in recent}}


def main():
    report: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "steps": {}}
    sh("docker", "compose", "up", "-d", "--build")
    report["published_ports"] = sh("docker", "port", "processguard")
    h0 = wait_healthy(DURABLE)
    ids = [create_and_finish(DURABLE, t) for t in TEXTS]
    base = snapshot(DURABLE, ids)
    report["steps"]["0_created"] = base

    for name, cmds in [
        ("1_restart", [("docker", "compose", "restart")]),
        ("2_stop_start", [("docker", "compose", "stop"), ("docker", "compose", "start")]),
        ("3_down_up_recreate", [("docker", "compose", "down"), ("docker", "compose", "up", "-d")]),
    ]:
        for c in cmds:
            sh(*c)
        snap = snapshot(DURABLE, ids)
        snap["container_id"] = sh("docker", "ps", "--filter", "name=^processguard$", "--format", "{{.ID}}")
        same_claims = all(snap["analyses"][a]["claims_sha256"] == base["analyses"][a]["claims_sha256"] and
                          snap["analyses"][a]["state"] == base["analyses"][a]["state"] and
                          snap["analyses"][a]["outcome"] == base["analyses"][a]["outcome"] for a in ids)
        prefix_same, appended = True, []
        for a in ids:
            first, now_ = EVENTS[a][0], EVENTS[a][-1]
            prefix_same &= now_[:len(first)] == first
            appended += [e for e in now_[len(first):]]
        snap["state_outcome_claims_identical"] = same_claims
        snap["original_events_identical"] = prefix_same
        snap["appended_events"] = sorted({e["type"] for e in appended})
        snap["appended_replays_match_stored_claims"] = all(
            e["type"] == "replay.verified" for e in appended)
        report["steps"][name] = snap

    # Control: no volume -> /data is the container's writable layer -> must report ephemeral and lose history.
    sh("docker", "rm", "-f", "pg-ephemeral-check", check=False)
    run = ("docker", "run", "-d", "--name", "pg-ephemeral-check", "-p", f"127.0.0.1:{EPHEMERAL_PORT}:8000", "processguard:m3")
    sh(*run)
    e0 = wait_healthy(EPHEMERAL)
    eid = create_and_finish(EPHEMERAL, TEXTS[1])
    before = call(EPHEMERAL, "GET", "/api/analyses?recent=100")["analyses"]
    sh("docker", "rm", "-f", "pg-ephemeral-check")
    sh(*run)
    e1 = wait_healthy(EPHEMERAL)
    after = call(EPHEMERAL, "GET", "/api/analyses?recent=100")["analyses"]
    sh("docker", "rm", "-f", "pg-ephemeral-check")
    report["ephemeral_control"] = {"persistence_first": e0["persistence"], "created": eid, "listed_before": len(before),
                                   "persistence_after_recreate": e1["persistence"], "listed_after_recreate": len(after)}

    steps = report["steps"]
    checks = {
        "durable_reported_initially": h0["persistence"]["mode"] == "durable",
        "published_on_loopback_only": all(line.split("-> ")[-1].startswith("127.0.0.1:")
                                          for line in report["published_ports"].splitlines()),
        "all_created_listed_after_every_step": all(len(s["listed"]) == len(ids) for s in steps.values()),
        "state_outcome_claims_identical_after_every_step": all(s.get("state_outcome_claims_identical", True) for s in steps.values()),
        "original_events_identical_after_every_step": all(s.get("original_events_identical", True) for s in steps.values()),
        "only_replay_verified_events_appended": all(s.get("appended_replays_match_stored_claims", True) for s in steps.values()),
        "event_seqs_contiguous": all(a["seqs_contiguous"] for s in steps.values() for a in s["analyses"].values()),
        "durable_after_every_step": all(s["persistence"]["mode"] == "durable" for s in steps.values()),
        "boot_count_increments": [s["persistence"]["boots"] for s in steps.values()]
        == list(range(steps["0_created"]["persistence"]["boots"], steps["0_created"]["persistence"]["boots"] + 4)),
        "container_recreated_on_down_up": steps["3_down_up_recreate"]["container_id"] != steps["2_stop_start"]["container_id"],
        "ephemeral_reported_without_volume": e0["persistence"]["mode"] == "ephemeral",
        "ephemeral_history_lost_on_recreate": len(before) >= 1 and len(after) == 0,
    }
    report["checks"] = checks
    report["all_pass"] = all(checks.values())
    report["commands"] = log
    OUT.write_text(json.dumps(report, indent=2))
    for k, v in checks.items():
        print(f"{'PASS' if v else 'FAIL'}  {k}")
    print("ALL PASS" if report["all_pass"] else "SOME CHECKS FAILED", "->", OUT.relative_to(ROOT))
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
