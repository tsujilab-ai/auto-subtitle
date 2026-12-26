"""台本寄せ: 文字起こしの文面を台本の文面に置き換える（時刻は文字起こしのまま）。

手順:
1. 文字起こしと台本を「比べる用の文字列」にする（NFKC・小文字化・文字と数字だけ。句読点や空白は比べない）
2. difflib.SequenceMatcher で文字単位に対応づける
3. 台本の各文字を、高々1つのセグメントに割り当てる。句読点は直前の文字と、開き括弧は直後の文字と一緒に移る
   - 一致: 対応する文字起こしの文字が属するセグメントへ
   - 置換: 長さが近いとき（聞き間違い・表記ゆれ）だけ位置で按分する。長さが大きく違えば、文字起こし側はアドリブとして
     残し、台本側は使わない
   - 台本にだけある文字: 文の切れ目（句点・行の終わり）で区切り、前の台詞の続きと次の台詞の頭だけを使う。
     間に丸ごと挟まった文は、撮っていない台詞か行順の違う台詞とみなして使わない（同じ文を2回出さない）。
     切れ目が無ければ、境目では読点・空白の位置で前後に分ける。
     録音の前後にある台本は、最初の台詞の頭・最後の台詞の続きだけを使う。
     1か所で MAX_INSERT_KEYS を超える部分は使わない
   - 文字起こしにだけある文字（セグメントの中のアドリブ）: 文字起こしのまま、その位置に残す
4. セグメントの比べる文字のうち台本と一致した割合が SEGMENT_MIN_RATIO 未満なら、そのセグメントは文字起こしのまま
   残し、割り当てかけた台本の文字は使わない（アドリブを撮っていない台詞に置き換えない）

SequenceMatcher は最悪で二次時間なので、比べる文字数に上限（MAX_ALIGN_CHARS）を置く。
全体の一致率が min_ratio 未満なら、台本が別物とみなして寄せない。
"""
from __future__ import annotations

import difflib
import unicodedata
from dataclasses import dataclass, field

from auto_subtitle.segments import Segment
from auto_subtitle.shape import OPENERS, SENTENCE_END, SOFT_BREAK
from auto_subtitle.textutil import clean_text

MAX_ALIGN_CHARS = 10_000
MAX_SCRIPT_BYTES = 1_000_000
DEFAULT_MIN_RATIO = 0.6
COMMENT_PREFIX = "#"
# セグメントの間に挟まった「台本にだけある文字」をこの数までは使う（文字起こしの聞き落としとみなす）。超えたら撮っていない部分とみなす
MAX_INSERT_KEYS = 20
# セグメントの比べる文字のうち、台本と一致した割合がこれ未満なら、そのセグメントは寄せない（アドリブとみなす）
SEGMENT_MIN_RATIO = 0.5
# 置換（文字起こしと台本で違う部分）を「聞き間違い・表記ゆれ」として台本に置き換えるのは、
# 長い方が 短い方 × REPLACE_MAX_FACTOR ＋ REPLACE_SLACK 字以下のときだけ（「飯 → はん」「一 → 1」は置き換える）
REPLACE_MAX_FACTOR = 2
REPLACE_SLACK = 1
# 台本の切れ目とみなす記号（境目で前後のセグメントに分ける位置）。空白には行のつなぎ目も含む
BREAK_MARKS = SENTENCE_END + SOFT_BREAK + " ."
# 文の終わりとみなす記号（ここで区切った丸ごとの文は、挟まっていても使わない）。行の終わりも文の終わりとみなす
SENTENCE_MARKS = SENTENCE_END + "."


class AlignError(Exception):
    """台本寄せができない（台本が空・長すぎる）。"""


@dataclass
class AlignResult:
    segments: list[Segment]
    applied: bool
    ratio: float  # 文字起こしの比べる文字のうち、台本と一致した割合
    replaced: int = 0  # 文面を台本に置き換えたセグメント数
    kept: int = 0  # 台本に対応が無い・一致が少ないので、文字起こしのまま残したセグメント数
    unused_script_chars: int = 0  # どのセグメントにも使わなかった台本の文字数（比べる文字で数える）
    adlib_chars: int = 0  # 台本に置き換えたセグメントの中に、台本に無く文字起こしのまま残した文字数（比べる文字で数える）
    warnings: list[str] = field(default_factory=list)


def _keys(ch: str) -> str:
    """比べる用の文字（0〜複数文字）。文字・数字だけを残す。"""
    return "".join(k for k in unicodedata.normalize("NFKC", ch).lower() if unicodedata.category(k)[0] in "LN")


def _script_lines(script: str) -> list[str]:
    lines = [line.strip() for line in script.splitlines()]
    cleaned = (clean_text(line) for line in lines if line and not line.startswith(COMMENT_PREFIX))
    return [line for line in cleaned if line]


