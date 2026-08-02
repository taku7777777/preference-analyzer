import importlib.util
import copy
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("runner_test", ROOT / "runner.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def _session(project, sid, mtime):
    path = project / f"{sid}.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def _ids(candidates):
    return {item[0] for item in candidates}


def test_candidates_retry_and_reprocess_rules(tmp_path, monkeypatch):
    projects = tmp_path / "projects"
    project = projects / "project"
    project.mkdir(parents=True)
    monkeypatch.setattr(runner, "PROJECTS_DIR", str(projects))
    monkeypatch.setenv("PREF_ANALYZER_DATA", str(tmp_path / "data"))
    old, changed = 1_000_000_000, 1_000_000_100
    for sid in ("error2", "error3", "thin", "done"):
        _session(project, sid, changed if sid in ("thin", "done") else old)
    ledger = {"sessions": {
        "error2": {"status": "error", "mtime": old, "attempts": 2},
        "error3": {"status": "error", "mtime": old, "attempts": 3},
        "thin": {"status": "skipped-thin", "mtime": old},
        "done": {"status": "done", "mtime": old},
    }}

    normal = _ids(runner.candidates(["project"], ledger, min_idle_min=0, reprocess=False))
    forced = _ids(runner.candidates(["project"], ledger, min_idle_min=0, reprocess=True))

    assert normal == {"error2", "thin"}
    assert forced == {"error2", "error3", "thin", "done"}


def test_process_session_records_reader_errors_and_increments_attempts(tmp_path, monkeypatch):
    monkeypatch.setenv("PREF_ANALYZER_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(runner.transcript_reader, "read",
                        lambda _: (_ for _ in ()).throw(OSError("broken transcript")))
    ledger = {"sessions": {"sid": {"status": "error", "attempts": 1}}}

    result = runner.process_session(
        "sid", "/missing.jsonl", "project", 123.0, ledger,
        model=None, min_events=5, dry_run=False)

    assert result == ("error", 0)
    assert ledger["sessions"]["sid"]["status"] == "error"
    assert ledger["sessions"]["sid"]["attempts"] == 2
    assert ledger["sessions"]["sid"]["error"] == "broken transcript"


def test_main_logs_error_reason(monkeypatch, capsys):
    ledger = {"sessions": {}}
    monkeypatch.setattr(runner, "load_sources", lambda: ["project"])
    monkeypatch.setattr(runner, "load_ledger", lambda: ledger)
    monkeypatch.setattr(
        runner, "candidates",
        lambda *args, **kwargs: [("session-id", "/transcript.jsonl", "project", 123.0)])

    def fail_session(sid, path, proj, mtime, current_ledger, *args):
        current_ledger["sessions"][sid] = {
            "status": "error", "error": "claude -p failed (1): stdout=Not logged in"}
        return ("error", 0)

    monkeypatch.setattr(runner, "process_session", fail_session)
    monkeypatch.setattr(runner, "save_ledger", lambda _: None)
    monkeypatch.setattr(runner.sys, "argv", ["runner.py"])

    runner.main()

    assert "[error] project/session- claude -p failed (1): stdout=Not logged in" in capsys.readouterr().out


def _run_main_with_statuses(monkeypatch, statuses, initial_attempts=None):
    initial_attempts = initial_attempts or {}
    ledger = {"sessions": {
        sid: {"status": "error", "attempts": attempts}
        for sid, attempts in initial_attempts.items()
    }}
    calls = []
    saves = []
    cands = [(sid, f"/{sid}.jsonl", "project", float(i))
             for i, sid in enumerate(statuses)]
    monkeypatch.setattr(runner, "load_sources", lambda: ["project"])
    monkeypatch.setattr(runner, "load_ledger", lambda: ledger)
    monkeypatch.setattr(runner, "candidates", lambda *args, **kwargs: cands)

    def process(sid, path, proj, mtime, current_ledger, *args):
        calls.append(sid)
        status = statuses[sid]
        if status == "error":
            previous = current_ledger["sessions"].get(sid, {}).get("attempts", 0)
            current_ledger["sessions"][sid] = {
                "status": "error", "attempts": previous + 1, "error": f"failure {sid}"}
            return ("error", 0)
        current_ledger["sessions"][sid] = {"status": status}
        return (status, 0)

    monkeypatch.setattr(runner, "process_session", process)
    monkeypatch.setattr(runner, "save_ledger", lambda value: saves.append(copy.deepcopy(value)))
    monkeypatch.setattr(runner.sys, "argv", ["runner.py"])
    runner.main()
    return ledger, calls, saves


def test_main_stops_after_three_consecutive_errors(monkeypatch, capsys):
    statuses = {"one": "error", "two": "error", "three": "error", "four": "done"}

    _, calls, _ = _run_main_with_statuses(monkeypatch, statuses)

    assert calls == ["one", "two", "three"]
    assert "3件連続失敗のため中断（全体障害の可能性）" in capsys.readouterr().out


def test_main_restores_attempts_when_all_sessions_error(monkeypatch, capsys):
    statuses = {"one": "error", "two": "error"}

    ledger, _, saves = _run_main_with_statuses(
        monkeypatch, statuses, initial_attempts={"one": 1})

    assert ledger["sessions"]["one"]["attempts"] == 1
    assert ledger["sessions"]["two"]["attempts"] == 0
    assert ledger["sessions"]["one"]["error"] == "failure one"
    assert len(saves) == 3  # 各セッション + run 終了時の巻き戻し
    assert "attempts 消費を取り消しました" in capsys.readouterr().out


def test_main_keeps_error_attempt_when_any_session_succeeds(monkeypatch):
    statuses = {"one": "error", "two": "done"}

    ledger, _, saves = _run_main_with_statuses(
        monkeypatch, statuses, initial_attempts={"one": 1})

    assert ledger["sessions"]["one"]["attempts"] == 2
    assert len(saves) == 2  # 終了時の巻き戻し保存なし


def test_main_keeps_attempt_for_single_error_without_success(monkeypatch):
    ledger, _, saves = _run_main_with_statuses(
        monkeypatch, {"one": "error"}, initial_attempts={"one": 1})

    assert ledger["sessions"]["one"]["attempts"] == 2
    assert len(saves) == 1
