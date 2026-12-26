# auto-subtitle

> **English summary.** `auto-subtitle` turns speech-to-text output into subtitle files. It reads whisper-compatible segments JSON (`{"segments": [{"start", "end", "text"}]}`), reshapes the text into readable cues (display-width line limit with full-width = 2, up to N lines per cue, one sentence per cue, balanced line breaks that avoid splitting words and respect Japanese line-start rules, minimum/maximum display time, overlap removal) and writes SRT or WebVTT. Optionally it rewrites the transcript wording to match a script (difflib alignment; timings are kept). Speech recognition itself is pluggable through a `Transcriber` interface; a faster-whisper adapter is included but faster-whisper is **not** bundled (installing it is the user's decision). Python 3.13 standard library only. MIT licensed.

動画撮影時に録音したセリフを字幕にするための小さな CLI です。文字起こし（whisper 互換の segments JSON）を、**字幕として読みやすい長さと表示時間**に整えて SRT / WebVTT に書き出します。
保守する人は [MAINTAINING.md](MAINTAINING.md) から読んでください。

## 地図

| 場所 | 中身 | 種類 |
|---|---|---|
| [auto_subtitle/](auto_subtitle/) | 本体。`segments.py`（読み込み）・`shape.py`（整形）・`align.py`（台本寄せ）・`writers.py`（書き出し）・`transcribe.py`（音声認識の接続口）・`textutil.py`（文字の掃除と表示幅の計算）・`__init__.py`（名前と説明文）・`__main__.py`（コマンド） | コード |
| [tests/](tests/) | 受け入れ基準のテスト（unittest） | コード |
| [samples/](samples/) | 架空の文字起こしと台本（試し用） | サンプルデータ |
| [docs/](docs/) | 構想・要件・設計・ロードマップ・決定記録 | 文書 |
| [.github/workflows/ci.yml](.github/workflows/ci.yml) | 自動テストの設定 | 設定 |
| [AGENTS.md](AGENTS.md)・[CLAUDE.md](CLAUDE.md) | AI エージェント向けの作業ルール（人が読んでもよい） | AI への指示書 |
| [MAINTAINING.md](MAINTAINING.md) | 保守ガイド（逆引き・確認手順・用語集） | 文書 |

## 誰の何の困りごとか

動画編集者の字幕付け作業。文字起こしエンジンの出力はそのままだと1区切りが長すぎたり、区切りが重なったり、一瞬で消えたりして、字幕としては使いにくい。手で1行ずつ切り直す作業を減らします。

## 現状できること

- whisper / faster-whisper 互換の segments JSON（または segments の配列だけ）を読む。壊れた要素は警告にして飛ばし、残りで字幕を作る
- 字幕用に整形する
  - 1行の表示幅（半角 = 1・全角 = 2。既定 32 = 全角16文字）と1キューの行数（既定2行）を守る
  - 句点（。！？ 等）でキューを分ける。行の折り返しは読点・空白・開き括弧の前を優先し、行の長さを揃える。カタカナ語・英単語・数字の途中では（収まらない長さでない限り）切らない
  - 行頭に句読点・閉じ括弧を置かない（行頭禁則）。小書きの仮名・長音で始まる行も避ける
  - 1区切りを複数キューに分けたら、表示時間を文字数で按分する
  - 時刻の重なりを解消し、最短表示時間（既定 1 秒・次のキューの開始まで）と最長表示時間（既定 7 秒）を守る
- SRT（時刻の区切りはカンマ）・WebVTT（ピリオド）に書き出す。1時間を超える時刻もそのまま書ける。本文の `<` `>` は SRT では全角に、VTT では文字参照にする（タグとして解釈させない）
- **台本寄せ**: 台本テキストがあれば、文字起こしの文面を台本の文面（句読点・表記）に置き換える。時刻は文字起こしのまま。
  - 台本と半分以上一致しない区切り（アドリブ）は文字起こしのまま残す。置き換えた区切りの中の台本に無い部分（「今日はいい天気、最高だね」の「最高だね」）も残し、その字数を標準エラーに出す
  - 録音していない場面の台本・台本の行順が録音と違う文は使わない（同じ文を2回出さない）。使わなかった台本の字数を標準エラーに出す
  - 限界: 長さの近い言い換え（「えーと」→「それでは」）は聞き間違いと区別できず台本の文面になる。1文まるごとの聞き間違い（「はい」→「えい」）は台本に直らない（[ADR-0008](docs/decisions.md)）
- 音声からの文字起こしは `Transcriber` インターフェース経由。faster-whisper が入っていれば使うアダプタを同梱（入っていなければ導入手順を表示して終了コード 1）。`--device auto|cpu|cuda` を選べ、GPU で失敗したら `--device cpu` を案内する

## まだできないこと

- **音声から直接の字幕化（この環境では未検証）**: faster-whisper も ffmpeg も同梱していません。faster-whisper アダプタは偽のモジュールでしかテストしておらず、実物では動かしていません（[ADR-0003](docs/decisions.md)）
- 単語ごとのタイムスタンプ（whisper の `words`）を使った精密な時刻割り当て。今は1区切りの中を文字数で按分するので、話す速さが途中で変わると数百ミリ秒ずれる
- 読む速さ（1秒あたりの文字数）の検査・警告
- 話者名の付与、台本の「名前：台詞」形式の解釈（`#` で始まる行を読み飛ばすだけ）
- 長い台本の寄せ（比べる文字は台本・文字起こしとも 1 万字まで。それを超えたら場面ごとに分けて実行する）
- ASS / TTML など他の字幕形式、字幕の位置・色・フォント
- 文節の判定は「ひらがな → 漢字・カタカナ」の境目を目安にした簡易版（形態素解析はしない）

## 使い方

Python 3.13 の標準機能だけで動きます（依存ライブラリなし）。

```bash
# 文字起こし結果 → SRT（標準出力へ）
python -m auto_subtitle build samples/sample_segments.json

# 台本に寄せて WebVTT をファイルに書く（拡張子 .vtt から形式を決める）
python -m auto_subtitle build samples/sample_segments.json --script samples/sample_script.txt --out movie.vtt

# 1行の幅・行数・表示時間を変える
python -m auto_subtitle build segments.json --max-width 40 --max-lines 1 --min-duration 0.8 --max-duration 6

# 音声から文字起こし（faster-whisper を自分で導入した場合だけ動く）
python -m auto_subtitle transcribe voice.wav --language ja --out segments.json
python -m auto_subtitle transcribe voice.wav --model large-v3-turbo --device cpu --out segments.json
```

`--model` は tiny / base / small（既定）/ medium / large-v3 / large-v3-turbo。large-v3-turbo を faster-whisper が受け付けるかは、この開発環境に faster-whisper が無いため未確認です。

| オプション（build） | 意味 |
|---|---|
| `--format srt\|vtt` | 出力形式。省略時は `--out` の拡張子、それも無ければ srt |
| `--out FILE` / `--force` | 書き出し先（UTF-8・BOM なし）。既にあるファイルは `--force` のときだけ上書き。入力ファイルと同じ場所は `--force` でも拒否 |
| `--script FILE` | 台本（UTF-8）。`#` で始まる行と空行は読まない |
| `--min-ratio 0〜1` | 台本寄せをする一致率の下限（既定 0.6）。下回ったら別の台本とみなして寄せない |
| `--max-width N` | 1行の表示幅（4〜100・既定 32） |
| `--max-lines N` | 1キューの行数（1〜4・既定 2） |
| `--min-duration 秒` / `--max-duration 秒` | 最短・最長表示時間（0.1〜60・既定 1 / 7） |

数値は半角だけを受け付けます（全角数字は使い方の誤りとして終了コード 2）。

終了コード: `0` = 問題なし ／ `1` = 読めない・書けない、または字幕は書いたが一部のセグメントを飛ばした・台本寄せをしなかった（標準エラーの警告を参照） ／ `2` = 使い方の誤り。

標準出力をリダイレクト・パイプしたとき（`> movie.vtt` など）は、`--out` と同じ UTF-8（BOM なし）・LF で書きます（Windows のコマンドプロンプト・Git Bash で確認）。ただし **PowerShell 5.1 の `>` は出力を UTF-16・CRLF に変えて保存する**ので、PowerShell では `--out` を使ってください。端末に表示するときだけ、表示できない文字（絵文字など）は `?` になります。

### 入力の形

```json
{"segments": [
  {"start": 0.0, "end": 2.4, "text": "皆さんこんにちわ、今日は簡単な朝ごはんを作ります。"},
  {"start": 3.0, "end": 9.8, "text": "使うのは卵2個と食パン1枚、それから…"}
]}
```

- `start` / `end` は秒（数値）。`end` が `start` より前・負・100 時間以上・数値でないものは警告にして飛ばす
- `text` が空の要素は無音区間として黙って飛ばす。改行・制御文字・書字方向の制御文字は除く
- ファイルは 5 MB・50,000 区切り・1区切り 5,000 文字まで

## 試し方（架空のサンプル）

`samples/` の料理動画の文字起こしと台本は**架空**です（実在の人物・番組・録音とは関係ありません）。

```bash
python -m auto_subtitle build samples/sample_segments.json --script samples/sample_script.txt
```

「こんにちわ」が台本の「皆さん、こんにちは。」に置き換わり、台本に無い「えーと」は残り、重なっていた区切りは詰められ、18 秒続いた区切りは 7 秒で切られます。

## 検証

```bash
python -m unittest discover -s tests -v
```

## ドキュメント

| 文書 | 中身 |
|---|---|
| [docs/concept.md](docs/concept.md) | 構想（なぜ作るか・誰のためか） |
| [docs/requirements.md](docs/requirements.md) | 要件と受け入れ基準 |
| [docs/architecture.md](docs/architecture.md) | 設計（データの流れ・整形のアルゴリズム） |
| [docs/roadmap.md](docs/roadmap.md) | ロードマップ |
| [docs/decisions.md](docs/decisions.md) | 決定記録（ADR） |
| [AGENTS.md](AGENTS.md) | AI エージェント向けの検証コマンドと禁止事項 |
| [SECURITY.md](SECURITY.md) | 脆弱性の報告窓口 |

## ライセンス

[MIT License](LICENSE)。著作者表記は「つじラボ」です。
