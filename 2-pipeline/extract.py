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
import json, sys, os, argparse, hashlib, subprocess, re, getpass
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
- kind=edit_marker は「ユーザーがエディタでファイルを直接編集した通知（ファイル名＋編集後スニペット）」
  ＝**最上位信号**。編集後の内容から選好を読み取り、kind は "edit" とする
- kind=rejection はツール実行の拒否・実行の中断。何を拒否したかの文脈が薄い場合は単独で
  選好化せず、前後の user_text と組み合わせて解釈し、kind は "rejection" とする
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
    rows = []
    for n, line in enumerate(open(p, encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise TypeError("object ではありません")
            rows.append(row)
        except (json.JSONDecodeError, TypeError) as e:
            print(f"[extract] 警告: observations.jsonl の壊れた行をスキップ (L{n}: {e})",
                  file=sys.stderr)
    keys = {}
    for o in reversed(rows):
        key, statement = o.get("pref_key"), o.get("statement")
        if isinstance(key, str) and isinstance(statement, str) and key not in keys:
            keys[key] = statement
            if len(keys) >= 60:
                break
    return sorted(f"{k}: {s}" for k, s in keys.items())


def build_request(events):
    keep = [e for e in events
            if e["kind"] in ("user_text", "choice", "edit_marker", "edit_diff", "rejection")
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
    try:
        value = json.loads(text)
        if isinstance(value, list):
            return value
    except (json.JSONDecodeError, TypeError):
        pass
    for fenced in re.findall(r"```json\s*(.*?)```", text, re.S | re.I):
        try:
            value = json.loads(fenced)
            if isinstance(value, list):
                return value
        except json.JSONDecodeError:
            pass
    decoder = json.JSONDecoder()
    for i, char in enumerate(text):
        if char != "[":
            continue
        try:
            value, _ = decoder.raw_decode(text[i:])
            if isinstance(value, list):
                return value
        except json.JSONDecodeError:
            pass
    raise ValueError(f"JSON 配列が見つからない: {text[:200]!r}")


def call_claude(prompt, model=None, timeout=300):
    cmd = ["claude", "-p", "--disallowed-tools", "*"]
    if model:
        cmd += ["--model", model]
    env = {**os.environ, "PREF_ANALYZER_NO_INJECT": "1"}  # 自己注入（hook）を無効化
    if not env.get("USER"):
        try:
            env["USER"] = getpass.getuser()
        except Exception:
            pass
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                       timeout=timeout, cwd=config.data_dir(), env=env)
    if r.returncode != 0:
        details = []
        if r.stderr:
            details.append(f"stderr={r.stderr[:400]}")
        if r.stdout:
            details.append(f"stdout={r.stdout[:400]}")
        suffix = f": {' / '.join(details)}" if details else ""
        raise RuntimeError(f"claude -p failed ({r.returncode}){suffix}")
    return r.stdout


def obs_id(session, pref_key, statement):
    h = hashlib.sha1(f"{session}|{pref_key}|{statement}".encode()).hexdigest()[:10]
    return f"{session[:8]}-{h}"


def normalize(raw, session):
    """LLM 出力 1 件を observation に正規化。不正なら None。"""
    if not isinstance(raw, dict):
        return None
    try:
        pref_key, statement = raw.get("pref_key"), raw.get("statement")
        if (not isinstance(pref_key, str) or not pref_key.strip()
                or not isinstance(statement, str) or not statement.strip()):
            return None
        dim = raw["dim"] if raw["dim"] in DIMS else "process"
        source = raw.get("source") if isinstance(raw.get("source"), dict) else {}
        kind = raw.get("kind") or source.get("kind") or "instruction"
        kind = kind if isinstance(kind, str) else "instruction"
        try:
            confidence = float(raw.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.5
        context = raw.get("context", "global")
        if isinstance(context, list):
            context = ",".join(str(x) for x in context)
        elif not isinstance(context, str):
            context = "global"
        evidence = raw.get("evidence", "")
        if not isinstance(evidence, str):
            evidence = json.dumps(evidence, ensure_ascii=False)
        o = {
            "id": obs_id(session, pref_key, statement),
            "dim": dim, "pref_key": pref_key, "statement": statement,
            "direction": raw.get("direction", "prefers"),
            "evidence": evidence,
            "confidence": max(0.0, min(1.0, confidence)),
            "impact": raw.get("impact") if raw.get("impact") in ("low", "med", "high") else "med",
            "context": context,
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
        for n, line in enumerate(open(path, encoding="utf-8"), 1):
            if not line.strip():
                continue
            try:
                seen.add(json.loads(line)["id"])
            except (json.JSONDecodeError, KeyError, TypeError) as e:
                print(f"[extract] 警告: observations.jsonl の壊れた行をスキップ (L{n}: {e})",
                      file=sys.stderr)
    new = [o for o in obs if o["id"] not in seen]
    needs_newline = os.path.exists(path) and os.path.getsize(path) > 0
    if needs_newline:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            needs_newline = f.read(1) != b"\n"
    with open(path, "a", encoding="utf-8") as f:
        if needs_newline and new:
            f.write("\n")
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
