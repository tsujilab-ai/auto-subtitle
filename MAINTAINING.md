# 保守ガイド

このリポ（auto-subtitle）を AI を使わずに保守するための案内です。使い方は [README.md](README.md)、設計は [docs/architecture.md](docs/architecture.md) にあります。ここは「直したいときにどこを触り、どう確かめるか」だけを書きます。

## ファイルの種類

テキストエディタで直せます。Python 3.13 の標準機能だけで動き、外部ライブラリは使っていません。

| 種類 | 例 | 何か | 直すときの注意 |
|---|---|---|---|
| 普通のコード | [auto_subtitle/shape.py](auto_subtitle/shape.py) | 人が書いた Python。AI なしで動く | 直したら下の「直したあとの確認」を回す |
| テスト | [tests/test_shape.py](tests/test_shape.py) | unittest。コードの約束を固定する | 値を変えたら対応するテストも直す（下の逆引き表） |
| 設定 | [.github/workflows/ci.yml](.github/workflows/ci.yml) | GitHub 上で自動テストを回す設定 | 回すコマンドはこの文書の確認手順と同じ |
| 文書 | [docs/requirements.md](docs/requirements.md) | 要件・設計・決定記録 | 数値や挙動を変えたら手で合わせる（自動検査なし） |
| AI への指示書 | [AGENTS.md](AGENTS.md)・[CLAUDE.md](CLAUDE.md) | AI に渡す作業ルール。人が読んでもよい | 本文は AI の動きを決める。変えるなら意図を持って |

## どの文書が現行か

仕様の正本は [docs/requirements.md](docs/requirements.md)（何を作るか・受け入れ基準）、[docs/architecture.md](docs/architecture.md)（どう作るか）、[docs/decisions.md](docs/decisions.md)（決定記録 ADR）の3つです（[AGENTS.md](AGENTS.md) の「仕様の置き場」）。README の「現状できること」と食い違ったら、これらと実際のコードを見て、README を直します。方針を変えたら ADR を1件足します。

## 地図

README の「地図」節を見てください: [README.md](README.md)。

## よくある作業（逆引き）

「テスト」欄は、その値を固定しているテストです。値を1件変えて全テストを回し、確かめた結果を書いています。

| やりたいこと | 触るファイル | 確かめ方 |
|---|---|---|
| 最長表示時間・最短表示時間・1行の幅・行数の**既定値**を変える | [auto_subtitle/shape.py](auto_subtitle/shape.py) の `ShapeOptions`（CLI の `--help` の既定表示はここから自動で変わる）。**手で合わせる所**: [README.md](README.md) の「現状できること」（既定 32・2行・1秒・7秒）、`build` のオプション表、「試し方」の「18 秒続いた区切りは 7 秒で切られます」、[docs/decisions.md](docs/decisions.md) の ADR-0004（既定 32・2行）。ADR は書き換えず、新しい ADR を末尾に追記する（[AGENTS.md](AGENTS.md)） | 既定値を1つずつ変えて全テストを回した結果: 最短表示時間 1 秒→0.9 秒は赤（[tests/test_shape.py](tests/test_shape.py) の `test_zero_length_segment_gets_min_duration` と [tests/test_cli.py](tests/test_cli.py) の `test_script_alignment_reports_adlib_kept_inside_segment`）。**最長表示時間 7 秒→6 秒、1行の幅 32→30、行数 2→3 は全部緑のまま**（固定するテストなし）。変えたら `python -m auto_subtitle build samples/sample_segments.json --help` と上の文書を目で突き合わせる |
| 台本寄せで、セグメントごとに置き換えるかを決める一致率（0.5）を変える | [auto_subtitle/align.py](auto_subtitle/align.py) の `SEGMENT_MIN_RATIO`。テスト: [tests/test_align.py](tests/test_align.py) の `test_segment_ratio_boundary`（0.5 を 0.55 にして全テストを回すと、このテスト1件が赤になるのを確認）。**手で合わせる所**: [README.md](README.md) の「台本と半分以上一致しない区切り…」の行、[docs/architecture.md](docs/architecture.md) の台本寄せ 4 番、[docs/requirements.md](docs/requirements.md) の F6、[docs/decisions.md](docs/decisions.md) に新しい ADR を追記（古い ADR は書き換えない） | 全テスト。テストの期待値も新しい値に直す |
| 台本寄せ全体の一致率の既定（0.6）を変える | [auto_subtitle/align.py](auto_subtitle/align.py) の `DEFAULT_MIN_RATIO`。テスト内を検索してもこの定数・0.6 を固定するテストは見つからなかった（実際に値を変えての確認はしていない）。**手で合わせる所**: [README.md](README.md) のオプション表、[docs/decisions.md](docs/decisions.md) に新しい ADR を追記（古い ADR は書き換えない） | 全テスト＋`python -m auto_subtitle build samples/sample_segments.json --script samples/sample_script.txt` の出力を目で確認 |
| 行頭に置かない文字を増減する | 句読点・閉じ括弧だけなら [auto_subtitle/shape.py](auto_subtitle/shape.py) の `NO_LINE_START`。小書きの仮名・長音は同じファイルの `AVOID_LINE_START`。注意: `SENTENCE_END`・`SOFT_BREAK`・`OPENERS` は文の区切りや折り返し位置の判定（同ファイル）と台本寄せ（[auto_subtitle/align.py](auto_subtitle/align.py)）にも使われ、変えると整形結果全体が変わる。[tests/test_shape.py](tests/test_shape.py) は同じ定数を使って「行頭に来ない」ことを見るので、定数を変えてもテストは赤にならない（変更ミスを検出できない）。**手で合わせる所**: [README.md](README.md) の「行頭に句読点・閉じ括弧を置かない…小書きの仮名・長音」の行、[docs/requirements.md](docs/requirements.md) の F3、[docs/architecture.md](docs/architecture.md) | 全テスト＋サンプルの出力を目で確認 |
| 出力形式（SRT / VTT）の書式を変える | [auto_subtitle/writers.py](auto_subtitle/writers.py)。テスト: [tests/test_writers.py](tests/test_writers.py)・[tests/test_cli.py](tests/test_cli.py)。**手で合わせる所**: [README.md](README.md) の SRT / WebVTT の説明、[docs/requirements.md](docs/requirements.md) の F5 | 全テスト |

