# Phase 2 設計案: 注入ブロックの意味的マージ（2026-08-02）

対象の痛み: SessionStart 注入ブロックが **confirmed 50項目 / 10,714 bytes**。
成功指標は「項目数・バイト数の削減率（情報を落とさずに）」。

## 実データで測った内訳

```
total                10,714 bytes  (50項目)
├ statement 部        6,023 bytes  (56%)
├ 末尾（context）部    4,382 bytes  (41%)   ← 重複除去なしの生タグ
└ ヘッダ等               309 bytes   (3%)
```

context 部の実例（1項目の末尾）:
```
（design,workflow,docs,docs / workflow,documentation,global, design,global,
  workflow,workflow,workflow / version-control / coordination,workflow|global）
```

原因は `3-apply/project.py:41`:
```python
ctx = "" if p["contexts"] == ["global"] else f"（{','.join(p['contexts'])}）"
```
observation ごとの `context`（LLM 自由記述）を**重複除去せずそのまま全連結**している。
support=39 の項目は 39 個の生文字列が並ぶ。

observations 733件の context は **124種・うち49%が `workflow`** で統制語彙が無い。
つまりこの 4,382 bytes は情報価値がほぼゼロ。

## 提案: 2段構え

### Step 1: context 描画の是正（機械的・低リスク・即効）— **実装済み 2026-08-02**

> 実測結果: **11,095 → 8,170 bytes（−26%）**、53項目。context 部 4,454 → 約1,530 bytes。
> `3-apply/project.py` に `normalize_contexts()` を追加（区切り文字統一・重複除去・頻度降順・上位3件・
> `global` 除外）。`data/profile.json` は生の contexts を保持したまま（正規化は projection 段階のみ）。
> なお下の baseline は障害復旧前（50項目/10,714 bytes）の数値。復旧で obs 831件・53項目に増えている。

`contexts` を `,` `/` `|` 空白で分割 → trim → 重複除去 → 頻度上位3件のみ表示。
`global` のような無情報タグは除外。

- 効果: **−4,382 → 約 −4,000 bytes（−37%）**、情報損失ほぼゼロ
- 変更範囲: `3-apply/project.py`（必要なら `2-pipeline/aggregate.py`）のみ
- LLM 判断も人手承認も不要

### Step 2: 意味的マージ（本丸）
confirmed 50件を claude -p に渡し、意味的に同一の選好クラスタを提案 → **人が承認** → 永続化。

実データで確認できた重複クラスタ（抜粋）:

| クラスタ | 統合対象 | support |
|---|---|---|
| 設計/実装の役割分担 | `unified-workflow-pattern`(process) / `delegation-model`(autonomy) / `delegate-detail-decisions`(autonomy) | 29 / 18 / 8 |
| 選択肢の列挙と採択 | `recommended-plus-alternatives` / `explicit-option-enumeration` / `discuss-ambiguous`(process) | 39 / 5 / 23 |
| ユーザー自身が実行 | `self-run-manual-steps`(process) / `verify-by-doing`(rigor) | 19 / 17 |
| 簡潔な表示 | `concise-information-display` / `concise-naming` | 10 / 6 |

**dim をまたぐマージが必須**（役割分担クラスタは autonomy と process に分裂している）。

### 採用したマージ（11キー → 5項目）— **ユーザー承認待ち**

統合対象はすべて `review-decisions.json` で人が confirmed にした選好なので、
代表 statement も人の承認を経るまで確定しない。

| merge_id | 統合前（support） | 代表 statement |
|---|---|---|
| `role-split` | `unified-workflow-pattern`(33) / `delegation-model`(24) / `delegate-detail-decisions`(8) | 計画・設計・レビューは Claude、実装は Codex(MCP) と役割を分離し、実装の細部判断はコードエージェント/サブエージェントに一任する |
| `options-with-recommendation` | `recommended-plus-alternatives`(43) / `explicit-option-enumeration`(8) | 選択肢を示すときは推奨案を明示して列挙する。ユーザーはその推奨案を速やかに採択して進行する |
| `user-runs-and-verifies` | `self-run-manual-steps`(25) / `verify-by-doing`(20) | git・docker など環境依存コマンドと妥当性の検証はユーザー自身がターミナルで実行し、結果を報告してから次に進む |
| `concise-output` | `concise-information-display`(12) / `concise-naming`(6) | 情報過多を排除し必須情報に絞る。命名・表記も短く意味が伝わる形にし、冗長・自明な情報は削る |
| `handoff-continuity` | `future-proof-ai-era`(17) / `reference-model-driven-learning`(8) | 後続セッションが参照できる形でドキュメント化し、ハンドオフファイルからコンテキストを引き継いで継続する |

