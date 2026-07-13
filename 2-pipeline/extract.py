#!/usr/bin/env python3
"""L2 抽出: 生信号イベント → 選好 observation（Phase 1: claude -p で自動抽出）。

抽出器は `claude -p`（headless）。イベント列とスキーマを1つのプロンプトに束ねて渡し、
JSON 配列で observations を受け取る。Phase 0 の「リクエストを人手で Claude に読ませる」
運用は --print-request で残す。

自己参照ノイズ対策:
  - 抽出の headless 実行は cwd を <data>/ にする（transcript が allowlist 対象の
    プロジェクト dir に混ざらない）
  - プロンプト先頭に SENTINEL を置き、transcript_reader が sentinel 付きセッションを捨てる

observation スキーマ（1件）:
  { id, dim, pref_key, statement, direction(prefers|avoids|observed),
    evidence(根拠の引用), confidence(0-1), impact(low|med|high),
    context(タスク種別等), source:{session, kind(instruction|feedback|choice|edit|rejection)} }

id は「セッション+pref_key+statement」のハッシュ（再実行しても同じ → 冪等・重複追記防止）。

使い方:
  python3 2-pipeline/extract.py <events.jsonl> [--model M] [--print-request]
    # 既定: claude -p で抽出し <data>/observations.jsonl へ追記（既存 id はスキップ）
"""
import json, sys, os, argparse, hashlib, subprocess, re
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

SENTINEL = "[preference-analyzer-extract]"

DIMS = ("communication", "process", "decision_criteria", "structure",
        "rigor", "autonomy", "tech", "presentation")

PROMPT_HEAD = SENTINEL + """
あなたはユーザー選好の抽出器。以下は Claude Code セッションから抜いた「ユーザー由来」の
生信号イベント列（[番号|種別] 本文）。ここから、ユーザーの好み・判断軸・進め方の傾向を
observation として抽出し、**JSON 配列のみ**を出力せよ（前置き・コードフェンス・ツール使用は禁止）。

抽出方針:
- 根拠は**ユーザーの発話・選択・修正のみ**（Claude の出力への言及は選好源にしない）
- 一度きり・弱い根拠は confidence を低く（0.5 前後）。choice / edit 由来は強い信号
- kind=edit_diff は「Claude が書いた内容をユーザーがエディタで直接修正した diff」＝**最上位信号**。
  何をどう直したか（削った/言い換えた/構造を変えた）から選好を読み取り、kind は "edit" とする
- そのセッション固有の作業指示（「Xを直して」等）は選好ではない。**セッションを跨いで
  再現しそうな一般傾向だけ**を抽出する
- 同じ趣旨は既存の pref_key に揃える（下の「既存 pref_key」参照。無ければ新設: kebab-case）
- dim は次から: """ + " / ".join(DIMS) + """
- impact: その選好を誤って適用した時の悪影響の大きさ（low|med|high）
- context: 適用場面タグ（docs / dashboard / design / workflow / global 等）

各要素のスキーマ:
{"dim":"...","pref_key":"...","statement":"...(日本語・簡潔)","direction":"prefers|avoids|observed",
 "evidence":"...(イベント番号つき引用)","confidence":0.0,"impact":"low|med|high",
 "context":"...","kind":"instruction|feedback|choice|edit|rejection"}
"""


def load_events(events_path):
    return [json.loads(l) for l in open(events_path, encoding="utf-8") if l.strip()]


def existing_pref_keys():
    p = config.data_path("observations.jsonl")
    if not os.path.exists(p):
        return []
    keys = {}
    for l in open(p, encoding="utf-8"):
        if l.strip():
            o = json.loads(l)
            keys[o["pref_key"]] = o["statement"]
    return sorted(f"{k}: {s}" for k, s in keys.items())


