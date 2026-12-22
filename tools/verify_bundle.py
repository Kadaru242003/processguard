"""Check a ProcessGuard answer yourself, without trusting the server that produced it.

Every analysis has an evidence bundle: the structured request, the outcome, every claim with its source, the model's
explanation, the verifier's report and the final report. Download one from the live demo (the "Download evidence
bundle" link on an analysis page, or GET /api/analyses/<id>/bundle) and run:

    python3 tools/verify_bundle.py bundle.json
    python3 tools/verify_bundle.py bundle.json --expect 8b79c5a3     # the "Evidence bundle" id shown on the page

The checks use only this repository and the Python standard library. Nothing is sent anywhere, and no model is called.

  1. Bundle hash      the bundle's SHA-256 (canonical JSON) starts with the id the page showed.
  2. Evidence         the bundle was made from the same evidence catalog as this copy of the repo.
  3. Source values    every stored metric value in the claims equals the value at its JSON path in the source file.
  4. Recompute        running the structured request through this repo's code gives the identical outcome and
                      bit-identical claims. The model never chose the answer, so nothing here needs a model.
  5. Report           the deterministic report is the one this code renders from those claims, in the report format
                      the bundle's report was made in. Reports made up to commit 9db056b (Dec 21) list every
                      ranking the engine computed ("all-rankings"); later reports carry the marker
                      <!-- report-format: ... -->. requested-rankings (up to 9d35b6e) shows only the ranking the
                      question asked for; requested-scope (now) also leaves the Pareto set out of a question that asked
                      only for values, and names every part of the question the user left out. All three are rendered
                      by this code and must match byte for byte; the check names an older format.
  6. Explanation      a shown explanation passes this repo's verifier (V1 to V12) against the recomputed claims, and
                      the final report is exactly the deterministic report plus that explanation. A withheld one is
                      reported as withheld. The verifier is this repo's, so an explanation accepted by older code can
                      fail a check added since; the result then names the check (for example RANKING_NOT_REQUESTED,
                      added Dec 21: a ranking the question did not ask for).

Which older bundles this copy accepts: checks 1 to 5 must hold for every bundle, whatever made it. Check 6 uses the newest
rules on purpose, so a bundle whose explanation holds a sentence that is now refused fails, and the check says so. Its
decision and values are still confirmed by checks 1 to 5. On Dec 22, 2026 bundles made by 9db056b, 9d35b6e and 32042b2 with
fixed text passed; of five with DeepSeek from 32042b2, the two without an explanation passed and three failed check 6 alone.
To repeat the check as it was, use the tool of the version that made the bundle. Check the file as downloaded: a program that
re-saves it may write 35.0 as 35, which is another file.

A bundle from an analysis of uploaded results (bring your own runs) carries the normalized dataset. Check 2 then
re-validates that dataset with this repo's import code and confirms that its SHA-256 is the hash every claim cites, and
checks 3 to 6 run against it instead of the built-in catalog. The values themselves are the uploader's and are not
checked: this only proves that the answer follows from that file.

Exit code 0 when every check passes, 1 when any fails, 2 when the file cannot be read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from processguard import dataset_context, upload  # noqa: E402
from processguard.analysis import run_analysis  # noqa: E402
from processguard.catalog import VENDORED_RESULTS, Catalog, canonical_json, sha256_file  # noqa: E402
from processguard.compose import compose  # noqa: E402
from processguard.explain import render_explanation, render_parts  # noqa: E402
from processguard.report import LEGACY_FORMAT, RANKINGS_FORMAT, REPORT_FORMAT, render_report, report_format_of  # noqa: E402
from processguard.server.orchestrator import req_from_dict  # noqa: E402
from processguard.verifier import verify  # noqa: E402

REQUIRED = ("analysis_id", "state", "request", "outcome", "claims", "deterministic_report_md", "final_report_md",
            "catalog_sha256")


def bundle_sha256(bundle: dict) -> str:
    return hashlib.sha256(canonical_json(bundle).encode()).hexdigest()


def _pointer(doc, path: str):
    """Resolve an RFC 6901 JSON pointer such as /cells/S075~1A/EQI."""
    cur = doc
    for part in path.lstrip("/").split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    return cur


def check(bundle: dict, expect: str | None = None, cat: Catalog | None = None) -> list[dict]:
    """Return one row per check: {name, ok, detail}. ok is True, False, or None (not applicable)."""
    rows: list[dict] = []

    def add(name, ok, detail):
        rows.append({"name": name, "ok": ok, "detail": detail})

    missing = [k for k in REQUIRED if k not in bundle]
    if missing:
        add("Bundle shape", False, "missing fields: " + ", ".join(missing))
        return rows

    h = bundle_sha256(bundle)
    if expect:
        e = expect.strip().lower()
        add("Bundle hash", h.startswith(e), f"sha256 {h[:16]}... " + ("matches" if h.startswith(e) else f"does not start with {e}"))
    else:
        add("Bundle hash", True, f"sha256 {h[:16]}... (compare the first 8 characters with the id on the page)")

    ds = bundle.get("dataset")
    if ds is not None:   # an analysis of uploaded results: re-validate the file and use it as the catalog
        try:
            body = ds["body"]
            norm = upload.validate({k: v for k, v in body.items() if k != "limits_basis"})   # derived on import
            if norm != body:
                raise upload.UploadError("NOT_NORMALIZED", "the dataset is not in the normalized form the import makes")
            digest = upload.dataset_sha256(norm)
        except (upload.UploadError, KeyError, TypeError) as e:
            add("Evidence", False, f"the uploaded dataset in the bundle does not validate: {e}")
            return rows
        ok = digest == ds.get("sha256") == bundle["catalog_sha256"]
        add("Evidence", ok, f"uploaded dataset {digest[:12]} re-validated; " +
            ("its hash is the one every claim cites" if ok else "its hash does not match the bundle"))
        if not ok:
            return rows
        cat, info, ids = upload.build_catalog(norm, ds["id"], digest)
        with dataset_context.use(info, ids):
            return _rest(bundle, cat, rows, add, norm)
    cat = cat or Catalog.load()
    same_catalog = bundle["catalog_sha256"] == cat.content_sha256
    add("Evidence", same_catalog, f"catalog {bundle['catalog_sha256'][:12]}" +
        (" is this repo's catalog" if same_catalog else f", but this repo has {cat.content_sha256[:12]}"))
    if not same_catalog:
        return rows
    return _rest(bundle, cat, rows, add, None)


def _rest(bundle: dict, cat: Catalog, rows: list, add, uploaded: dict | None) -> list[dict]:

    if bundle["request"] is None:
        add("Recompute", None, f"nothing was computed (state {bundle['state']})")
        return rows

    # 3. Source values, read straight from the source file with a plain JSON parser.
    src_cache: dict[str, object] = {}
    checked, bad = 0, []
    for c in bundle["claims"]:
        if c.get("type") != "metric_value":
            continue
        name = c["source_file"]
        if uploaded is not None:
            src_cache[name] = uploaded
        elif name not in src_cache:
            # The vendored copy of the source file; Catalog.load() already refused it unless its SHA-256 matches.
            if c["source_sha256"] != sha256_file(VENDORED_RESULTS):
                bad.append(f"{c['claim_id']} cites a source file this repo does not hold ({name})")
                continue
            src_cache[name] = json.loads(VENDORED_RESULTS.read_text())
        for jp in c["json_paths"]:
            checked += 1
            try:
                v = _pointer(src_cache[name], jp)
            except (KeyError, IndexError, ValueError):
                bad.append(f"{c['claim_id']} {jp} not found")
                continue
            if v != c["value"]:
                bad.append(f"{c['claim_id']} {jp}: bundle says {c['value']}, source has {v}")
    add("Source values", not bad, f"{checked} stored value(s) matched their JSON paths" if not bad else "; ".join(bad[:5]))

    # 4. Recompute from the structured request.
    res = run_analysis(cat, req_from_dict(bundle["request"]))
    mine = [c.to_dict() for c in res.claims]
    theirs = bundle["claims"]
    same_claims = canonical_json(mine) == canonical_json(theirs)
    same_outcome = canonical_json(asdict(res.outcome)) == canonical_json(bundle["outcome"])
    if same_claims and same_outcome:
        add("Recompute", True, f"outcome {res.outcome.cls} and all {len(mine)} claims are bit-identical")
    else:
        diff = []
        if not same_outcome:
            diff.append(f"outcome differs ({bundle['outcome'].get('cls') if bundle['outcome'] else None} in the bundle, "
                        f"{res.outcome.cls} recomputed)")
        if not same_claims:
            ids = {c["claim_id"]: c for c in theirs}
            changed = [c["claim_id"] for c in mine if canonical_json(ids.get(c["claim_id"])) != canonical_json(c)]
            diff.append(f"{len(changed) or abs(len(mine) - len(theirs))} claim(s) differ" +
                        (f", first {changed[0]}" if changed else ""))
        add("Recompute", False, "; ".join(diff))
        return rows

    fmt = report_format_of(bundle["deterministic_report_md"])
    det = render_report(cat, res, fmt)
    legacy = (" (report format all-rankings, made by code up to 9db056b, Dec 21: it lists every ranking the engine "
              "computed; current reports show only the requested one)") if fmt == LEGACY_FORMAT else \
        (" (report format requested-rankings, made by code up to 9d35b6e, Dec 21: a question that asked only for values "
         "also shows the Pareto set)") if fmt == RANKINGS_FORMAT else ""
    add("Report", det == bundle["deterministic_report_md"],
        ("deterministic report matches" if det == bundle["deterministic_report_md"] else "deterministic report differs")
        + legacy)

    state, expl, final = bundle["state"], bundle.get("explanation"), bundle["final_report_md"] or ""
    if state == "COMPLETED" and expl:
        rep = verify(expl, res.claims, res.outcome, res.request, cat, earlier_format=fmt != REPORT_FORMAT)
        rendered = det + "\n" + render_explanation(expl, {c.claim_id: c for c in res.claims}, res.outcome.headline,
                                                   cat.raw["catalog_version"])
        ok = rep.status == "pass" and rendered == final
        detail = (f"passes V1 to V12 ({rep.placeholders_checked} placeholders, {rep.assertions_checked} assertions); "
                  "final report matches") if ok else \
            (f"verifier: {rep.status} {', '.join(rep.codes)}" if rep.status != "pass" else "final report differs")
        if rep.status != "pass" and set(rep.codes) == {"RANKING_NOT_REQUESTED"}:
            detail += ("; this check was added on Dec 21: the explanation names a ranking the question did not ask "
                       "for, which the verifier of the code that made the bundle did not reject")
        add("Explanation", ok, detail)
    elif state == "COMPLETED_FALLBACK":
        ok = final.startswith(det) and ("model explanation was withheld" in final or "There is no model explanation (" in final)
        part = bundle.get("explanation_parts")
        if ok and part:         # the model's sections that passed, with fixed text for the others
            rep = verify(part["explanation"], res.claims, res.outcome, res.request, cat)
            made = part.get("provenance")       # who wrote what (bundles since the live test of Dec 22): recomputed, not taken as given
            redone = compose(expl, cat, res.request, res.outcome, res.claims) if made else None
            text = render_parts(part["explanation"], part["kept"], {c.claim_id: c for c in res.claims}, res.outcome.headline, made)
            ok = rep.status == "pass" and final.endswith("\n" + text) and \
                (not made or redone is not None and canonical_json(redone) == canonical_json(part))
            add("Explanation", ok, f"withheld as a whole; the text shown instead passes V1 to V12, with {len(part['kept'])} of "
                f"{len(part['explanation']['sections'])} sections in the model's words" if ok else
                f"verifier: {rep.status} {', '.join(rep.codes)}" + ("" if made else "; an earlier version made this bundle, and the "
                "current verifier has checks which that version did not have") if rep.status != "pass" else
                "final report or the record of who wrote what differs")
            return rows
        add("Explanation", ok, "withheld after failing the verifier; the deterministic report was shown instead"
            if ok else "fallback report does not start with the deterministic report")
    elif state == "REJECTED_UNSUPPORTED":
        add("Explanation", final == det, "not needed: the question was declined" if final == det else
            "final report differs from the deterministic report")
    else:
        add("Explanation", None, f"analysis not finished (state {state})")
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("bundle", help="path to a bundle JSON file, or - for standard input")
    ap.add_argument("--expect", help="the evidence bundle id shown on the analysis page (first characters of its hash)")
    ap.add_argument("--json", action="store_true", help="print the checks as JSON")
    a = ap.parse_args(argv)
    try:
        raw = sys.stdin.read() if a.bundle == "-" else Path(a.bundle).read_text()
        bundle = json.loads(raw)
    except (OSError, ValueError) as e:
        print(f"Could not read the bundle: {e}", file=sys.stderr)
        return 2
    rows = check(bundle, a.expect)
    failed = [r for r in rows if r["ok"] is False]
    if a.json:
        print(json.dumps({"analysis_id": bundle.get("analysis_id"), "ok": not failed, "checks": rows}, indent=2))
    else:
        print(f"Analysis {bundle.get('analysis_id')} ({bundle.get('state')})")
        for r in rows:
            mark = "PASS" if r["ok"] else ("FAIL" if r["ok"] is False else "n/a ")
            print(f"  {mark}  {r['name']}: {r['detail']}")
        print("Every check passed. This answer is reproducible from the stored evidence without the server."
              if not failed else f"{len(failed)} check(s) failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
