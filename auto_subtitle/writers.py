"""SRT / WebVTT の書き出し。

- SRT: 時刻は「時:分:秒,ミリ秒」（カンマ）。多くのプレーヤーが <i> 等のタグを解釈するので、本文の < > は全角にする
- WebVTT: 先頭に「WEBVTT」。時刻は「時:分:秒.ミリ秒」（ピリオド）。本文は & < > を文字参照にする（仕様上、本文に生の
  「-->」や「<」は置けない）
どちらも本文の改行はキューの行区切りにだけ使う（本文の改行は読み込み時に空白へまとめてある）。
"""
from __future__ import annotations

from auto_subtitle.shape import Cue

FORMATS = ("srt", "vtt")


def format_timestamp(ms: int, separator: str) -> str:
    if ms < 0:
        raise ValueError("時刻が負です")
    hours, rest = divmod(ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{millis:03d}"


def _srt_line(line: str) -> str:
    return line.replace("<", "＜").replace(">", "＞")


def displayed_text(text: str, fmt: str) -> str:
    """書き出しで見た目が変わる文字を、整形（行幅の計算）の前に変えておく。

    SRT の < > は全角（幅2）にして書くので、そのまま幅1で数えると行幅を超える。VTT の文字参照は見た目が変わらない。
    """
    return _srt_line(text) if fmt == "srt" else text


def _vtt_line(line: str) -> str:
    return line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def to_srt(cues: list[Cue]) -> str:
    blocks = []
    for number, cue in enumerate(cues, start=1):
        timing = f"{format_timestamp(cue.start_ms, ',')} --> {format_timestamp(cue.end_ms, ',')}"
        blocks.append("\n".join([str(number), timing, *(_srt_line(line) for line in cue.lines)]))
    return "".join(block + "\n\n" for block in blocks)


def to_vtt(cues: list[Cue]) -> str:
    parts = ["WEBVTT\n\n"]
    for cue in cues:
        timing = f"{format_timestamp(cue.start_ms, '.')} --> {format_timestamp(cue.end_ms, '.')}"
        parts.append("\n".join([timing, *(_vtt_line(line) for line in cue.lines)]) + "\n\n")
    return "".join(parts)


def render(cues: list[Cue], fmt: str) -> str:
    if fmt == "srt":
        return to_srt(cues)
    if fmt == "vtt":
        return to_vtt(cues)
    raise ValueError(f"未対応の形式です: {fmt}")