def build_request(events):
    keep = [e for e in events if e["kind"] in ("user_text", "choice", "edit_marker", "edit_diff")
            and not e.get("text", "").startswith("[Image: source")]
    n_img = sum(1 for e in events if e["kind"] == "attachment")
    lines = [f"[{i}|{e['kind']}] " + " ".join(e.get("text", "").split())[:600]
             for i, e in enumerate(keep)]
    keys = existing_pref_keys()
    keys_block = ("\n# 既存 pref_key（同じ趣旨はこれに揃える）\n" + "\n".join(keys)) if keys else ""
    return (PROMPT_HEAD + keys_block
            + f"\n\n# events (user-derived, {len(keep)} 件; 視覚FB添付 {n_img} 件)\n"
            + "\n".join(lines)
            + "\n\n# 出力: JSON 配列のみ。")


def parse_json_array(text):
    """応答から JSON 配列を取り出す（コードフェンス・前置きに耐性）。"""
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        raise ValueError(f"JSON 配列が見つからない: {text[:200]!r}")
    return json.loads(m.group(0))


def call_claude(prompt, model=None, timeout=300):
    cmd = ["claude", "-p", "--disallowed-tools", "*"]
    if model:
        cmd += ["--model", model]
    env = {**os.environ, "PREF_ANALYZER_NO_INJECT": "1"}  # 自己注入（hook）を無効化
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                       timeout=timeout, cwd=config.data_dir(), env=env)
    if r.returncode != 0:
        raise RuntimeError(f"claude -p failed ({r.returncode}): {r.stderr[:400]}")
    return r.stdout


def obs_id(session, pref_key, statement):
    h = hashlib.sha1(f"{session}|{pref_key}|{statement}".encode()).hexdigest()[:10]
    return f"{session[:8]}-{h}"


def normalize(raw, session):
    """LLM 出力 1 件を observation に正規化。不正なら None。"""
    try:
        dim = raw["dim"] if raw["dim"] in DIMS else "process"
        kind = raw.get("kind") or raw.get("source", {}).get("kind") or "instruction"
        o = {
            "id": obs_id(session, raw["pref_key"], raw["statement"]),
            "dim": dim, "pref_key": raw["pref_key"], "statement": raw["statement"],
            "direction": raw.get("direction", "prefers"),
            "evidence": raw.get("evidence", ""),
            "confidence": max(0.0, min(1.0, float(raw.get("confidence", 0.5)))),
            "impact": raw.get("impact") if raw.get("impact") in ("low", "med", "high") else "med",
            "context": raw.get("context", "global"),
            "source": {"session": session, "kind": kind},
        }
        return o
    except (KeyError, TypeError, ValueError):
        return None


def extract(events_path, session=None, model=None):
    """events → observations（正規化済み）。"""
    session = session or os.path.basename(events_path).split(".")[0]
    events = load_events(events_path)
    prompt = build_request(events)
    out = call_claude(prompt, model=model)
    obs = [normalize(r, session) for r in parse_json_array(out)]
    obs = [o for o in obs if o]
    ts = max((e.get("ts") or "" for e in events), default="")
    for o in obs:
        o["source"]["ts"] = ts  # セッション末尾の時刻（recency 減衰に使う）
    return obs


def append_observations(obs):
    """observations.jsonl へ追記（既存 id はスキップ）。追記件数を返す。"""
    path = config.data_path("observations.jsonl")
    seen = set()
    if os.path.exists(path):
        seen = {json.loads(l)["id"] for l in open(path, encoding="utf-8") if l.strip()}
    new = [o for o in obs if o["id"] not in seen]
    with open(path, "a", encoding="utf-8") as f:
        for o in new:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    return len(new)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("events")
    ap.add_argument("--session", default=None, help="既定: ファイル名から推定")
    ap.add_argument("--model", default=None)
    ap.add_argument("--print-request", action="store_true",
                    help="抽出プロンプトを表示するだけ（Phase 0 の手動運用）")
    a = ap.parse_args()
    if a.print_request:
        print(build_request(load_events(a.events)))
        return
    obs = extract(a.events, session=a.session, model=a.model)
    n = append_observations(obs)
    print(f"[extract] {len(obs)} obs 抽出 / {n} 件を新規追記 -> observations.jsonl", file=sys.stderr)


if __name__ == "__main__":
    main()