## 直したあとの確認

1. `python -m unittest discover -s tests -v` — 全部 `OK`（失敗 0）になること。CI（[.github/workflows/ci.yml](.github/workflows/ci.yml)）が回すコマンドはこれ1つだけで、同じものです。件数は増減するので、この文書には書きません
2. 手で見る: `python -m auto_subtitle build samples/sample_segments.json --script samples/sample_script.txt` — 標準エラーに「台本寄せ: 一致率 …」「N キュー（srt）…」の要約、標準出力に字幕が出る。終了コード 0
3. テストが古い `.pyc`（実行済みコードの控え）を使って結果を取り違えるのを避けるため、コードを壊して赤を見る確認では環境変数 `PYTHONDONTWRITEBYTECODE=1` を付けて回す（[AGENTS.md](AGENTS.md)）。Git Bash: `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -v`。PowerShell: `$env:PYTHONDONTWRITEBYTECODE=1` を打ってから `python -m unittest discover -s tests -v`

## 壊れたとき

| 症状 | まず見る所 | よくある原因 |
|---|---|---|
| `build` が終了コード 1 で「JSON として読めません」 | 入力ファイルの中身 | 壊れた JSON。実際に壊れたファイルで同じ表示と終了コード 1 になるのを確認済み |
| 終了コード 2 と usage（使い方）が出る | 標準エラーの1行 | オプションの値が範囲外（例: `--max-width 3` は 4〜100 のみ）・全角数字 |
| 終了コード 1 だが字幕は出ている | 標準エラーの警告 | 一部のセグメントを飛ばした、または台本寄せをしなかった（一致率が `--min-ratio` 未満） |
| `transcribe` が導入手順を出して終了する | [auto_subtitle/transcribe.py](auto_subtitle/transcribe.py) の `INSTALL_GUIDE` | faster-whisper（音声認識ライブラリ）が未導入。同梱していない（[docs/decisions.md](docs/decisions.md) ADR-0003） |
| PowerShell で `>` に保存した字幕が文字化け | README の「使い方」 | PowerShell 5.1 の `>` は UTF-16 で保存する。`--out` を使う |

## AI なしでは保守できない所

なし。コード・テストとも通常の Python で、AI を前提にしていません。

ただし次は、このリポの環境では確かめられていません。
- `transcribe`（音声から文字起こし）: faster-whisper と ffmpeg が無く、実物では動かしていない（偽のモジュールでのテストのみ）。モデルのダウンロードを伴うため、この整理でも実行していません（未実行）
- 実際の動画編集ソフトでの字幕の見え方

## 用語集

| 言葉 | 意味 |
|---|---|
| 字幕（キュー / cue） | 画面に出す1まとまりの字幕。開始時刻・終了時刻・1〜数行の文字 |
| segments JSON | 音声認識の出力。`{"segments": [{"start", "end", "text"}]}` の形（秒と文字） |
| whisper / faster-whisper | 音声を文字にする既存の音声認識ソフト。このリポは同梱せず、結果の JSON か、導入済みなら呼び出しだけを担当する |
| SRT / WebVTT | 字幕ファイルの形式。時刻の区切りが SRT はカンマ、WebVTT はピリオド |
| 台本寄せ | 文字起こしの文面を、台本の文面（句読点・表記）に置き換える機能。時刻は文字起こしのまま |
| 行頭禁則 | 句読点・閉じ括弧を行の先頭に置かない日本語の組版ルール |
| ADR | 決定記録。[docs/decisions.md](docs/decisions.md) に「なぜそうしたか」が番号付きで入っている |
| idea-factory | 作者の Claude Code 作業環境の呼び名。このリポの雛形を作ったツール。使い方を知る必要はない |
