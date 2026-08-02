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

見込み: 53 → 38〜41項目。statement 部 6,329 → 約4,600 bytes。

**Step1 実測 + Step2 見込み: 11,095 → 8,170（実測）→ 約6,400 bytes／53 → 約40項目**

（当初の「−58%」見込みは障害復旧前の 50項目/10,714 bytes を基準にしたもの。
復旧で obs が 831件・confirmed 53項目に増えたため基準が動いている）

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
