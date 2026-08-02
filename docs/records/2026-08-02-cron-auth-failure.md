# cron 経由の抽出が全滅していた障害の診断

日付: 2026-08-02

## 症状
2026-08-01 18:15 に crontab を登録して以降、cron からの runner.py 実行が
**4回連続で新規 observation 0 件**。全対象セッションが `error` になっていた。

```
[runner] 完了: 0 セッション処理 / 新規 obs 0 / エラー 3
```

ledger.json には `"error": "claude -p failed (1): "` と記録されるだけで、
**理由が空文字**。runner.log に至ってはセッションIDのみで理由が一切出ない。

## 診断の経過（すべて実測）

### 1. 手動実行では成功する
```
$ python3 2-pipeline/extract.py data/0274f72e-....events.jsonl
[extract] 17 obs 抽出 / 17 件を新規追記 -> observations.jsonl
```
→ セッション固有の問題ではなく、実行環境の問題。

### 2. 最小環境で再現
```
$ echo "Say OK" | env -i HOME="$HOME" PATH=... claude -p --disallowed-tools "*"
Not logged in · Please run /login
EXIT=1
```
**このメッセージは stdout に出る。** extract.py は `r.stderr` しか見ていなかったため
エラー理由が空文字になり、12時間以上原因が不可視だった。

### 3. 環境変数の二分探索（Terminal から env -i）
| 追加した変数 | 結果 |
|---|---|
| `USER=takuto` | exit 0（成功） |
| `LOGNAME=takuto` | exit 1 `Not logged in` |
| `SHELL=/bin/zsh` | exit 1 `Not logged in` |

→ `USER` が無いと `claude` が認証情報を解決できない。macOS の cron は `USER` を設定しない。
**この時点では「USER が根本原因」と判断した。**

### 4. 実 cron での反証（→ 上の判断を撤回）
USER 補完を実装した状態で 12:15 の cron が実行され、**同じエラーで失敗した**:
```
[error] sekisho/c7c0c1a5 claude -p failed (1): stdout=Not logged in · Please run /login
```
runner.log にエラー理由が出ているのは今回の修正の効果。つまり新コードは確実に走っており、
**USER 補完が有効な状態でも実 cron では認証できない**。

`env -i` は Terminal から起動する以上、**同じ security session を継承する**ため実 cron と等価ではなかった。
USER 欠落と実 cron の失敗は、同じメッセージを出す**別々の原因**だった。

### 5. 認証情報の保存先
`~/.claude/.credentials.json` は存在しない。`settings.json` に `apiKeyHelper` の設定も無い。
→ 認証情報は **macOS Keychain** に保存されている。

## 現在の結論（未確定を含む）
- **確定**: 実 cron から `claude -p` は認証できない。USER の設定では解決しない（4/4 実行で失敗）。
- **有力仮説（未検証）**: cron で起動されたプロセスはユーザーの GUI/Aqua security session に属さないため
  login keychain に到達できず、`claude` が「未ログイン」と判断する。
  この仮説が正しければ、**cron というランチャを使う限り修正不能**で、
  ユーザーセッション内で動く LaunchAgent 等へ移す必要がある。
- 検証方法: LaunchAgent を1つ入れて実際に走らせるのが最短（インストールはユーザー権限）。

## 対処と検証結果（2026-08-02 12:30 追記）
crontab を削除し、LaunchAgent（`com.takuto.preference-analyzer`）へ移行。
`launchctl kickstart` で即時実行した結果:

```
[done] sekisho/9045885b (+19 obs)
[done] sekisho/c7c0c1a5 (+18 obs)
[done] policy/0274f72e (+20 obs)
[done] policy/0fefd38f (+10 obs)
[done] policy/24c33f15 (+12 obs)
[done] sekisho/c99fcd30 (+19 obs)
[runner] 完了: 6 セッション処理 / 新規 obs 98 / エラー 0
```

- observations 733 → **831**、ledger の error は **0 件**（`Counter({'done': 91, 'skipped-thin': 61})`）
- profile: 66 prefs（50 confirmed / 16 needs_review）→ **88 prefs（53 confirmed / 35 needs_review）**
- 実行中に `claude -p`（pid 57540）が LaunchAgent の子プロセスとして2分以上生存していることを確認。
  cron 下では1秒未満で `Not logged in` 死していたため、認証経路の差が実行時間にも表れている。

**この結果が示すのは「cron では動かず LaunchAgent では動く」ことまでで、keychain 仮説を証明してはいない。**
上の「有力仮説（未検証）」の位置づけは変えない。

なお `kickstart` は calendar トリガと同じ `gui/<uid>` ドメインでプロセスを起こすため、
この実行は定期実行の検証として有効（18:15 の自然発火を待つ必要はない）。

## 実施した修正（コード側）
| # | 対象 | 内容 |
|---|---|---|
| 1 | `2-pipeline/extract.py` `call_claude()` | env に `USER` が無ければ `getpass.getuser()` で補完（ランチャ非依存） |
| 2 | 同上 | 非ゼロ終了時の RuntimeError に **stdout も含める**（`stderr=... / stdout=...`） |
| 3 | `runner.py` | `status == "error"` のとき runner.log にエラー理由を1行で出力 |

修正1は実 cron では効かなかったが、無害かつランチャ非依存の堅牢化として残す。
**実際に効いたのは 2 と 3**（今回の原因特定はこの2つが無ければ不可能だった）。
テスト 29件 → 34件（`python3 -m pytest tests/ -q`）。

## 運用上の副作用
- **retry budget の焼き切れ**: error は attempts 3 回で恒久停止する仕様のため、
  全セッション共通の障害が起きると**触れたセッションから順に永久に処理されなくなる**。
  今回 9045885b が attempts=3 に到達していた（手動で 0 にリセット済み・計6件）。
  → 「N 件連続失敗したら attempts を増やさずに run を中断する」等の対策を検討する価値がある（未実装・要相談）。
  （→ 同日 `3fa6513` で実装。3件連続 error で run を中断し、成功0かつ error 2件以上の run は
  全体障害とみなして attempts 消費を巻き戻す。「同じ run に成功が1件でもあったか」で
  セッション固有の失敗と環境要因を区別する）
- 診断中に `0274f72e` を手動 extract したため obs が 17 件先行して入っている（716 → 733）。
  id が「セッション+pref_key+statement」のハッシュで冪等なため、再処理しても二重計上されない。
