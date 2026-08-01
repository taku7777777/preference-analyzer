import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("extract_test", ROOT / "2-pipeline/extract.py")
extract = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(extract)


def _raw(**overrides):
    value = {
        "dim": "process", "pref_key": "small-steps", "statement": "小さく進める",
        "direction": "prefers", "evidence": "[0] 小さく", "confidence": 0.8,
        "impact": "med", "context": "workflow", "kind": "instruction",
    }
    value.update(overrides)
    return value


def test_normalize_rejects_non_string_pref_key():
    assert extract.normalize(_raw(pref_key=["bad"]), "session") is None


def test_normalize_falls_back_for_null_confidence_and_joins_context():
    obs = extract.normalize(
        _raw(confidence=None, context=["docs", "design"], evidence=["first", "second"]),
        "session")

    assert obs["confidence"] == 0.5
    assert obs["context"] == "docs,design"
    assert obs["evidence"] == '["first", "second"]'


@pytest.mark.parametrize("text", [
    '[{"a": 1}]',
    '[note] 前置きです\n[{"a": 1}]',
    '説明\n```json\n[{"a": 1}]\n```\n以上',
])
def test_parse_json_array_accepts_supported_shapes(text):
    assert extract.parse_json_array(text) == [{"a": 1}]


def test_parse_json_array_rejects_invalid_input():
    with pytest.raises(ValueError):
        extract.parse_json_array("[note] 配列はありません")


def test_append_observations_skips_broken_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PREF_ANALYZER_DATA", str(tmp_path))
    path = tmp_path / "observations.jsonl"
    path.write_text('{"id": "broken"', encoding="utf-8")  # 部分書き込み・末尾改行なし
    obs = extract.normalize(_raw(), "session")

    assert extract.append_observations([obs]) == 1
    assert "壊れた行をスキップ" in capsys.readouterr().err
    lines = path.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[-1])["id"] == obs["id"]
