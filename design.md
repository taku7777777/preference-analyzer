# preference-analyzer — 構成と計画

## 0. 目的（[goal.md](docs/records/goal.md) の要約）

日々の Claude Code 等とのやり取りから**ユーザーの好み・判断軸を継続的に学習**し、
提案や進め方をユーザーに寄せて、業務を快適にする。信号は対話だけでなく
**エディタでの直接修正**も含める。「どう進めるのを好むか」「判断基準は何か」を
正確に蓄積し、日々のタスク実行・提案に反映する。

---

## 1. アナライザが出すべき出力の形（例）

> 下表は「アナライザが出すべき出力」の形を示す例（一般化済み）。dimension / 傾向 / 根拠 / 確度
> の4点で1選好を表す。confidence は少数セッションからの推定なら「中」に留め、継続観測で
> 上げ下げする。実際の観測結果は git 追跡外の `data/profile.md` に生成される。

| # | dimension | 観測されうる傾向の例 | 根拠となる信号の例 | 確度 |
|---|---|---|---|---|
| P1 | 検証スタイル | **実物を見て判断する**。抽象説明より描画/実データ | 成果物をスクショ・実出力で確認し、見た目で改善指示 | 高 |
| P2 | 表現 | **簡潔さ・冗長排除**。命名は短く意味が伝わる形 | 自明な単位・冗長表現の削除指示、短い名前への改名 | 高 |
| P3 | 構造 | **関心の分離と順序の明示**。taxonomy を重視 | 層分離の指示、番号付き dir（処理順）、一貫命名 | 高 |
| P4 | 読み解き | データだけでなく**「どう読むか・どう動くか」の枠組み**を求める | 「この指標をどう活用？」「どう読み解けば？」という質問 | 高 |
| P5 | 誠実さ | **不確実性の明示を好む**（確度ラベル・非公式の注記） | 出典・確度を問う質問。overclaim への否定的 FB | 中〜高 |
| P6 | 意思決定 | **曖昧な設計判断は決めつけず一緒に議論**したい | 「解像度が高くないので議論したい」という明言 | 中〜高 |
| P7 | 適正水準 | **文脈に対する over-engineering を嫌う**。fit-for-purpose | 「この用途に厳密統計は過剰」という本人指摘 | 中〜高 |
| P8 | 進め方 | **推奨案＋代替**を提示されると即断。自分で議題を回す | AskUserQuestion で推奨を選択、番号での短い進行指示 | 中 |
| P9 | 編集行動 | **気になれば自分でエディタ直編集**（＝重要信号） | Claude が書いた文書の本人による直接修正（diff で検知） | 中 |

**メタ観察**: 対話に出ない微修正（エディタ直接編集）こそ最上位の選好信号。
これを取りこぼさない設計にする（P9 → `1-signals/edit_signals.py`）。

---

## 2. アーキテクチャ（3層 — ユーザーの L1/L2/L3 モデルに合わせる）

```
L1 信号（何が観測可能か）        L2 抽出・モデル化（どう蓄積・加工）      L3 反映（どう提案・実行に活かす）
──────────────           ─────────────────────────          ────────────────────
Claude Code transcript   ┌─ Extractor（LLM）:               ┌─ Surface:
  ~/.claude/projects/*.jsonl│   会話断片 → 選好観測             │   CLAUDE.md/memory の
  - user 指示/FB          │   {dim, 方向, 根拠, 確度, source} │   「選好」節を生成・更新
  - AskUserQuestion 選択   │                                  │   → Claude が読み込み提案に反映
  - system: ユーザー修正    ├─ Aggregator:                    │
  - attachment: スクショFB  │   観測を安定 statement に集約     ├─ Human-in-the-loop:
  - file-history-snapshot  │   支持数/新しさ/矛盾/進化を管理    │   レビュー待ち行列（確定/却下/編集）
エディタ編集の diff        │                                  │
  git history / snapshot   └─ Store:                         └─ Feedback loop:
    （Claude出力→本人最終）      profile.json（版管理）＋           covered次元の「修正率」推移で
（既存）Claude memory           observations.jsonl（追記・追跡可）    効いたか測定 → 精度改善
```

- **L1 の主信号は transcript**（対話・選択・修正マーカー・スクショ・file-history）。
  監視ツールの OTEL ログはツール使用量には使えるが、選好は transcript が圧倒的に濃い。
