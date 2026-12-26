"""auto-subtitle: 録音セリフ自動字幕化ツールの最小 MVP。

文字起こし結果（whisper 互換の segments JSON）を、字幕として読みやすい長さ・表示時間に整えて SRT / WebVTT にする。
"""

TITLE = "録音セリフ自動字幕化ツール"
__version__ = "0.1.0"


def describe() -> str:
    """このリポが何かを1行で返す。"""
    return f"auto-subtitle: {TITLE}（文字起こし結果 → SRT / WebVTT）"
