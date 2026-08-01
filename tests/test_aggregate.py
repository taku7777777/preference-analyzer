import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "aggregate_test", ROOT / "2-pipeline/aggregate.py")
aggregate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aggregate)


def _obs(oid, session="s1", direction="prefers", dim="process", evidence="evidence",
         confidence=0.8, pref_key="key"):
    return {
        "id": oid, "dim": dim, "pref_key": pref_key, "statement": "statement",
        "direction": direction, "evidence": evidence, "confidence": confidence,
        "impact": "low", "context": "global",
        "source": {"session": session, "kind": "instruction", "ts": ""},
    }


def _decisions(tmp_path, monkeypatch, decisions=None):
    monkeypatch.setenv("PREF_ANALYZER_DATA", str(tmp_path))
    if decisions is not None:
        (tmp_path / "review-decisions.json").write_text(
            json.dumps(decisions), encoding="utf-8")


def test_evidence_is_sorted_deterministically(tmp_path, monkeypatch):
    _decisions(tmp_path, monkeypatch)
    prefs = aggregate.aggregate([
        _obs("1", evidence="z"), _obs("2", evidence="a"),
        _obs("3", evidence="m"), _obs("4", evidence="x"),
    ])

    assert prefs[0]["evidence"] == ["a", "m", "x"]


def test_list_evidence_does_not_crash_aggregation(tmp_path, monkeypatch):
    _decisions(tmp_path, monkeypatch)
    obs = _obs("1")
    obs["evidence"] = ["first", "second"]

    pref = aggregate.aggregate([obs])[0]

    assert pref["evidence"] == ["['first', 'second']"]


def test_missing_source_uses_safe_defaults(tmp_path, monkeypatch):
    _decisions(tmp_path, monkeypatch)
    obs = _obs("1")
    del obs["source"]

    pref = aggregate.aggregate([obs])[0]

    assert pref["n_sessions"] == 1
    assert pref["last_seen"] == ""
    assert pref["signal_kinds"] == ["instruction"]


def test_mixed_directions_are_contradicted_and_need_review(tmp_path, monkeypatch):
    _decisions(tmp_path, monkeypatch)
    pref = aggregate.aggregate([
        _obs("1", session="s1", direction="prefers"),
        _obs("2", session="s2", direction="prefers"),
        _obs("3", session="s3", direction="avoids"),
    ])[0]

    assert pref["direction"] == "prefers"
    assert pref["n_prefers"] == 2
    assert pref["n_avoids"] == 1
    assert pref["contradicted"] is True
    assert pref["status"] == "needs_review"


def test_human_confirmation_overrides_contradiction(tmp_path, monkeypatch):
    _decisions(tmp_path, monkeypatch, {"key": "confirmed"})
    pref = aggregate.aggregate([
        _obs("1", session="s1", direction="prefers"),
        _obs("2", session="s2", direction="avoids"),
    ])[0]

    assert pref["contradicted"] is True
    assert pref["status"] == "confirmed"


def test_confidence_bonus_uses_session_count(tmp_path, monkeypatch):
    _decisions(tmp_path, monkeypatch)
    same_session = aggregate.aggregate([
        _obs(str(i), session="same", confidence=0.6) for i in range(4)
    ])[0]
    two_sessions = aggregate.aggregate([
        _obs("a", session="s1", confidence=0.6),
        _obs("b", session="s2", confidence=0.6),
    ])[0]

    assert same_session["confidence"] == 0.6
    assert two_sessions["confidence"] == 0.65


def test_rejected_preference_is_excluded(tmp_path, monkeypatch):
    _decisions(tmp_path, monkeypatch, {"key": "rejected"})

    assert aggregate.aggregate([_obs("1")]) == []


def test_representative_dim_uses_majority_with_sorted_tie_break(tmp_path, monkeypatch):
    _decisions(tmp_path, monkeypatch)
    majority = aggregate.aggregate([
        _obs("1", dim="tech"), _obs("2", dim="tech"), _obs("3", dim="autonomy"),
    ])[0]
    tie = aggregate.aggregate([
        _obs("4", pref_key="tie", dim="tech"),
        _obs("5", pref_key="tie", dim="autonomy"),
    ])[0]

    assert majority["dim"] == "tech"
    assert tie["dim"] == "autonomy"
