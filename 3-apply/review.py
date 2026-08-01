#!/usr/bin/env python3
"""L3 人レビュー: needs_review の選好をピンポイントで確認し confirmed/rejected を記録。

決定は data/review-decisions.json（pref_key -> "confirmed"|"rejected"）に保存し、
aggregate.py が profile 生成時に反映する（confirmed=適用へ昇格 / rejected=除外）。
決定後は aggregate.py と project.py を自動実行し、profile と注入ブロックへ即時反映する。
決定#2「基本自動・高影響/低確度のみ人確認」の人手ゲート。

使い方:
  python3 3-apply/review.py                  # needs_review 一覧
  python3 3-apply/review.py --confirm <key>  # 適用へ昇格
  python3 3-apply/review.py --reject  <key>  # 除外
"""
import json, sys, os, argparse, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

DEC = "review-decisions.json"

def load_dec():
    p = config.data_path(DEC)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}

def save_dec(d):
    json.dump(d, open(config.data_path(DEC), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

def load_profile():
    p = config.data_path("profile.json")
    if not os.path.exists(p):
        print("[review] profile.json がありません。先に runner.py または aggregate.py を実行してください",
              file=sys.stderr)
        return None
    return json.load(open(p, encoding="utf-8"))["preferences"]

def rebuild():
    root = config.repo_root()
    subprocess.run([sys.executable, os.path.join(root, "2-pipeline", "aggregate.py")], check=True)
    subprocess.run([sys.executable, os.path.join(root, "3-apply", "project.py")], check=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm")
    ap.add_argument("--reject")
    a = ap.parse_args()
    prefs = load_profile()
    if prefs is None:
        return 1
    dec = load_dec()
    key, decision = (a.confirm, "confirmed") if a.confirm else (a.reject, "rejected")
    if key:
        if key not in {p.get("pref_key") for p in prefs}:
            print(f"[review] 警告: profile.json に存在しない pref_key: {key}", file=sys.stderr)
            return 1
        dec[key] = decision; save_dec(dec)
        rebuild()
        print(f"{decision}: {key}  -> profile / 注入ブロックを更新")
        return 0
    rev = [p for p in prefs if p["status"] == "needs_review"]
    print(f"needs_review: {len(rev)} 件（--confirm/--reject <pref_key> で決定）\n")
    for p in rev:
        mark = dec.get(p["pref_key"], "-")
        print(f"[{mark:9}] {p['pref_key']}  (確度{p['confidence']}/影響{p['impact']}/支持{p['support']})")
        print(f"            {p['statement']}")

if __name__ == "__main__":
    sys.exit(main() or 0)
