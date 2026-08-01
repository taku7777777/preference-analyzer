#!/usr/bin/env python3
"""SessionStart hook を ~/.claude/settings.json（user-level）に登録する（冪等）。

選好はプロジェクトでなく人に付くため user-level に置く（設計判断#1）。
Claude 自身によるグローバル設定変更は権限制御でブロックされるため、
このスクリプトは**ユーザーが自分で実行する**:

  python3 3-apply/install_hook.py            # 登録
  python3 3-apply/install_hook.py --uninstall # 解除
"""
import json, os, sys, argparse, tempfile

SETTINGS = os.path.expanduser("~/.claude/settings.json")
HOOK_CMD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sessionstart_hook.sh")

def save_settings(s):
    """同一ディレクトリの一時ファイルからアトミックに置換する。"""
    directory = os.path.dirname(SETTINGS)
    os.makedirs(directory, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=directory,
                                         prefix=".settings.", suffix=".tmp", delete=False) as f:
            tmp = f.name
            json.dump(s, f, ensure_ascii=False, indent=2)
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, SETTINGS)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args()
    s = json.load(open(SETTINGS, encoding="utf-8")) if os.path.exists(SETTINGS) else {}
    hooks = s.get("hooks", {})
    entries = hooks.get("SessionStart", [])
    installed = any(h.get("command") == HOOK_CMD
                    for e in entries for h in e.get("hooks", []))
    if a.uninstall:
        if not installed:
            print("登録されていません")
            return
        for e in entries:
            e["hooks"] = [h for h in e.get("hooks", []) if h.get("command") != HOOK_CMD]
        hooks["SessionStart"] = [e for e in entries if e.get("hooks")]
        if not hooks["SessionStart"]:
            del hooks["SessionStart"]
        print("解除しました")
    elif installed:
        print("既に登録済み")
        return
    else:
        hooks = s.setdefault("hooks", {})
        entries = hooks.setdefault("SessionStart", [])
        entries.append({"hooks": [{"type": "command", "command": HOOK_CMD}]})
        print(f"登録しました: SessionStart -> {HOOK_CMD}")
    save_settings(s)


if __name__ == "__main__":
    main()
