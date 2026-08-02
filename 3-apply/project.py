#!/usr/bin/env python3
"""L3 適用: profile.json → Claude が読む「選好ブロック」を生成（projection）。

confirmed（自動適用可）＋人が確認済みの選好だけを、簡潔な directive として書き出す。
needs_review は載せない（角度が上がってから）。

出力先（--target）:
  - block  : CLAUDE.md に貼れる markdown ブロック（既定・MVP）
  - stdout : 標準出力（SessionStart hook から注入する用途。Phase 1+ の本命経路）

将来: 3-apply/sessionstart_hook.sh がこの stdout を SessionStart で注入し、
文脈(context)で絞り込む。今は confirmed 全件を出す。
"""
import json, sys, os, argparse, re
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

MARK_BEGIN = "<!-- BEGIN preference-analyzer (auto-generated; do not edit by hand) -->"
MARK_END = "<!-- END preference-analyzer -->"
MERGES = "merges.json"

def load_profile():
    p = config.data_path("profile.json")
    if not os.path.exists(p):
        return []
    return json.load(open(p, encoding="utf-8"))["preferences"]


def load_merges():
    p = config.data_path(MERGES)
    if not os.path.exists(p):
        return {}
    return json.load(open(p, encoding="utf-8"))


def applied_prefs(prefs):
    return [p for p in prefs if p["status"] == "confirmed"]


def normalize_contexts(contexts):
    """自由記述 context を頻度順のタグ（最大3件）に正規化する。"""
    counts = {}
    first_seen = {}
    for context in contexts:
        for token in re.split(r"[,/|、\s]+", context):
            token = token.strip().lower()
            if not token or token == "global":
                continue
            if token not in counts:
                counts[token] = 0
                first_seen[token] = len(first_seen)
            counts[token] += 1
    return sorted(counts, key=lambda token: (-counts[token], first_seen[token]))[:3]


def merge_prefs(prefs, merges):
    """confirmed 選好に人手の意味的マージを projection として適用する。"""
    confirmed = applied_prefs(prefs)
    if not merges:
        return confirmed
    confirmed_by_key = {p["pref_key"]: p for p in confirmed}
    merge_by_key = {}
    for merge_id, merge in merges.items():
        for key in merge.get("pref_keys", []):
            merge_by_key.setdefault(key, merge_id)

    out = []
    emitted = set()
    for pref in confirmed:
        merge_id = merge_by_key.get(pref["pref_key"])
        if merge_id is None:
            out.append(pref)
            continue
        if merge_id in emitted:
            continue
        emitted.add(merge_id)
        merge = merges[merge_id]
        members = [confirmed_by_key[key] for key in merge.get("pref_keys", [])
                   if key in confirmed_by_key]
        if not members:
            continue
        out.append({
            "pref_key": merge_id,
            "statement": merge["statement"],
            "dim": merge["dim"],
            "contexts": [context for member in members
                         for context in member.get("contexts", [])],
            "status": "confirmed",
        })
    return out


def render_block(prefs, merges=None):
    ap = merge_prefs(prefs, merges or {})
    lines = [MARK_BEGIN,
             "## ユーザーの好み・進め方（preference-analyzer が学習）",
             f"<!-- {len(ap)} 件・profile.json 由来。更新は `python3 3-apply/project.py` -->",
             ""]
    by_dim = {}
    for p in ap:
        by_dim.setdefault(p["dim"], []).append(p)
    for dim in sorted(by_dim):
        for p in by_dim[dim]:
            contexts = normalize_contexts(p["contexts"])
            ctx = f"（{','.join(contexts)}）" if contexts else ""
            statement = p["statement"].replace("<!--", "").replace("-->", "")
            lines.append(f"- {statement}{ctx}")
    lines += ["", MARK_END, ""]
    return "\n".join(lines)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["block", "stdout"], default="block")
    a = ap.parse_args()
    prefs = load_profile()
    projected = merge_prefs(prefs, load_merges())
    block = render_block(projected)
    n = len(projected)
    if a.target == "stdout":
        if n:  # 0 件なら何も注入しない（SessionStart hook 用）
            print(block)
    else:
        out = config.data_path("CLAUDE.preferences.md")
        open(out, "w", encoding="utf-8").write(block)
        print(f"[project] confirmed {n} 件 -> {out}", file=sys.stderr)
        print(block)

if __name__ == "__main__":
    main()