**`discuss-ambiguous`(23) は当初 `options-with-recommendation` に含めていたが外した。**
「一方的に決めず相談して進める」は Claude への指示、「推奨案を速やかに採択する」はユーザー側の行動で、
主語が違う。1文に融合すると「Claude が自分の推奨を自分で採択する」と読めてしまうため、独立させる。

**実測（2026-08-02）: 8,170 → 7,402 bytes / 53 → 47項目（−9%）**
（`discuss-ambiguous` を含む12キー版なら 7,256 bytes / 46項目 だったが、上記の理由で採らない）

検証（`data/CLAUDE.preferences.md` を実際に読んで確認）:
統合元11件の元 statement は0回・代表 statement は各1回・ヘッダ件数と実項目数が一致・
`discuss-ambiguous` は独立項目として1回・`profile.json` の confirmed は53件のまま（projection のみ）。

当初「50 → 35〜38項目」と見込んだが、53件を1件ずつ精査した結果、
**確度の高い重複クラスタは5つ（12キー → 5項目）しか無かった**。
下表のうち上位4つに加え `handoff-continuity`（`future-proof-ai-era` +
`reference-model-driven-learning`）を採用。

マージを見送ったもの（近いが別物）:
- `evidence-driven-verify`（実物を見て判断）と `visual-evidence-preference`（画像証拠で示す）— 方向が逆
- `sequential-validation-before-phase-advance` / `gate-first-implementation` / `incremental-scope`
  — 「検証まで進まない」「構造を先に決める」「小さく刻む」は別々の規律
- `scrutinize-existing`（実装後の充足性確認）と `independent-review-verify`（多角的検証）— 手法が違う

**知見: 注入ブロックの肥大は意味的重複より描画バグの寄与が大きかった**（Step1 −26% > Step2 −11%）。
「50項目もあるのは重複のせい」という当初の見立ては、実測すると外れていた。

## 設計判断（要合意）

### 判断1: マージをどの段階で適用するか
- **(a) aggregate 段階** — profile.json 自体がマージ済みになる。profile.md も簡潔になる。
- **(b) projection 段階（推奨）** — profile.json / profile.md は生のまま維持し、注入時だけ畳む。

(b) を推す理由:
- profile.md は「根拠付きで人が読む一覧」であり、evidence と support の対応を壊さない
- マージ定義が独立レイヤになり、いつでも撤回・修正できる（誤マージからの復旧が容易）
- 733 obs の再集約が不要
- 痛みは「注入ブロックの肥大」であって profile.md ではない

### 判断2: マージ後の support をどう数えるか
単純合算は水増し（同一セッションが複数クラスタ要素を支持しうる）。
→ クラスタ内 `obs_ids` から**一意セッション数を数え直す**。

### 判断3: 永続化と承認フロー
- マージ定義は `data/merges.json`（`review-decisions.json` と同じ位置づけの人手決定レイヤ）
- 承認は既存 `3-apply/review.py` に乗せる（新規ツールを作らない）
- 代表 statement は LLM 生成 → 人が承認・編集

## リスク
- **誤マージによる情報損失**: ニュアンスの違う選好を1文に潰す危険。
  needs_review に残した contradicted 選好（`keep-sensitive-local` 等）と同じ問題。
  → 人手承認を必須にし、(b) により profile.md 側に原文を残すことで緩和する。
- Step 1 だけでも −37% は取れるので、**Step 1 を先に単独で入れて効果を確認する**のが安全。
