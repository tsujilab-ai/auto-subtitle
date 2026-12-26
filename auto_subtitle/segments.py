"""文字起こし結果（whisper 互換の segments JSON）の読み込みと検証。

受け付ける形:
    {"segments": [{"start": 0.0, "end": 2.5, "text": "こんにちは"}, ...], ...}   # whisper / faster-whisper の出力
    [{"start": 0.0, "end": 2.5, "text": "こんにちは"}, ...]                    # segments の配列だけ

時刻は秒（数値）。内部ではミリ秒の整数にして、以降の計算で浮動小数の誤差を持ち込まない。
1件ずつ検証し、壊れた要素は警告にして飛ばす（1件の不備で全体を止めない）。text が空の要素は無音区間として黙って飛ばす。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from auto_subtitle.textutil import clean_text

MAX_BYTES = 5_000_000  # 10 時間分の日本語の文字起こしでも 1 MB 程度（推定: 毎分 300 字 × UTF-8 3 バイト＋JSON の枠）
MAX_SEGMENTS = 50_000
MAX_TEXT_CHARS = 5_000
# 100 時間未満（SRT の時刻は時が2桁の書式が一般的なので、それに収まる範囲だけ受け付ける）
MAX_TIME_SECONDS = 100 * 3600 - 1
MAX_WARNINGS_SHOWN = 20


class LoadError(Exception):
    """入力全体が読めない（ファイルが無い・JSON でない・形が違う・大きすぎる）。"""


@dataclass(frozen=True)
class Segment:
    start_ms: int
    end_ms: int
    text: str


@dataclass
class LoadResult:
    segments: list[Segment]
    warnings: list[str] = field(default_factory=list)
    empty_count: int = 0  # text が空・空白だけで飛ばした件数（無音区間。警告にはしない）
    skipped_count: int = 0  # 不備で飛ばした件数（警告の件数。表示する警告は先頭 MAX_WARNINGS_SHOWN 件まで）


def _reject_constant(name: str) -> float:
    # json は既定で NaN / Infinity / -Infinity を数値として通してしまう
    raise ValueError(f"数値として使えない値です: {name}")


def seconds_to_ms(value: object) -> int:
    """秒（JSON の数値）をミリ秒の整数にする。bool・文字列・非有限・範囲外は ValueError。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("数値ではありません")
    if not math.isfinite(value):
        raise ValueError("有限の数ではありません")
    if value < 0 or value > MAX_TIME_SECONDS:
        raise ValueError(f"0〜{MAX_TIME_SECONDS} 秒の範囲外です")
    return int(math.floor(value * 1000 + 0.5))


def _segment(item: object) -> Segment | None:
    """1要素を検証する。text が空なら None、不備は ValueError。"""
    if not isinstance(item, dict):
        raise ValueError("オブジェクトではありません")
    for key in ("start", "end", "text"):
        if key not in item:
            raise ValueError(f"{key} がありません")
    try:
        start = seconds_to_ms(item["start"])
    except ValueError as exc:
        raise ValueError(f"start が不正です（{exc}）") from None
    try:
        end = seconds_to_ms(item["end"])
    except ValueError as exc:
        raise ValueError(f"end が不正です（{exc}）") from None
    if end < start:
        raise ValueError("end が start より前です")
    text = item["text"]
    if not isinstance(text, str):
        raise ValueError("text が文字列ではありません")
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"text が長すぎます（上限 {MAX_TEXT_CHARS:,} 文字）")
    text = clean_text(text)
    if not text:
        return None
    return Segment(start, end, text)


def parse_segments(raw: str) -> LoadResult:
    try:
        data = json.loads(raw, parse_constant=_reject_constant)
    except RecursionError:
        raise LoadError("JSON の入れ子が深すぎます") from None
    except ValueError as exc:
        # JSONDecodeError も ValueError。位置だけを出し、中身は出さない
        raise LoadError(f"JSON として読めません（{exc}）") from None
    if isinstance(data, dict):
        if "segments" not in data:
            raise LoadError("segments がありません（whisper 互換の {\"segments\": [...]} か配列を渡してください）")
        data = data["segments"]
    if not isinstance(data, list):
        raise LoadError("segments が配列ではありません")
    if len(data) > MAX_SEGMENTS:
        raise LoadError(f"セグメントが多すぎます（{len(data):,} 件・上限 {MAX_SEGMENTS:,} 件）")
    result = LoadResult(segments=[])
    for index, item in enumerate(data):
        try:
            segment = _segment(item)
        except ValueError as exc:
            result.skipped_count += 1
            if len(result.warnings) < MAX_WARNINGS_SHOWN:
                result.warnings.append(f"セグメント {index} を飛ばしました: {exc}")
            continue
        if segment is None:
            result.empty_count += 1
        else:
            result.segments.append(segment)
    if result.skipped_count > len(result.warnings):
        result.warnings.append(f"ほか {result.skipped_count - len(result.warnings)} 件を飛ばしました")
    return result


def read_text_file(path: Path, what: str, max_bytes: int) -> str:
    """UTF-8（BOM 付き可）のテキストファイルを上限付きで読む。失敗は LoadError。"""
    try:
        if not path.is_file():
            raise LoadError(f"{what}のファイルがありません: {path}")
        size = path.stat().st_size
        if size > max_bytes:
            raise LoadError(f"{what}が大きすぎます（{size:,} バイト・上限 {max_bytes:,} バイト）: {path}")
        data = path.read_bytes()
    except OSError as exc:
        raise LoadError(f"{what}を読めません（{type(exc).__name__}）: {path}") from None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise LoadError(f"{what}が UTF-8 ではありません: {path}") from None


def load_segments(path: Path) -> LoadResult:
    return parse_segments(read_text_file(path, "文字起こし結果", MAX_BYTES))
