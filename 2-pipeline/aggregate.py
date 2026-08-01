#!/usr/bin/env python3
"""L2 集約: observations.jsonl → profile.json ＋ profile.md（人が読む）。

pref_key で束ね、支持数・確度・影響度から status を決める:
  - **confirmed（自動適用）**: 高確度・低リスク
    （confidence>=0.7 かつ impact!=high かつ **複数セッションで支持** n_sessions>=2）
  - **needs_review（人がピンポイント確認）**: 高影響 or 低確度 or 単一セッションのみ
    （＝意図・背景を読み切れない部分。決定#2 の方針）
recency: 最終観測（source.ts）が STALE_DAYS より古い選好は確度を減衰（選好は変わる）。
prefers / avoids が混在する選好は contradicted として人レビューへ送る。
3-apply はこのうち confirmed（＋人が確認して confirmed に上げたもの）だけを注入する。

使い方: python3 2-pipeline/aggregate.py [observations.jsonl] [-o profile.json]
"""
import json, sys, argparse, os, datetime
from collections import defaultdict, Counter
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

STALE_DAYS = 90
STALE_PENALTY = 0.15

def staleness_penalty(last_ts):
    if not last_ts:
        return 0.0  # 時刻不明（Phase 0 の手動 obs 等）は減衰しない
    try:
        last = datetime.datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
        age = (datetime.datetime.now(datetime.timezone.utc) - last).days
        return STALE_PENALTY if age > STALE_DAYS else 0.0
    except ValueError:
        return 0.0

def combine_conf(cs, n_sessions, last_ts=""):
    base = max(cs)
    bonus = min(0.05 * (n_sessions - 1), 0.15)
    return round(max(0.0, min(0.97, base + bonus - staleness_penalty(last_ts))), 2)

def decide_status(conf, impact, n_sessions):
    if impact == "high" or conf < 0.7 or n_sessions < 2:
        return "needs_review"
    return "confirmed"

def load_decisions():
    p = config.data_path("review-decisions.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}

def aggregate(obs):
    decisions = load_decisions()  # pref_key -> confirmed|rejected（人レビュー）
    valid = []
    for o in obs:
        key = o.get("pref_key") if isinstance(o, dict) else None
        if not isinstance(key, str) or not key.strip():
            print("[aggregate] 警告: pref_key が不正な observation をスキップ", file=sys.stderr)
            continue
        valid.append(o)
    obs = list({o["id"]: o for o in valid}.values())  # id で dedup（冪等）
    groups = defaultdict(list)
    for o in obs:
        groups[o["pref_key"]].append(o)
    prefs = []
    for key, os_ in groups.items():
        if decisions.get(key) == "rejected":
            continue  # 人が却下 → プロファイルから除外
        support = len(os_)
        sources = [(o.get("source") or {}) for o in os_]
        n_sessions = len({source.get("session") for source in sources})
        last_seen = max((source.get("ts", "") for source in sources), default="")
        cs = []
        for o in os_:
            try:
                cs.append(float(o.get("confidence", 0.5)))
            except (TypeError, ValueError):
                cs.append(0.5)
        conf = combine_conf(cs, n_sessions, last_seen)
        impact = "high" if any(o.get("impact") == "high" for o in os_) else \
                 "med" if any(o.get("impact") == "med" for o in os_) else "low"
        statement = Counter(o["statement"] for o in os_).most_common(1)[0][0]
        dim_counts = Counter(o["dim"] for o in os_)
        dim = sorted(dim_counts, key=lambda d: (-dim_counts[d], d))[0]
        dims = sorted(dim_counts)
        contexts = sorted({o.get("context", "global") for o in os_})
        kinds = sorted({source.get("kind", "instruction") for source in sources})
        evidence = sorted({str(o.get("evidence", "")) for o in os_})[:3]
        n_prefers = sum(o.get("direction") == "prefers" for o in os_)
        n_avoids = sum(o.get("direction") == "avoids" for o in os_)
        direction = "prefers" if n_prefers > n_avoids else \
                    "avoids" if n_avoids > n_prefers else "observed"
        contradicted = n_prefers > 0 and n_avoids > 0
        # status: 人の decision が最優先、無ければ自動判定
        status = "confirmed" if decisions.get(key) == "confirmed" else \
                 "needs_review" if contradicted else decide_status(conf, impact, n_sessions)
        prefs.append({
            "pref_key": key, "dim": dim, "dims": dims, "statement": statement,
            "support": support, "n_sessions": n_sessions, "confidence": conf, "impact": impact,
            "direction": direction, "n_prefers": n_prefers, "n_avoids": n_avoids,
            "contradicted": contradicted,
            "contexts": contexts, "signal_kinds": kinds, "last_seen": last_seen,
            "status": status, "reviewed": decisions.get(key, None),
            "evidence": evidence, "obs_ids": [o["id"] for o in os_],
        })
    # confirmed を上に、確度降順
    order = {"confirmed": 0, "needs_review": 1}
    prefs.sort(key=lambda p: (order[p["status"]], -p["confidence"]))
    return prefs

def to_md(prefs):
    conf = [p for p in prefs if p["status"] == "confirmed"]
    rev = [p for p in prefs if p["status"] == "needs_review"]
    out = ["# 選好プロファイル（草案 / profile.md）\n",
           f"observations {sum(p['support'] for p in prefs)} 件 → 選好 {len(prefs)} 件"
           f"（自動適用 {len(conf)} / 要確認 {len(rev)}）\n",
           "> confirmed=高確度・低リスク（自動適用候補）/ needs_review=高影響 or 低確度（人が確認）\n"]
    def row(p):
        return (f"- **{p['statement']}**  \n"
                f"  `{p['pref_key']}` | dim={'/'.join(p['dims'])} | 確度 {p['confidence']} | "
                f"支持 {p['support']}({p['n_sessions']}session) | 影響 {p['impact']} | "
                f"文脈 {','.join(p['contexts'])} | 信号 {','.join(p['signal_kinds'])}  \n"
                f"  根拠: {p['evidence'][0]}")
    out.append("\n## 自動適用候補（confirmed）\n")
    out += [row(p) for p in conf] or ["（なし）"]
    out.append("\n## 要確認（needs_review・ピンポイントで人が確認）\n")
    out += [row(p) for p in rev] or ["（なし）"]
    return "\n".join(out) + "\n"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("observations", nargs="?", default=None,
                    help="既定: <data>/observations.jsonl")
    ap.add_argument("-o", "--out", default=None, help="既定: <data>/profile.json")
    a = ap.parse_args()
    obs_path = a.observations or config.data_path("observations.jsonl")
    a.out = a.out or config.data_path("profile.json")
    obs = [json.loads(l) for l in open(obs_path, encoding="utf-8") if l.strip()]
    prefs = aggregate(obs)
    json.dump({"version": 1, "preferences": prefs}, open(a.out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    md = a.out.replace(".json", ".md")
    open(md, "w", encoding="utf-8").write(to_md(prefs))
    print(f"[aggregate] {len(obs)} obs -> {len(prefs)} prefs "
          f"({sum(1 for p in prefs if p['status']=='confirmed')} confirmed / "
          f"{sum(1 for p in prefs if p['status']=='needs_review')} needs_review)")
    print(f"  -> {a.out} / {md}")

if __name__ == "__main__":
    main()
