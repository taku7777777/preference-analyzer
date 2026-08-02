#!/usr/bin/env python3
"""オーケストレータ: ~/.claude/projects を走査し、未処理セッションを 1→2→3 に流す。

  transcript → events(1-signals) → observations(2-pipeline/extract)
  → profile(2-pipeline/aggregate) → 注入ブロック(3-apply/project)

管理ファイル（<data>/ 配下）:
  - sources.json : 観測対象プロジェクトの allowlist（初回実行時に雛形を生成 → 人が編集）
  - ledger.json  : セッション処理台帳 {session_id: {project, mtime, processed_at, status, ...}}

処理条件:
  - allowlist のプロジェクト dir 内の *.jsonl のみ
  - mtime が --min-idle 分より古い（書きかけ・実行中セッションを避ける）
  - error は失敗3回まで自動再試行、成長した skipped-thin は自動再処理
  - done の mtime 更新は --reprocess 指定時のみ再処理
  - user 由来イベントが --min-events 件未満のセッションは skip 扱いで台帳に記録

使い方:
  python3 runner.py                 # 走査 → 未処理を抽出 → 集約 → projection 更新
  python3 runner.py --dry-run       # 何を処理するか表示するだけ
  python3 runner.py --limit 5       # 今回処理するセッション数の上限
"""
import json, os, sys, argparse, subprocess, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

sys.path.insert(0, os.path.join(config.repo_root(), "1-signals"))
sys.path.insert(0, os.path.join(config.repo_root(), "2-pipeline"))
import transcript_reader
import edit_signals
import extract

PROJECTS_DIR = os.path.expanduser("~/.claude/projects")

DEFAULT_SOURCES = {
    "_comment": "観測対象プロジェクトの allowlist（~/.claude/projects/ 配下の dir 名）。"
                "例: \"-Users-<you>-github-<repo>\"。ls ~/.claude/projects/ で確認して記入する。",
    "projects": [],
}


def load_sources():
    p = config.data_path("sources.json")
    if not os.path.exists(p):
        json.dump(DEFAULT_SOURCES, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"[runner] sources.json を新規作成（allowlist を確認・編集可）: {p}", file=sys.stderr)
    return json.load(open(p, encoding="utf-8"))["projects"]


