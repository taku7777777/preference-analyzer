#!/usr/bin/env python3
"""L3 人レビュー: needs_review の選好をピンポイントで確認し confirmed/rejected を記録。

決定は data/review-decisions.json（pref_key -> "confirmed"|"rejected"）に保存し、
aggregate.py が profile 生成時に反映する（confirmed=適用へ昇格 / rejected=除外）。
決定#2「基本自動・高影響/低確度のみ人確認」の人手ゲート。

使い方:
  python3 3-apply/review.py                  # needs_review 一覧
  python3 3-apply/review.py --confirm <key>  # 適用へ昇格
  python3 3-apply/review.py --reject  <key>  # 除外
  ※ 変更後は python3 2-pipeline/aggregate.py で profile を再生成する。
"""
import json, sys, os, argparse
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

DEC = "review-decisions.json"

def load_dec():
    p = config.data_path(DEC)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}

def save_dec(d):
    json.dump(d, open(config.data_path(DEC), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm")
    ap.add_argument("--reject")
    a = ap.parse_args()
    dec = load_dec()
    if a.confirm:
        dec[a.confirm] = "confirmed"; save_dec(dec)
        print(f"confirmed: {a.confirm}  -> aggregate.py を再実行して反映"); return
    if a.reject:
        dec[a.reject] = "rejected"; save_dec(dec)
        print(f"rejected: {a.reject}  -> aggregate.py を再実行して反映"); return
    prefs = json.load(open(config.data_path("profile.json"), encoding="utf-8"))["preferences"]
    rev = [p for p in prefs if p["status"] == "needs_review"]
    print(f"needs_review: {len(rev)} 件（--confirm/--reject <pref_key> で決定）\n")
    for p in rev:
        mark = dec.get(p["pref_key"], "-")
        print(f"[{mark:9}] {p['pref_key']}  (確度{p['confidence']}/影響{p['impact']}/支持{p['support']})")
        print(f"            {p['statement']}")

if __name__ == "__main__":
    main()
