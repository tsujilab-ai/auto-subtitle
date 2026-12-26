"""文字列の下ごしらえ（依存なし）: 制御文字の除去・空白の整理・表示幅。"""
from __future__ import annotations

import unicodedata

# Cc = 制御文字、Cf = 書式文字（U+202E などの書字方向上書きを含む）
DROP_CATEGORIES = ("Cc", "Cf")
KEEP_CONTROLS = ("\n", "\t")
# 全角として数える East Asian Width。A（曖昧）は日本語の字幕では全角で表示されることが多いので 2 にする
WIDE_EAST_ASIAN = ("W", "F", "A")
# 幅を持たない結合文字（濁点の結合形・アクセント記号など）
ZERO_WIDTH_CATEGORIES = ("Mn", "Me")


def for_terminal(text: str) -> str:
    """端末に出す前に制御文字を除く（エスケープシーケンスで表示を壊させない）。"""
    return "".join(ch for ch in text if ch in KEEP_CONTROLS or unicodedata.category(ch) not in DROP_CATEGORIES)


def clean_text(text: str) -> str:
    """字幕の本文にする前の整形: 制御文字・書式文字を除き、改行やタブを含む空白を半角1つにまとめる。"""
    kept = []
    for ch in text:
        if ch.isspace():
            kept.append(" ")
        elif unicodedata.category(ch) not in DROP_CATEGORIES:
            kept.append(ch)
    return " ".join("".join(kept).split())


def char_width(ch: str) -> int:
    if unicodedata.category(ch) in ZERO_WIDTH_CATEGORIES:
        return 0
    return 2 if unicodedata.east_asian_width(ch) in WIDE_EAST_ASIAN else 1


def display_width(text: str) -> int:
    """表示幅（半角 = 1、全角 = 2）。字幕の1行の長さはこれで数える。"""
    return sum(char_width(ch) for ch in text)


def visible_length(text: str) -> int:
    """表示時間の按分に使う文字数（空白を数えない）。"""
    return sum(1 for ch in text if not ch.isspace())