def script_body(script: str) -> str:
    """台本から「#」で始まる行（ト書き・メモ）と空行を除き、行を空白でつなぐ。"""
    return " ".join(_script_lines(script))


def _entries(text: str) -> tuple[str, list[tuple[int, int]]]:
    """比べる用文字列と、その各文字が受け持つ元の文字範囲 [start, end)。

    比べない文字（句読点・空白）は直前の文字の範囲に含める。ただし開き括弧（「 等）とそれに続く記号は次の文字の範囲に
    含める（「は次の台詞の頭に付く）。先頭にある記号も次の文字へ、末尾に残った開き括弧は最後の文字へ。
    """
    keys: list[str] = []
    spans: list[list[int]] = []
    pending: int | None = None  # 次の文字の範囲に含める記号の開始位置
    for pos, ch in enumerate(text):
        k = _keys(ch)
        if not k:
            if pending is None and spans and ch not in OPENERS:
                spans[-1][1] = pos + 1
            elif pending is None:
                pending = pos
            continue
        for offset, key in enumerate(k):
            keys.append(key)
            # 1文字が複数の比べる文字になる（例: ㍻ → 平成）ときは、元の文字を最初の1つにだけ持たせる
            if offset == 0:
                spans.append([pos if pending is None else pending, pos + 1])
                pending = None
            else:
                spans.append([pos + 1, pos + 1])
    if pending is not None and spans:
        spans[-1][1] = len(text)
    return "".join(keys), [(s, e) for s, e in spans]


def _transcript_entries(segments: list[Segment]) -> tuple[str, list[int], list[tuple[int, int]]]:
    """文字起こしの比べる用文字列、各文字が属するセグメント番号、セグメントの本文の中での文字範囲。"""
    keys: list[str] = []
    owner: list[int] = []
    spans: list[tuple[int, int]] = []
    for index, segment in enumerate(segments):
        seg_keys, seg_spans = _entries(segment.text)
        keys.append(seg_keys)
        owner.extend([index] * len(seg_keys))
        spans.extend(seg_spans)
    return "".join(keys), owner, spans


def _is_substitution(transcript_len: int, script_len: int) -> bool:
    """置換区間を台本に置き換えてよいか（長さが近い＝聞き間違い・表記ゆれらしい）。"""
    shorter, longer = sorted((transcript_len, script_len))
    return longer <= shorter * REPLACE_MAX_FACTOR + REPLACE_SLACK and script_len - transcript_len <= MAX_INSERT_KEYS


