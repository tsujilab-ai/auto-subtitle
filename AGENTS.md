# AGENTS.md — auto-subtitle

AI エージェント（Claude Code・Codex 等）がこのリポで作業するときの約束。人向けの説明は README.md と docs/ にある。

## 検証コマンド（これが緑になるまで「完了」と言わない）

```bash
python -m unittest discover -s tests -v
```

- CI（`.github/workflows/ci.yml` のジョブ `test`）も同じコマンドを回す。main のマージ条件になっている。
- ロジックの追加・修正はテストを先に書く。バグ修正は失敗するテストで再現してから直す。
- 新しいテストは、実装を一度壊して赤になることを確かめてから緑にする。
- 実装を壊して赤を見る確認（変異テスト）では `PYTHONDONTWRITEBYTECODE=1` を付けて回す。古い `.pyc` が使われて、壊したのに緑・戻したのに赤に見えることがある。
- README 冒頭・docs/concept.md・package.json の description は idea-factory の台帳の名前と概要がそのまま入っている。表現に制約がある案件（医療・健康・金融・法律など、断定や効能をうたえないもの）では、MVP を書く前に言い回しを差し替える。

## 禁止事項

- 依存ライブラリを追加しない（追加が要るなら理由を docs/decisions.md に書いて人間の承認を取る）。
- 秘密値（API キー・トークン・パスワード）・実データ・個人情報・個人メールアドレスをコミットしない。外部 API の鍵は環境変数から読み、テストでは外部 API を呼ばない。
- `main` へ直接 push しない。force push しない。feature ブランチ → PR で進める。
- リポを public にしない（公開はオーナーが決める）。
- `.gitignore` 済みの内部メモ（memory.md / knowledge.md / todo.md / HANDOVER.md / HANDOFF_*.md / REFACTORING_*.md / CODE_REVIEW_*.md / CTO-AUDIT-REPORT.md / .team/）をコミットしない。

## 仕様の置き場

- 何を作るか: docs/requirements.md（受け入れ基準）
- どう作るか: docs/architecture.md
- 方針を変えたら docs/decisions.md に ADR を1件追記する
