"""セグメントを字幕の表示単位（キュー）に整形する。

規則（docs/requirements.md の F2〜F5）:
- 1行は表示幅 max_width 以下（半角 = 1、全角 = 2）。1キューは max_lines 行まで
- 句点（。！？ 等）でキューを分ける（1キューに2つの文をまたがせない）
- 1文の中では、行数が最少になる折り返しのうち、行の長さが揃い、切れ目の悪さ（BREAK_PENALTY）が小さいものを選ぶ。
  読点・空白・開き括弧の前が最良、ひらがな → 漢字・カタカナの境目（文節の切れ目に多い）が次、単語の途中は避ける。
  数字に挟まれた「,」「.」（1,000・3.5）と英語のアポストロフィ（don't）は単語の途中とみなす
- 行頭に読点・句点・閉じ括弧・小書きの仮名・長音を置かない（行幅に収まらない連続のときだけ、行幅を優先する）。
  英語の " ' は前後の文字で開き・閉じを見分け、開き引用符は行頭に置いてよく、行末には置かない
- 1セグメントを複数キューに分けたら、表示時間を文字数で按分する
- 時刻順に並べ、重なりは前のキューの終わりを詰めて解消する。どのキューも MIN_VISIBLE_MS 以上は表示する
- 表示時間が min_duration_ms に満たなければ、次のキューの開始までを上限に延ばす（MAX_END_MS を超えない）。
  max_duration_ms を超えたら切る

折り返しは1文ごとの動的計画法で、計算量は O(文字数 × max_width)。時刻の計算はすべてミリ秒の整数で行う。
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from auto_subtitle.segments import MAX_TIME_SECONDS, Segment
from auto_subtitle.textutil import char_width, visible_length

# 句点（キューを分ける）。半角ピリオドは「直後が空白か文末」のときだけ句点とみなす（3.5 や URL を切らない）
SENTENCE_END = "。．！？!?"
# 読点など（直後が良い折り返し位置。キューは分けない）
SOFT_BREAK = "、，,…‥；："
# 句読点の直後に続けてくっつける閉じ括弧・引用符
CLOSERS = "」』）)】〕］]\"'”’》〉"
# 直前が良い折り返し位置になる開き括弧
OPENERS = "「『（(【〔［[“‘《〈"
# 行頭に置かない文字
NO_LINE_START = SENTENCE_END + SOFT_BREAK + CLOSERS + "."
# 英語の引用符・アポストロフィ。開き・閉じ・単語の中（don't）を前後の文字で見分ける
ASCII_QUOTES = "\"'"
# 数字に挟まれたら数の一部（1,000・3.5）とみなす記号。そこでは文も行も切らない
NUMBER_SEPARATORS = ",.，．"
# 行頭に置くのを避けたい文字（小書きの仮名・長音）
AVOID_LINE_START = "ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶー"
# 重なりを解消したあとでも、どのキューもこれだけは表示する
MIN_VISIBLE_MS = 100
# 延長で終わりをこれより後ろにしない（入力の時刻の上限の直後の 99:59:59.999。SRT の時を2桁に収める）
MAX_END_MS = (MAX_TIME_SECONDS + 1) * 1000 - 1

MAX_WIDTH_RANGE = (4, 100)  # 下限 4 = 全角2文字。上限は折り返しの計算量 O(文字数 × 行幅) を抑えるため
MAX_LINES_RANGE = (1, 4)
DURATION_RANGE_MS = (MIN_VISIBLE_MS, 60_000)

# 折り返しは次の順で比べて最小のものを選ぶ:
#   (行頭禁則の違反数, 単語の途中で切った数, 行数, (行の余り)² の合計 ＋ 切れ目の悪さ の合計)
# 単語の途中 = カタカナ語・英単語・数字の途中。行幅に収まらない長い語のときだけ切る（行が増えても単語は切らない）。
# 悪さの値は行幅 PENALTY_REFERENCE_WIDTH のときの (行の余り)² と同じ尺度（余り² の最大は 32² = 1024）。行幅が違えば比例させる
BREAK_PENALTY = {
    "good": 0,  # 読点・句点・閉じ括弧・空白の後、開き括弧の前
    "phrase": 8,  # ひらがな → 漢字・カタカナ（「卵を|温める」のような文節の境目に多い）
    "plain": 150,  # 上のどれでもない文字の間（「出てき|たら」のような語の途中になりやすい）
    "avoid_start": 1500,  # 次の行が小書きの仮名・長音で始まる
}
WORD_KINDS = ("katakana", "ascii", "digit")
PENALTY_REFERENCE_WIDTH = 32
# 1行の文字数の上限（表示幅の何倍まで見るか）。幅0の結合文字が延々と続く入力で二次時間にしない
MAX_LINE_CHARS_PER_WIDTH = 4


@dataclass(frozen=True)
class ShapeOptions:
    max_width: int = 32  # 全角16文字
    max_lines: int = 2
    min_duration_ms: int = 1000
    max_duration_ms: int = 7000

    def __post_init__(self) -> None:
        def check(name: str, value: int, low: int, high: int) -> None:
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"{name} は {low}〜{high} の整数にしてください: {value!r}")

        check("max_width", self.max_width, *MAX_WIDTH_RANGE)
        check("max_lines", self.max_lines, *MAX_LINES_RANGE)
        check("min_duration_ms", self.min_duration_ms, *DURATION_RANGE_MS)
        check("max_duration_ms", self.max_duration_ms, *DURATION_RANGE_MS)
        if self.min_duration_ms > self.max_duration_ms:
            raise ValueError("min_duration_ms は max_duration_ms 以下にしてください")


@dataclass(frozen=True)
class Cue:
    start_ms: int
    end_ms: int
    lines: tuple[str, ...]


@dataclass(frozen=True)
class ShapeReport:
    cues: list[Cue]
    overlaps_fixed: int = 0  # 前のキューの終わりを詰めた件数
    extended: int = 0  # 最短表示時間に合わせて延ばした件数
    clamped: int = 0  # 最長表示時間で切った件数


def _is_digit(ch: str) -> bool:
    return unicodedata.category(ch) == "Nd"


def _in_number(text: str, i: int) -> bool:
    """text[i] が数字に挟まれた区切り記号（1,000 の「,」・１．５ の「．」）か。"""
    return (text[i] in NUMBER_SEPARATORS and 0 < i < len(text) - 1
            and _is_digit(text[i - 1]) and _is_digit(text[i + 1]))


def _is_sentence_end(text: str, i: int) -> bool:
    """text[i] が句点か（半角ピリオドは直後が空白か文末のときだけ。数字に挟まれた「．」は句点にしない）。"""
    ch = text[i]
    if _in_number(text, i):
        return False
    return ch in SENTENCE_END or (ch == "." and (i + 1 == len(text) or text[i + 1] == " "))


def split_sentences(text: str) -> list[str]:
    """句点で文に分ける。句点に続く記号・閉じ括弧（「！？」「。」」「...」）は同じ文に入れる。線形時間。"""
    sentences: list[str] = []
    start, i, n = 0, 0, len(text)
    while i < n:
        if _is_sentence_end(text, i):
            i += 1
            while i < n and text[i] in NO_LINE_START:
                i += 1
            sentence = text[start:i].strip()
            if sentence:
                sentences.append(sentence)
            start = i
        else:
            i += 1
    rest = text[start:].strip()
    if rest:
        sentences.append(rest)
    return sentences


def _kind(ch: str) -> str:
    if "ぁ" <= ch <= "ゟ":
        return "hiragana"
    if "゠" <= ch <= "ヿ" or "ｦ" <= ch <= "ﾟ":
        return "katakana"
    if ch.isascii() and ch.isalnum():
        return "ascii"
    if unicodedata.category(ch) == "Nd":
        return "digit"
    if unicodedata.category(ch)[0] == "L":
        return "letter"  # 漢字・全角英字ほか
    return "other"


def splits_word(before: str, after: str) -> bool:
    """before と after の間で切るとカタカナ語・英単語・数字の途中になるか。"""
    kind = _kind(before)
    return kind in WORD_KINDS and kind == _kind(after)


def break_penalty(before: str, after: str) -> int:
    """before と after の間で改行する悪さ（行頭禁則の違反と単語の途中は別に数える）。"""
    if after in AVOID_LINE_START:
        return BREAK_PENALTY["avoid_start"]
    if before == " " or before in SOFT_BREAK or before in SENTENCE_END or before in CLOSERS or after in OPENERS:
        return BREAK_PENALTY["good"]
    kb, ka = _kind(before), _kind(after)
    if kb == "hiragana" and ka in ("letter", "katakana"):
        return BREAK_PENALTY["phrase"]
    return BREAK_PENALTY["plain"]


def _quote_role(text: str, i: int) -> str:
    """text[i]（英語の引用符・アポストロフィ）の役割: open（開き）／ inner（don't の '）／ close（閉じ）。"""
    prev = text[i - 1] if i > 0 else " "
    nxt = text[i + 1] if i + 1 < len(text) else " "
    if text[i] == "'" and prev.isalnum() and nxt.isalnum():
        return "inner"
    if prev == " " or prev in OPENERS:
        return "open"
    return "close"


def _break_rules(text: str, j: int) -> tuple[int, int, int]:
    """text[j-1] と text[j] の間で改行するときの (禁則の違反数, 単語の途中なら 1, 切れ目の悪さ)。前後の文字も見る。"""
    before, after = text[j - 1], text[j]
    violation = 1 if after in NO_LINE_START else 0
    word_split = 1 if splits_word(before, after) else 0
    penalty = break_penalty(before, after)
    after_role = _quote_role(text, j) if after in ASCII_QUOTES else None
    before_role = _quote_role(text, j - 1) if before in ASCII_QUOTES else None
    if after_role is not None:
        violation = 0 if after_role == "open" else 1  # 開き引用符は行頭に置いてよい
    if before_role == "open":
        violation += 1  # 開き引用符を行末に置かない
    if before_role in ("open", "inner"):
        penalty = max(penalty, BREAK_PENALTY["plain"])  # 閉じ括弧扱いの「良い切れ目」にしない
    if "inner" in (before_role, after_role):
        word_split = 1  # don't の途中
    if _in_number(text, j - 1) or _in_number(text, j):
        word_split, penalty = 1, max(penalty, BREAK_PENALTY["plain"])
    return violation, word_split, penalty


def break_lines(sentence: str, max_width: int) -> list[str]:
    """1文を行に分ける（各行の表示幅 ≤ max_width）。比べる順は BREAK_PENALTY の上のコメントのとおり。"""
    text = " ".join(sentence.split())
    n = len(text)
    if n == 0:
        return []
    widths = [char_width(ch) for ch in text]
    max_chars = max_width * MAX_LINE_CHARS_PER_WIDTH
    reference_sq = PENALTY_REFERENCE_WIDTH * PENALTY_REFERENCE_WIDTH
    width_sq = max_width * max_width
    # best[j] = text[:j] を行に分ける最良の (行頭禁則の違反数, 単語の途中で切った数, 行数, 費用)。タプルの比較なので左ほど優先
    best: list[tuple[int, int, int, int] | None] = [None] * (n + 1)
    back: list[int] = [0] * (n + 1)
    best[0] = (0, 0, 0, 0)
    for j in range(1, n + 1):
        if j < n and text[j] == " ":
            continue  # 行頭に空白を置かない（空白の後ろで切る）
        trailing = 1 if text[j - 1] == " " else 0
        violation, word_split, end_penalty = _break_rules(text, j) if j < n else (0, 0, 0)
        width = 0
        for i in range(j - 1, max(-1, j - 1 - max_chars), -1):
            width += widths[i]
            if width - trailing > max_width:
                break
            prev = best[i]
            if text[i] == " " or prev is None:
                continue
            slack = max_width - (width - trailing)
            # 余り² を基準幅の尺度に揃える（整数のまま: 余り² × 基準幅² と 悪さ × 行幅² を比べる）
            cost = slack * slack * reference_sq + end_penalty * width_sq
            candidate = (prev[0] + violation, prev[1] + word_split, prev[2] + 1, prev[3] + cost)
            if best[j] is None or candidate < best[j]:
                best[j], back[j] = candidate, i
        if best[j] is None:
            # 幅0の文字（結合文字）が極端に続くときだけ: 直前の到達できる位置から1行にする（行幅は超えうる）
            i = j - 1
            while i > 0 and (text[i] == " " or best[i] is None):
                i -= 1
            prev = best[i]
            best[j], back[j] = (prev[0] + violation, prev[1] + word_split, prev[2] + 1, prev[3]), i
    lines: list[str] = []
    j = n
    while j > 0:
        i = back[j]
        lines.append(text[i:j].strip())
        j = i
    lines.reverse()
    return lines


def wrap_cues(text: str, options: ShapeOptions) -> list[tuple[str, ...]]:
    """1セグメントの本文をキュー（行のタプル）の列にする。文をまたがず、1キューは max_lines 行まで。"""
    cues: list[tuple[str, ...]] = []
    for sentence in split_sentences(text):
        lines = break_lines(sentence, options.max_width)
        for k in range(0, len(lines), options.max_lines):
            cues.append(tuple(lines[k:k + options.max_lines]))
    return cues


def _allocate(segment: Segment, cue_lines: list[tuple[str, ...]]) -> list[list]:
    """セグメントの表示時間を、キューの文字数で按分する。[start, end, lines] の列。"""
    weights = [max(1, visible_length("".join(lines))) for lines in cue_lines]
    total = sum(weights)
    duration = segment.end_ms - segment.start_ms
    out: list[list] = []
    start, acc = segment.start_ms, 0
    for weight, lines in zip(weights, cue_lines):
        acc += weight
        end = segment.start_ms + duration * acc // total
        out.append([start, end, lines])
        start = end
    return out


def shape(segments: list[Segment], options: ShapeOptions | None = None) -> ShapeReport:
    options = options or ShapeOptions()
    raw: list[list] = []
    for segment in segments:
        raw.extend(_allocate(segment, wrap_cues(segment.text, options)))
    raw.sort(key=lambda c: c[0])  # 安定ソート: 同じ開始時刻は入力順のまま

    overlaps = 0
    prev: list | None = None
    for cue in raw:
        if prev is not None:
            if cue[0] < prev[0] + MIN_VISIBLE_MS:
                cue[0] = prev[0] + MIN_VISIBLE_MS
            if prev[1] > cue[0]:
                prev[1] = cue[0]
                overlaps += 1
        cue[1] = max(cue[1], cue[0] + MIN_VISIBLE_MS)
        prev = cue

    extended = clamped = 0
    for index, cue in enumerate(raw):
        target = cue[0] + options.min_duration_ms
        if cue[1] < target:
            cap = raw[index + 1][0] if index + 1 < len(raw) else target
            new_end = min(target, cap, MAX_END_MS)
            if new_end > cue[1]:
                cue[1] = new_end
                extended += 1
        limit = cue[0] + options.max_duration_ms
        if cue[1] > limit:
            cue[1] = limit
            clamped += 1

    cues = [Cue(start, end, lines) for start, end, lines in raw]
    return ShapeReport(cues=cues, overlaps_fixed=overlaps, extended=extended, clamped=clamped)
