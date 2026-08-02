#!/usr/bin/env python3
"""L3 意味的マージ: projection 上で統合する選好を人が管理する。

決定は data/merges.json（merge_id -> pref_keys / statement / dim）に保存し、
project.py が注入ブロック生成時にだけ反映する。profile.json / profile.md は変更しない。

使い方:
  python3 3-apply/merge.py                                      # 一覧
  python3 3-apply/merge.py --add <id> --keys <key> [<key> ...] \\
      --dim <dim> --statement <statement>                       # 追加
  python3 3-apply/merge.py --delete <id>                        # 削除
"""
import json, sys, os, argparse, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

MERGES = "merges.json"


def load_merges():
    p = config.data_path(MERGES)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def save_merges(merges):
    json.dump(merges, open(config.data_path(MERGES), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)


def load_profile():
    p = config.data_path("profile.json")
    if not os.path.exists(p):
        print("[merge] profile.json がありません。先に runner.py または aggregate.py を実行してください",
              file=sys.stderr)
        return None
    return json.load(open(p, encoding="utf-8"))["preferences"]


def validate_add(merge_id, keys, prefs, merges):
    if merge_id in merges:
        raise ValueError(f"既に存在する merge_id: {merge_id}")
    if len(keys) != len(set(keys)):
        raise ValueError("pref_key が重複しています")
    profile_keys = {p.get("pref_key") for p in prefs}
    missing = [key for key in keys if key not in profile_keys]
    if missing:
        raise ValueError(f"profile.json に存在しない pref_key: {', '.join(missing)}")
    owners = {key: existing_id for existing_id, merge in merges.items()
              for key in merge.get("pref_keys", [])}
    conflicts = [f"{key} ({owners[key]})" for key in keys if key in owners]
    if conflicts:
        raise ValueError(f"既に別のマージに属する pref_key: {', '.join(conflicts)}")


def rebuild():
    root = config.repo_root()
    subprocess.run([sys.executable, os.path.join(root, "3-apply", "project.py")], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--add")
    ap.add_argument("--delete")
    ap.add_argument("--keys", nargs="+")
    ap.add_argument("--dim")
    ap.add_argument("--statement")
    a = ap.parse_args()
    merges = load_merges()

    if a.add:
        if not a.keys or not a.dim or not a.statement:
            print("[merge] --add には --keys / --dim / --statement が必要です", file=sys.stderr)
            return 1
        prefs = load_profile()
        if prefs is None:
            return 1
        try:
            validate_add(a.add, a.keys, prefs, merges)
        except ValueError as e:
            print(f"[merge] {e}", file=sys.stderr)
            return 1
        merges[a.add] = {"pref_keys": a.keys, "statement": a.statement, "dim": a.dim}
        save_merges(merges); rebuild()
        print(f"追加しました: {a.add} -> {', '.join(a.keys)}")
        return 0

    if a.delete:
        if a.delete not in merges:
            print(f"[merge] 存在しない merge_id: {a.delete}", file=sys.stderr)
            return 1
        del merges[a.delete]
        save_merges(merges); rebuild()
        print(f"削除しました: {a.delete}")
        return 0

    print(f"merges: {len(merges)} 件（--add / --delete で変更）\n")
    for merge_id, merge in merges.items():
        print(f"[{merge_id}] {merge['dim']}  {', '.join(merge['pref_keys'])}")
        print(f"            {merge['statement']}")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
