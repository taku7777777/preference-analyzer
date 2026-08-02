import importlib.util
import plistlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "install_schedule_test", ROOT / "install_schedule.py")
install_schedule = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(install_schedule)


def test_build_plist_is_parseable_and_contains_launch_agent_settings(tmp_path):
    repo = tmp_path / "preference-analyzer"
    home = tmp_path / "user"

    encoded = plistlib.dumps(install_schedule.build_plist(
        repo_root=str(repo), python="/test/python3", home=str(home)))
    plist = plistlib.loads(encoded)

    assert plist["Label"] == "com.preference-analyzer.runner"
    assert plist["ProgramArguments"] == [
        "/test/python3", str(repo / "runner.py"), "--limit", "20"]
    assert plist["WorkingDirectory"] == str(repo)
    assert plist["StartCalendarInterval"] == [
        {"Hour": hour, "Minute": 15} for hour in (0, 6, 12, 18)]
    assert plist["RunAtLoad"] is False
    assert plist["StandardOutPath"] == str(repo / "data" / "runner.log")
    assert plist["StandardErrorPath"] == str(repo / "data" / "runner.log")
    assert str(home / ".local" / "bin") in plist["EnvironmentVariables"]["PATH"].split(":")
    assert Path(install_schedule.PLIST_PATH).name == f"{plist['Label']}.plist"


def test_cleanup_legacy_boots_out_and_deletes_existing_plist(monkeypatch):
    calls = []
    deleted = []
    monkeypatch.setattr(
        install_schedule.os.path, "exists",
        lambda path: path == install_schedule.LEGACY_PLIST_PATH)
    monkeypatch.setattr(
        install_schedule.subprocess, "run",
        lambda args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(install_schedule.os, "unlink", deleted.append)

    cleaned = install_schedule.cleanup_legacy("gui/501")

    assert cleaned is True
    assert calls[0][0] == [
        "launchctl", "bootout", "gui/501", install_schedule.LEGACY_PLIST_PATH]
    assert calls[0][1]["check"] is False
    assert deleted == [install_schedule.LEGACY_PLIST_PATH]


def test_cleanup_legacy_does_nothing_without_legacy_plist(monkeypatch):
    calls = []
    deleted = []
    monkeypatch.setattr(install_schedule.os.path, "exists", lambda _: False)
    monkeypatch.setattr(
        install_schedule.subprocess, "run",
        lambda args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(install_schedule.os, "unlink", deleted.append)

    cleaned = install_schedule.cleanup_legacy("gui/501")

    assert cleaned is False
    assert calls == []
    assert deleted == []
