#!/usr/bin/env python3
"""L1: Claude Code transcript(.jsonl) → コンパクトな生信号イベント列。

選好抽出に効く「ユーザー由来」信号だけを抜く（assistant 本文・一般 tool 出力は落とす）:
  - user_text   : ユーザーが打った指示 / FB（type:"text" or 文字列のみ。tool結果は除外）
  - choice      : AskUserQuestion への回答（tool_result 内 "answered"）
  - edit_marker : "modified ... by the user or linter"（tool_result 内・エディタ直接編集の痕跡＝最上位信号）
  - attachment  : 画像添付（スクショ視覚 FB）

使い方: python3 1-signals/transcript_reader.py <transcript.jsonl> [-o events.jsonl]
"""
import json, sys, argparse, os, re
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

PATH_RE = re.compile(r'(/[\w./-]+\.\w+)')

def _tr_text(it):
    c = it.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return ""

EDIT_PHRASES = ("modified, either by the user", "by the user or a linter",
                "had been modified on disk since you last read")

# 自分自身の headless 抽出セッション（extract.py が投げるプロンプト）を捨てる目印
SENTINEL = "[preference-analyzer-extract]"

def has_edit_phrase(s):
    return any(p in s for p in EDIT_PHRASES)

def read(path):
    events = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            typ = d.get("type")
            ts = d.get("timestamp") or (d.get("message", {}) or {}).get("timestamp")
            if typ == "attachment":
                events.append({"seq": i, "ts": ts, "kind": "attachment", "has_image": True, "text": ""})
                continue
            if typ != "user":
                continue
            content = (d.get("message") or {}).get("content")
            items = [content] if isinstance(content, str) else (content or [])
            text_parts, has_image = [], False
            for it in items:
                if isinstance(it, str):
                    text_parts.append(it); continue
                if not isinstance(it, dict):
                    continue
                t = it.get("type")
                if t == "text" and it.get("text"):
                    text_parts.append(it["text"])
                elif t == "image":
                    has_image = True
                elif t == "tool_result":
                    s = _tr_text(it)
                    if s.strip().startswith("Your questions have been answered"):
                        events.append({"seq": i, "ts": ts, "kind": "choice", "has_image": False, "text": s[:1200]})
                    # 一般 tool_result（Read/Bash 等）は選好信号でないので捨てる
            # edit_marker: 本文・tool_result・toolUseResult(メタ) を横断走査（エディタ直接編集の痕跡）
            blob = json.dumps(d.get("toolUseResult", ""), ensure_ascii=False) + "\n" + "\n".join(text_parts)
            if has_edit_phrase(blob):
                m = PATH_RE.search(blob)
                p = m.group(1) if m else None
                # 自己参照ノイズ（analyzer 自身の編集・transcript 自体）は落とす。
                # ※ 信頼できるエディタ編集信号は Phase 1（file-history-snapshot / git diff）で扱う。
                selfref = p and ("preference-analyzer" in p or ".claude/projects" in p or p.endswith(".jsonl"))
                if not selfref:
                    events.append({"seq": i, "ts": ts, "kind": "edit_marker", "has_image": False,
                                   "path": p, "text": blob[:400]})
            txt = "\n".join(p for p in text_parts if p).strip()
            if txt.startswith(SENTINEL):
                return []  # 自己参照セッション（抽出プロンプト）は丸ごと捨てる
            if txt or has_image:
                events.append({"seq": i, "ts": ts, "kind": "user_text", "has_image": has_image, "text": txt[:4000]})
    return events

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("transcript"); ap.add_argument("-o", "--out", default=None)
    a = ap.parse_args()
    events = read(a.transcript)
    out = a.out or config.data_path(os.path.splitext(os.path.basename(a.transcript))[0] + ".events.jsonl")
    with open(out, "w", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    from collections import Counter
    c = Counter(e["kind"] for e in events)
    print(f"[transcript_reader] {os.path.basename(a.transcript)}: {len(events)} events {dict(c)} -> {out}", file=sys.stderr)

if __name__ == "__main__":
    main()
