# preference-analyzer

日々の Claude Code とのやり取りから**ユーザーの好み・判断軸を学習**し、提案や進め方を
ユーザーに寄せる。目的は [goal.md](docs/records/goal.md)(凍結された課題認識)、設計は [design.md](design.md)。

## 層別構成（1→2→3 の処理順）

```
runner.py    オーケストレータ: ~/.claude/projects 走査 → 未処理セッションを 1→2→3 へ
1-signals/   L1 信号: transcript / エディタ直接編集(diff) → 生信号イベント
2-pipeline/  L2 加工: extract(claude -p で選好観測を自動抽出) → aggregate(profile へ集約)
3-apply/     L3 適用: SessionStart hook で confirmed 選好を注入 / 人レビュー CLI
metrics/     効果測定: 修正率・やり直し率の推移（未実装・Phase 2）
```

## 蓄積場所（storage）

- 抽出結果・プロファイルは **コードと分離**して蓄積する。既定は **リポジトリ直下 `data/`**
  （運用が安定するまで場所を明確に管理する方針）。**`data/` の中身は git 追跡外**（`.gitignore`）。
- 置き場所は **環境変数 `PREF_ANALYZER_DATA` で任意に上書き可能**
  （例: `PREF_ANALYZER_DATA=~/.preference-analyzer`）。解決はコード唯一の入口 `config.py`。

| ファイル（`data/` 配下） | 役割 |
|---|---|
| `observations.jsonl` | **蓄積本体**（追記専用の生観測ログ・source 付き。id はセッション+内容ハッシュで冪等） |
| `profile.json` | 集約プロファイル（機械可読 SSOT・observations から再生成可能な派生物） |
| `profile.md` | 人が読む草案 |
| `sources.json` | 観測対象プロジェクトの allowlist（人が編集） |
| `ledger.json` | セッション処理台帳（処理済み・skip・error） |
| `review-decisions.json` | 人レビューの確定/却下（pref_key 単位） |
| `<session>.events.jsonl` | セッション別の中間生信号 |

## Phase 1 — 実装済み

```bash
# 日常運用はこれ1本: 未処理セッションを走査 → 抽出 → 集約 → 注入ブロック更新
python3 runner.py            # --dry-run で対象確認 / --limit N / --min-idle 分
# error は失敗回数3回まで処理対象。成長した skipped-thin は自動的に再処理
# 3件連続 error なら run を中断し、成功0の run では attempts を消費しない
# （全体障害で全セッションの retry budget を焼き切らないための安全弁）
# 抽出器は claude -p（headless）。抽出→ data/observations.jsonl へ追記

# needs_review をピンポイントで人が確定/却下（決定#2）
python3 3-apply/review.py                   # 一覧
python3 3-apply/review.py --confirm <key>   # 適用へ昇格（profile / 注入ブロックも自動更新）

# SessionStart hook の登録（ユーザーが自分で実行。Claude からのグローバル設定変更は不可）
python3 3-apply/install_hook.py

# 定期実行の登録（同上。0/6/12/18 時の 15 分に runner.py を回す）
python3 install_schedule.py                 # --uninstall で解除
launchctl kickstart -p gui/$(id -u)/com.preference-analyzer.runner   # 即時実行で動作確認
```

**定期実行に cron を使ってはいけない。** macOS の cron から起動した `claude -p` は認証情報を
解決できず `Not logged in` で即終了する（USER 環境変数を補っても解決しない）。
LaunchAgent はユーザーの GUI セッション内で動くため認証が通る。
経緯と実測は `docs/records/2026-08-02-cron-auth-failure.md`。

### 信号源（1-signals/）
- `transcript_reader.py` — user 発話 / AskUserQuestion 選択 / ツール拒否・実行中断 / 画像添付 /
  `edited_text_file` attachment によるエディタ直接編集マーカー（ファイル名＋編集後スニペット）。
  旧形式の編集通知文言による推測検出は行わない
- `edit_signals.py` — **エディタ直接編集の diff**（最上位信号）。Claude の Write/Edit 結果に残る
  `originalFile`（変更直前の全文）と「Claude が最後に書いた内容」を時系列照合し、
  セッション中のユーザー修正を unified diff 化する。Bash・サブエージェント・MultiEdit のように
  適用結果を再現できない操作では追跡を破棄し、Claude 側の変更をユーザーへ誤帰属しない

## 設計の要点
- **保存(独立 profile) と 適用(projection) を分離**。適用は SessionStart hook（confirmed のみ注入）。
- **基本自動・高影響/低確度のみ人確認**（`needs_review`）。confirmed への自動昇格は
  「confidence>=0.7 かつ impact!=high かつ **2セッション以上で支持**」。90日以上更新のない選好は確度減衰。
  prefers / avoids が混在する選好は `contradicted` として人レビューへ送る。
- **信号はユーザー由来のみ**（Claude 自身の出力は選好源にしない＝自己強化バイアス回避）。
  抽出用 headless セッションは sentinel＋cwd 分離で観測対象から除外（自己参照ループ防止）。
- transcript 抜粋は抽出時に `claude -p` 経由で Anthropic API に送られる
  （Claude Code が既に送信している範囲を超えず、第三者サービスには出さない）。

## 次（Phase 2）
- 効果測定（metrics/）: covered 次元での修正率・やり直し率の推移。
- 矛盾・進化の扱い（retire）、文脈別 projection（セッションの文脈に合う選好だけ注入）。
- 注入ブロックの意味的マージ（重複する選好の統合）。セッション終了後の編集（disk 比較）の帰属付け。