- **エディタ編集**は `file-history-snapshot` ＋ git diff（Claude が書いた版 vs 本人最終版）で捕捉。
- 監視リポジトリで確立した流儀を再利用: **ローカル完結・層分離・自己検証・確度ラベル**。

---

## 3. 選好スキーマ

### 3.1 dimension（選好の軸）
- `communication`（簡潔/冗長、命名、言語、粒度）
- `process`（反復-視覚/実データ駆動、検証したがる、着手前に議論）
- `decision_criteria`（適正水準、単純さ＞網羅、意味的正しさ、誠実/校正）
- `structure`（関心の分離、命名一貫、順序）
- `rigor`（どこまで厳密に）
- `autonomy`（どこまで任せてよいか／確認したいか）
- `tech`（技術スタック・手法の好み）
- `presentation`（推奨＋代替の提示形式 等）

### 3.2 observation（1件の生観測・追記専用）
```json
{ "id":"...", "dim":"communication", "statement":"命名は短く意味重視",
  "direction":"prefers", "evidence":"『USDは単位で自明→削除』", 
  "source":{"session":"...","ts":"...","kind":"edit|feedback|choice|instruction"},
  "confidence":0.6, "context":{"task_type":"docs"} }
```

### 3.3 preference statement（集約後・適用対象）
- 複数 observation を束ねた安定選好。`support`（支持数）/`last_seen`/`confidence`/
  `status`（proposed|confirmed|retired）/`contradictions` を持つ。
- **文脈タグ**（docs/実装/レビュー等）で「文脈依存の選好」を分離
  （例: 説明は厚く、ドキュメントは簡潔）。

---

## 4. フェーズ計画（MVP から）

| Phase | 内容 | 産物 | 狙い |
|---|---|---|---|
| **0 MVP** ✅ | 直近 transcript を読み、LLM で選好観測を抽出→レビュー用 profile 草案を出力。人が確認して CLAUDE.md/memory に反映 | `extract.py` / `profile.md` 草案 | **価値を最速で検証**。低インフラ・手動 |
| **1 編集信号＋集約** ✅ 2026-07-14 | 抽出自動化(claude -p)・複数セッション横断(runner+台帳)・エディタ直接編集の diff 信号化(`edit_signals.py`)・SessionStart hook 注入 | `runner.py` / `edit_signals.py` / `install_hook.py` | 継続学習の運用に乗せる。最上位信号（P9）を取り込む |
| **2 文脈化・自動化・効果測定** | 文脈別選好、矛盾/進化の扱い、定期実行、covered次元の「修正率」推移で効果測定 | scheduler / metrics | 過学習防止・改善の可視化 |
| **3 実時間・多ツール** | hook で信号を live 捕捉、Claude Code 以外にも拡張 | hook 統合 | 常時学習 |

Phase 1 実装メモ（2026-07-14）: エディタ編集は git/file-history でなく **transcript 内
toolUseResult.originalFile の時系列照合**で捕捉（帰属が正確・追加依存なし）。抽出の
headless セッションは sentinel＋cwd=data/ で観測対象から自己排除。SessionStart hook の
user-level 登録は Claude の権限外のため `3-apply/install_hook.py` をユーザーが実行する。

---

## 5. 主要な設計判断・リスク

- **プライバシー**: transcript は機微。監視ツール同様**ローカル完結**、外部送出しない。
- **過学習を避ける**: 一度きりの発言で断定しない。**支持数＋新しさ**で確度、
  適用は**人のレビュー確定後**（P6「議論して決めたい」に合致）。
- **矛盾・進化**: 選好は変わる。recency 重み＋版管理。旧選好は retire、上書きしない（追跡可能に）。
- **文脈依存**: 「常に簡潔」ではなく「docsは簡潔・説明は厚い」等。context タグ必須。
- **自己強化のバイアス**: Claude が既に適応した後の応答は「適応後」であり生の選好ではない。
  信号は**ユーザー側の発話・修正・選択**に限定し、Claude の出力自体は選好源にしない。
- **成功の定義（要合意）**: 目的は「修正が減る・提案が当たる」。指標案＝
  **covered次元での修正率/やり直し率の低下**、AskUselQuestion で推奨案が選ばれる率。

---

## 6. 決定事項（2026-07-13 合意）