def align_to_script(segments: list[Segment], script: str, min_ratio: float = DEFAULT_MIN_RATIO) -> AlignResult:
    lines = _script_lines(script)
    body = " ".join(lines)
    script_keys, spans = _entries(body)
    if not script_keys:
        raise AlignError("台本に文字がありません（# で始まる行と空行は読み飛ばします）")
    transcript_keys, owner, transcript_spans = _transcript_entries(segments)
    for name, keys in (("台本", script_keys), ("文字起こし", transcript_keys)):
        if len(keys) > MAX_ALIGN_CHARS:
            raise AlignError(f"{name}が長すぎます（比べる文字 {len(keys):,} 字・上限 {MAX_ALIGN_CHARS:,} 字）。"
                             "台本と文字起こしを場面ごとに分けてください")
    if not transcript_keys:
        return AlignResult(segments=list(segments), applied=False, ratio=0.0,
                           warnings=["文字起こしに比べられる文字が無いので、台本寄せをしませんでした"])

    matcher = difflib.SequenceMatcher(None, transcript_keys, script_keys, autojunk=False)
    opcodes = matcher.get_opcodes()
    matched_total = sum(i2 - i1 for tag, i1, i2, _, _ in opcodes if tag == "equal")
    ratio = matched_total / len(transcript_keys)
    if ratio < min_ratio:
        return AlignResult(segments=list(segments), applied=False, ratio=ratio, warnings=[
            f"台本との一致率が {ratio:.0%} で基準 {min_ratio:.0%} 未満のため、台本寄せをしませんでした（別の台本の可能性）"])

    breaks = _Breaks(body, spans, lines)
    # セグメントごとに、出力に並べる文字を順に積む: ("s", j) = 台本の j 文字目 ／ ("t", i) = 文字起こしの i 文字目
    events: list[list[tuple[str, int]]] = [[] for _ in segments]
    matched = [0] * len(segments)
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            for offset in range(i2 - i1):
                index = owner[i1 + offset]
                matched[index] += 1
                events[index].append(("s", j1 + offset))
        elif tag == "replace" and _is_substitution(i2 - i1, j2 - j1) and not breaks.holds_sentence(j1, j2):
            for j in range(j1, j2):
                events[owner[i1 + (j - j1) * (i2 - i1) // (j2 - j1)]].append(("s", j))
        elif tag == "insert":
            for start, end, index in _insert_takes(breaks, owner, i1, j1, j2):
                events[index].extend(("s", j) for j in range(start, end))
        else:
            # 文字起こしにだけある（delete）・長さが大きく違うか丸ごとの文を含む置換: 文字起こしの文字をアドリブとして
            # 残す。台本側は使わない（別の文に置き換えると、その文が録音の別の位置と2回出ることがある）
            for i in range(i1, i2):
                events[owner[i]].append(("t", i))

    own = [0] * len(segments)
    for index in owner:
        own[index] += 1
    out: list[Segment] = []
    replaced = kept = used = adlib = 0
    for index, segment in enumerate(segments):
        script_count = sum(1 for kind, _ in events[index] if kind == "s")
        parts = []
        for kind, k in events[index]:
            start, end = spans[k] if kind == "s" else transcript_spans[k]
            parts.append(body[start:end] if kind == "s" else segment.text[start:end])
        text = clean_text("".join(parts))
        # 1文字が複数の比べる文字になる文字（㍻ 等）の2つ目以降だけが割り当たると、文面が空になりうる
        if not script_count or not text or matched[index] < own[index] * SEGMENT_MIN_RATIO:
            out.append(segment)
            kept += 1
            continue
        out.append(Segment(segment.start_ms, segment.end_ms, text))
        replaced += text != segment.text
        used += script_count
        adlib += len(events[index]) - script_count
    return AlignResult(segments=out, applied=True, ratio=ratio, replaced=replaced, kept=kept,
                       unused_script_chars=len(script_keys) - used, adlib_chars=adlib)


class _Breaks:
    """台本の切れ目の表。位置 k は「台本の k-1 文字目と k 文字目の間」（比べる文字で数える。0 と末尾も位置に含む）。"""

    def __init__(self, body: str, spans: list[tuple[int, int]], lines: list[str]) -> None:
        # 行のつなぎ目（script_body で入れた空白）の位置。行の終わりは文の終わりとみなす
        line_ends: set[int] = set()
        pos = -1
        for line in lines[:-1]:
            pos += len(line) + 1
            line_ends.add(pos)
        n = len(spans)
        self.any = [False] + [_ends_with(body, spans[k - 1], BREAK_MARKS, line_ends) for k in range(1, n + 1)]
        self.sentence = ([True] + [_ends_with(body, spans[k - 1], SENTENCE_MARKS, line_ends) for k in range(1, n)]
                         + [True])
        self._sentence_count = [0]
        for flag in self.sentence:
            self._sentence_count.append(self._sentence_count[-1] + flag)

    def holds_sentence(self, j1: int, j2: int) -> bool:
        """台本の [j1, j2) が丸ごとの文（文の頭から終わりまで）を1つ以上含むか（＝範囲内に文の切れ目が2つ以上）。"""
        return self._sentence_count[j2 + 1] - self._sentence_count[j1] >= 2


def _insert_takes(breaks: _Breaks, owner: list[int], i1: int, j1: int, j2: int) -> list[tuple[int, int, int]]:
    """台本にだけある文字 [j1, j2)（文字起こしの i1 文字目の手前）のうち、使う範囲と割り当てるセグメント。"""
    cuts = [k for k in range(j1, j2 + 1) if breaks.any[k]]
    if i1 == 0:
        # 録音より前: 最後の切れ目より後ろ（最初の台詞の頭）だけを最初のセグメントへ
        takes = [(cuts[-1] if cuts else j1, j2, owner[0])]
    elif i1 == len(owner):
        # 録音より後: 最初の切れ目まで（最後の台詞の続き）だけを最後のセグメントへ
        takes = [(j1, cuts[0] if cuts else j2, owner[-1])]
    else:
        before, after = owner[i1 - 1], owner[i1]
        ends = [k for k in range(j1, j2 + 1) if breaks.sentence[k]]
        if ends:
            # 前の文の続きと次の文の頭だけを使い、間に丸ごと挟まった文は使わない
            takes = [(j1, ends[0], before), (ends[-1], j2, after)]
        else:
            # セグメントの途中なら同じセグメントへ。境目なら最後の切れ目で前後に分ける（無ければ全部を前へ）
            cut = cuts[-1] if cuts and before != after else j2
            takes = [(j1, cut, before), (cut, j2, after)]
    if sum(end - start for start, end, _ in takes) > MAX_INSERT_KEYS:
        return []  # 長すぎる: 撮っていない場面などとみなす
    return takes


def _ends_with(body: str, span: tuple[int, int], marks: str, line_ends: set[int]) -> bool:
    """台本の1文字の範囲が marks の記号か行のつなぎ目を伴う（＝この文字の後ろが切れ目）か。"""
    start, end = span
    return any(ch in marks or p in line_ends for p, ch in enumerate(body[start:end], start))
