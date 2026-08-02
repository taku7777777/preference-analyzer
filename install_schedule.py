#!/usr/bin/env python3
"""runner.py を macOS LaunchAgent に定期実行登録する（冪等）。

cron からの claude -p は macOS のユーザー認証情報を解決できないため、GUI セッション内で
動く LaunchAgent を使う。このスクリプトは**ユーザーが自分で実行する**:

  python3 install_schedule.py             # 登録（既存登録は置換）
  python3 install_schedule.py --uninstall # 解除

旧ラベル com.takuto.preference-analyzer の plist が残っている場合は、登録時・解除時とも
旧 plist を明示的に bootout して削除する。
"""
import argparse, os, plistlib, subprocess, sys, tempfile

LABEL = "com.preference-analyzer.runner"
REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(REPO_ROOT, "runner.py")
DATA_DIR = os.path.join(REPO_ROOT, "data")
RUNNER_LOG = os.path.join(DATA_DIR, "runner.log")
PLIST_PATH = os.path.expanduser(
    "~/Library/LaunchAgents/com.preference-analyzer.runner.plist")
LEGACY_PLIST_PATH = os.path.expanduser(
    "~/Library/LaunchAgents/com.takuto.preference-analyzer.plist")


def build_plist(repo_root=REPO_ROOT, python=sys.executable, home=None):
    """LaunchAgent plist の内容を返す。パスはインストーラの実体から解決する。"""
    home = home or os.path.expanduser("~")
    runner = os.path.join(repo_root, "runner.py")
    runner_log = os.path.join(repo_root, "data", "runner.log")
    path = ":".join([
        os.path.join(home, ".local", "bin"),
        "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
    ])
    return {
        "Label": LABEL,
        "ProgramArguments": [python, runner, "--limit", "20"],
        "WorkingDirectory": repo_root,
        "EnvironmentVariables": {"PATH": path},
        "StartCalendarInterval": [
            {"Hour": hour, "Minute": 15} for hour in (0, 6, 12, 18)
        ],
        "RunAtLoad": False,
        "StandardOutPath": runner_log,
        "StandardErrorPath": runner_log,
    }


def bootout(domain):
    """現行ラベルの既存登録を解除する。未登録でも成功扱いにする。"""
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cleanup_legacy(domain):
    """旧 plist があれば登録解除後に削除する。"""
    if not os.path.exists(LEGACY_PLIST_PATH):
        return False
    subprocess.run(["launchctl", "bootout", domain, LEGACY_PLIST_PATH],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.unlink(LEGACY_PLIST_PATH)
    return True


def install():
    """plist を検証し、同一ディレクトリの一時ファイルからアトミックに置換する。"""
    directory = os.path.dirname(PLIST_PATH)
    os.makedirs(directory, exist_ok=True)
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=directory, prefix=".preference-analyzer.",
                                         suffix=".plist.tmp", delete=False) as f:
            tmp = f.name
            plistlib.dump(build_plist(), f, sort_keys=False)
            f.flush(); os.fsync(f.fileno())
        subprocess.run(["plutil", "-lint", tmp], check=True)
        domain = f"gui/{os.getuid()}"
        bootout(domain)
        cleanup_legacy(domain)
        os.replace(tmp, PLIST_PATH)
        tmp = None
        subprocess.run(["launchctl", "bootstrap", domain, PLIST_PATH], check=True)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    print(f"登録しました: {LABEL} -> {RUNNER}")
    print("動作確認:")
    print(f"  launchctl kickstart -p gui/{os.getuid()}/{LABEL}")


def uninstall():
    domain = f"gui/{os.getuid()}"
    installed = os.path.exists(PLIST_PATH)
    bootout(domain)
    if installed:
        os.unlink(PLIST_PATH)
    legacy_installed = cleanup_legacy(domain)
    if installed or legacy_installed:
        print("解除しました")
    else:
        print("登録されていません")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args()
    uninstall() if a.uninstall else install()


if __name__ == "__main__":
    main()
