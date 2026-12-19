"""The Hub dataset is built from an allowlist: never the held-out questions, a ledger or anything token-like."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "hf-dataset" / "stage_dataset.sh"


def stage(out: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SCRIPT), str(out)], capture_output=True, text=True)


def test_stage_has_card_and_evidence(tmp_path):
    r = stage(tmp_path / "ds")
    assert r.returncode == 0, r.stderr
    files = {p.relative_to(tmp_path / "ds").as_posix() for p in (tmp_path / "ds").rglob("*") if p.is_file()}
    assert "README.md" in files and "evidence/catalog.v1.json" in files and "questions/dataset_dev.json" in files


def test_stage_never_copies_heldout_questions_or_ledgers(tmp_path):
    assert stage(tmp_path / "ds").returncode == 0
    names = [p.name for p in (tmp_path / "ds").rglob("*")]
    assert not any(n.startswith("dataset_heldout") for n in names)
    assert not any(n.endswith(".sqlite") or n.startswith(".env") for n in names)


def test_stage_refuses_non_empty_folder(tmp_path):
    out = tmp_path / "ds"
    out.mkdir()
    (out / "x.txt").write_text("x")
    r = stage(out)
    assert r.returncode != 0 and "not empty" in r.stderr


def test_card_has_no_em_dashes():
    assert "\u2014" not in (ROOT / "deploy" / "hf-dataset" / "DATASET_README.md").read_text()
