import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "edit_signals", ROOT / "1-signals/edit_signals.py")
edit_signals = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(edit_signals)


def _read(tmp_path, results):
    path = tmp_path / "session.jsonl"
    entries = [{"timestamp": f"t{i}", "toolUseResult": result}
               for i, result in enumerate(results)]
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return edit_signals.read(str(path))


def _edit(path, before, old, new):
    return {"filePath": path, "originalFile": before,
            "oldString": old, "newString": new}


def test_detects_user_change_between_claude_edits(tmp_path):
    events = _read(tmp_path, [
        _edit("/work/a.txt", "one\n", "one", "claude"),
        _edit("/work/a.txt", "user\n", "user", "next"),
    ])

    assert len(events) == 1
    assert events[0]["kind"] == "edit_diff"
    assert events[0]["has_image"] is False
    assert events[0]["path"] == "/work/a.txt"
    assert "-claude" in events[0]["text"]
    assert "+user" in events[0]["text"]


def test_bash_result_clears_tracking(tmp_path):
    events = _read(tmp_path, [
        _edit("/work/a.txt", "one\n", "one", "claude"),
        {"stdout": "formatter changed files", "stderr": ""},
        _edit("/work/a.txt", "formatted\n", "formatted", "next"),
    ])

    assert events == []


def test_agent_result_clears_tracking(tmp_path):
    events = _read(tmp_path, [
        _edit("/work/a.txt", "one\n", "one", "claude"),
        {"agentId": "agent-1", "content": "done"},
        _edit("/work/a.txt", "agent change\n", "agent change", "next"),
    ])

    assert events == []


def test_multiedit_discards_tracking_for_its_path(tmp_path):
    events = _read(tmp_path, [
        _edit("/work/a.txt", "one\n", "one", "claude"),
        {"filePath": "/work/a.txt", "originalFile": "claude\n",
         "edits": [{"oldString": "claude", "newString": "multi"}]},
        _edit("/work/a.txt", "multi plus formatter\n", "multi", "next"),
    ])

    assert events == []


def test_write_then_full_read_preserves_existing_detection(tmp_path):
    events = _read(tmp_path, [
        {"filePath": "/work/a.txt", "originalFile": "old\n", "content": "claude\n"},
        {"file": {"filePath": "/work/a.txt", "content": "user\n",
                  "numLines": 1, "totalLines": 1, "startLine": 1}},
    ])

    assert len(events) == 1
    assert events[0]["kind"] == "edit_diff"
    assert "-claude" in events[0]["text"]
    assert "+user" in events[0]["text"]