def load_ledger():
    p = config.data_path("ledger.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"sessions": {}}


def save_ledger(ledger):
    json.dump(ledger, open(config.data_path("ledger.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def candidates(projects, ledger, min_idle_min, reprocess):
    """処理対象 (session_id, transcript_path, project, mtime) を古い順に返す。"""
    out = []
    cutoff = datetime.datetime.now().timestamp() - min_idle_min * 60
    for proj in projects:
        d = os.path.join(PROJECTS_DIR, proj)
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if not fn.endswith(".jsonl"):
                continue
            path = os.path.join(d, fn)
            sid = fn[:-6]
            mtime = os.path.getmtime(path)
            if mtime > cutoff:
                continue  # まだ動いている可能性 → 次回
            rec = ledger["sessions"].get(sid)
            if rec:
                status = rec.get("status")
                changed = rec.get("mtime") != mtime
                if status == "error":
                    if not reprocess and rec.get("attempts", 0) >= 3:
                        continue
                elif status == "skipped-thin":
                    if not changed:
                        continue
                elif not (reprocess and changed):
                    continue
            out.append((sid, path, proj, mtime))
    return sorted(out, key=lambda x: x[3])


def process_session(sid, path, proj, mtime, ledger, model, min_events, dry_run):
    try:
        events = transcript_reader.read(path)
        if events:  # sentinel セッション（空）には編集信号検出も不要
            events = sorted(events + edit_signals.read(path), key=lambda e: e["seq"])
        n_user = sum(1 for e in events
                     if e["kind"] in ("user_text", "choice", "edit_marker", "edit_diff", "rejection"))
        if n_user < min_events:
            if not dry_run:
                ledger["sessions"][sid] = {
                    "project": proj, "mtime": mtime, "status": "skipped-thin",
                    "n_events": n_user, "processed_at": now_iso()}
            return ("skip", 0)
        if dry_run:
            return ("would-extract", n_user)
        ev_path = config.data_path(f"{sid}.events.jsonl")
        with open(ev_path, "w", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        obs = extract.extract(ev_path, session=sid, model=model)
        n_new = extract.append_observations(obs)
        ledger["sessions"][sid] = {"project": proj, "mtime": mtime, "status": "done",
                                   "n_events": n_user, "n_obs": len(obs), "n_new": n_new,
                                   "processed_at": now_iso()}
        return ("done", n_new)
    except Exception as e:
        if not dry_run:
            prev = ledger["sessions"].get(sid, {})
            error = " ".join(str(e).splitlines())[:300]
            ledger["sessions"][sid] = {
                "project": proj, "mtime": mtime, "status": "error",
                "attempts": prev.get("attempts", 0) + 1,
                "error": error, "processed_at": now_iso()}
        return ("error", 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=10, help="今回処理する上限（既定10）")
    ap.add_argument("--min-idle", type=int, default=60, help="この分数より新しいセッションは見送る")
    ap.add_argument("--min-events", type=int, default=5, help="user由来イベントがこれ未満なら skip")
    ap.add_argument("--model", default=None, help="抽出に使う claude -p のモデル")
    ap.add_argument("--reprocess", action="store_true", help="mtime が変わった処理済みも再処理")
    a = ap.parse_args()

    projects = load_sources()
    if not projects:
        print(f"[runner] 観測対象が未設定。{config.data_path('sources.json')} の projects に "
              "対象プロジェクト（~/.claude/projects/ 配下の dir 名）を記入してください", file=sys.stderr)
        return
    ledger = load_ledger()
    cands = candidates(projects, ledger, a.min_idle, a.reprocess)
    print(f"[runner] 対象候補 {len(cands)} 件（allowlist {len(projects)} プロジェクト・"
          f"処理済み {len(ledger['sessions'])} 件）")

    total_new, done, errors = 0, 0, 0
    consecutive_errors = 0
    error_attempts_before = {}
    processed = 0
    for sid, path, proj, mtime in cands[:a.limit]:
        attempts_before = ledger["sessions"].get(sid, {}).get("attempts", 0)
        status, n = process_session(sid, path, proj, mtime, ledger, a.model, a.min_events, a.dry_run)
        processed += 1
        error_detail = ledger["sessions"].get(sid, {}).get("error", "") if status == "error" else ""
        print(f"  [{status}] {proj.split('-')[-1]}/{sid[:8]} " +
              (f"(+{n} obs)" if status == "done" else f"({n} events)" if n else
               f"{error_detail}"))
        if status == "done":
            done += 1; total_new += n
        if status == "error":
            errors += 1
            consecutive_errors += 1
            if not a.dry_run:
                error_attempts_before[sid] = attempts_before
        else:
            consecutive_errors = 0
        if not a.dry_run:
            save_ledger(ledger)  # 1件ごとに保存（途中失敗に強く）
        if consecutive_errors >= 3:
            print("[runner] 3件連続失敗のため中断（全体障害の可能性）")
            break

    if a.dry_run:
        print(f"[runner] dry-run 終了（{processed} 件を処理）")
        return
    if done == 0 and errors >= 2:
        for sid, attempts in error_attempts_before.items():
            ledger["sessions"][sid]["attempts"] = attempts
        save_ledger(ledger)
        print(f"[runner] 成功0・エラー{errors}件のため全体障害と判断し、"
              "この run の attempts 消費を取り消しました")
    if total_new:
        subprocess.run([sys.executable, os.path.join(config.repo_root(), "2-pipeline", "aggregate.py")], check=True)
        subprocess.run([sys.executable, os.path.join(config.repo_root(), "3-apply", "project.py")],
                       check=True, stdout=subprocess.DEVNULL)
        print(f"[runner] profile / 注入ブロックを更新（新規 obs {total_new} 件）")
    print(f"[runner] 完了: {done} セッション処理 / 新規 obs {total_new} / エラー {errors}")


if __name__ == "__main__":
    main()
