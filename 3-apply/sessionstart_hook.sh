#!/bin/sh
# SessionStart hook: 確定済み選好（confirmed）を新規セッションの文脈に注入する。
# 設計判断#1（保存=profile / 適用=projection 分離）の本命経路。
# - profile 不在・選好 0 件のときは何も出さない（project.py 側で保証）
# - extract.py の headless 実行には PREF_ANALYZER_NO_INJECT=1 が付き、自己注入を避ける
[ -n "$PREF_ANALYZER_NO_INJECT" ] && exit 0
DIR="$(cd "$(dirname "$0")" && pwd)"
python3 "$DIR/project.py" --target stdout 2>/dev/null || exit 0
