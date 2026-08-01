#!/usr/bin/env python3
"""L1: transcript から「ユーザーのエディタ直接編集」を diff として抽出する（最上位信号）。

原理: Claude の Write/Edit の toolUseResult には originalFile（変更直前の全文）が残る。
「Claude が最後に書いた内容」と「次に観測された同ファイルの直前状態」が食い違えば、
その差分はセッション中に**ユーザーがエディタで直接変えた部分**。
Bash / サブエージェントなど変更内容を再現できない操作では追跡状態を破棄し、誤帰属を防ぐ。

観測ポイント（同一 transcript 内・ファイルごとに時系列で照合）:
  - Edit  結果: originalFile = 直前状態 / 適用後 = originalFile に old→new を適用
  - Write 結果: originalFile = 直前状態 / 適用後 = content
  - Read  結果: 全文読取なら直前状態として使える

出力イベント: {"seq", "ts", "kind": "edit_diff", "has_image": false, "path", "text": unified diff}
※ セッション終了後の編集（disk との比較）は帰属が曖昧なため扱わない（Phase 2 検討）。

使い方: python3 1-signals/edit_signals.py <transcript.jsonl>   # 検出結果を表示
"""
import json, sys, os, difflib

MAX_DIFF_CHARS = 1500


def _apply_edit(original, old, new, replace_all):
    return original.replace(old, new) if replace_all else original.replace(old, new, 1)


def _diff(a, b, path):
    lines = list(difflib.unified_diff(
        a.splitlines(), b.splitlines(), lineterm="",
        fromfile=f"claude:{path}", tofile=f"user:{path}", n=1))
    return "\n".join(lines)[:MAX_DIFF_CHARS]


def read(transcript_path):
    """transcript を走査し、ユーザー直接編集の diff イベント列を返す。"""
    known = {}  # path -> {"content": str, "author": "claude"|"user", "seq": int}
    events = []

    def observe_before(path, before, seq, ts):
        """ファイルの「直前状態」を観測。Claude が最後に書いた内容と違えばユーザー編集。"""
        k = known.get(path)
        if k and k["author"] == "claude" and before is not None and before != k["content"]:
            events.append({"seq": seq, "ts": ts, "kind": "edit_diff", "has_image": False,
                           "path": path,
                           "text": f"{os.path.basename(path)} へのユーザー直接編集:\n"
                                   + _diff(k["content"], before, path)})

    with open(transcript_path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            line = line.strip()
            if not line or '"toolUseResult"' not in line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            tur = d.get("toolUseResult")
            if not isinstance(tur, dict):
                continue
            ts = d.get("timestamp")
            if "stdout" in tur or "agentId" in tur:  # Bash / サブエージェントは任意ファイルを変更可能
                known.clear()
            elif "edits" in tur and "filePath" in tur:  # MultiEdit（適用結果は再現しない）
                path, before = tur["filePath"], tur.get("originalFile")
                if before is not None:
                    observe_before(path, before, i, ts)
                known.pop(path, None)
            elif "oldString" in tur and "filePath" in tur:  # Edit
                path, before = tur["filePath"], tur.get("originalFile")
                observe_before(path, before, i, ts)
                if before is not None:
                    after = _apply_edit(before, tur["oldString"], tur["newString"],
                                        tur.get("replaceAll", False))
                    known[path] = {"content": after, "author": "claude", "seq": i}
            elif "content" in tur and "filePath" in tur:  # Write
                path = tur["filePath"]
                observe_before(path, tur.get("originalFile"), i, ts)
                known[path] = {"content": tur["content"], "author": "claude", "seq": i}
            elif isinstance(tur.get("file"), dict):  # Read（全文のときだけ直前状態として使う）
                fi = tur["file"]
                path = fi.get("filePath")
                if (path and fi.get("content") is not None
                        and fi.get("numLines") == fi.get("totalLines") and fi.get("startLine", 1) == 1):
                    observe_before(path, fi["content"], i, ts)
                    known[path] = {"content": fi["content"], "author": "user", "seq": i}
    return events


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: edit_signals.py <transcript.jsonl>", file=sys.stderr); sys.exit(1)
    evs = read(sys.argv[1])
    print(f"[edit_signals] {len(evs)} 件のユーザー直接編集を検出", file=sys.stderr)
    for e in evs:
        print(json.dumps(e, ensure_ascii=False))