1. **適用先 = 保存と適用を分離**。保存は**独立 profile（SSOT・豊かなスキーマ）**、
   適用は薄い projection で Claude の読む場所へ注入。projection の本命は **SessionStart hook**
   （確定済み・文脈に合う選好だけを注入 → 自動適用・CLAUDE.md を汚さない・コンテキスト節約）。
   MVP は projection を簡易（生成した memory ファイル or CLAUDE.md 自動生成ブロック）で始め、
   育ったら hook へ格上げ。
2. **自動化 = 基本自動更新。ただし選択的に人確認**。各選好に確度＋影響度＋status を持たせ、
   **高確度・低リスクは自動適用**、**低確度 / 高影響 / 意図が読み切れないものは review queue**へ
   隔離してピンポイントで人が確認（角度を上げる）。
3. **成功指標 = covered 次元での修正率 / やり直し率の低下**、推奨案が選ばれる率。
4. **スコープ = 当面 Claude Code のみ**。
5. **リポジトリ構造 = 層別 dir**（下記 §7）。
6. **蓄積場所 = コードと分離。既定は repo 直下 `data/`（git 追跡外）**。運用安定まで場所を
   明確に管理するため repo 直下とし、`PREF_ANALYZER_DATA` で任意に上書き可能（解決は `config.py`）。
   蓄積本体は `data/observations.jsonl`（追記専用）、`profile.json/md` は再生成可能な派生物。

## 7. リポジトリ構造（層別）

信号 → 加工 → 適用 の 1→2→3 を dir 名で明示（監視ツールの流儀を踏襲）。

```
preference-analyzer/
├── design.md
├── docs/records/   時点の記録（goal.md ほか。artifact-policy 第7版）
├── work/           作業中間物（タスク単位・権威なし）
├── 1-signals/     L1 抽出: transcript / エディタ編集 → 生信号レコード
│   ├── transcript_reader.py   # ~/.claude/projects/*.jsonl を読む
│   ├── edit_signals.py        # file-history-snapshot / git diff で「本人が直した箇所」
│   └── signals.schema.md      # 生信号の型（kind: instruction|feedback|choice|edit|rejection）
├── 2-pipeline/    L2 加工: 抽出→集約→profile 保存
│   ├── extract.py             # LLM: 会話断片 → observation（dim/方向/根拠/確度/source/context）
│   ├── aggregate.py           # observation → preference statement（支持数/新しさ/矛盾/status）
│   ├── observations.jsonl     # 追記専用・追跡可能
│   ├── profile.json           # SSOT（確定＋pending＋retired、確度・影響度・context）
│   └── schema.md
├── 3-apply/       L3 適用: projection + 人レビュー
│   ├── project.py             # 確定・文脈適合の選好 → 注入用テキスト生成
│   ├── sessionstart_hook.sh   # SessionStart で project.py の出力を注入（本命）
│   └── review.py              # review queue の確認 CLI（pending を confirm/edit/reject）
└── metrics/       効果測定: 修正率 / やり直し率の推移
```

## 8. Phase 0（MVP）実装計画

**狙い**: 直近 transcript から選好草案を出し、価値と抽出精度を最速で検証（低インフラ）。

1. `1-signals/transcript_reader.py`: 指定 transcript(.jsonl) を読み、**user 発話・
   AskUserQuestion 選択・system のユーザー修正マーカー・attachment 有無**を軽量イベント列に。
2. `2-pipeline/extract.py`: イベント列を LLM に渡し、**observation の配列**を JSON で得る
   （dim/statement/direction/evidence/confidence/context/source）。プロンプトに §3 スキーマを固定。
3. `2-pipeline/aggregate.py`: observation を dim×statement で束ね、支持数・確度を集約して
   `profile.json` 草案 ＋ 人が読む `profile.md` を出力。
4. **人レビュー**: profile.md を確認 → 確定分を `3-apply/project.py` が注入テキスト化
   （MVP は memory ファイル or CLAUDE.md ブロックに手貼り）。
5. **検証**: 抽出結果が §1 の手動観測（P1〜P9）とどれだけ一致するかで抽出精度を自己評価。

**依存**: Python3＋LLM 呼び出し（ローカル完結の方針。API か手元モデルかは実装時に決定）。
まず直近の実セッションの transcript を教師データ兼テストに使う。
