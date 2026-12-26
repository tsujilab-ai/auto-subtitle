import random
import unittest

from auto_subtitle.segments import Segment
from auto_subtitle.shape import (
    BREAK_PENALTY,
    MAX_END_MS,
    MIN_VISIBLE_MS,
    NO_LINE_START,
    Cue,
    ShapeOptions,
    break_lines,
    break_penalty,
    shape,
    split_sentences,
    splits_word,
    wrap_cues,
)
from auto_subtitle.textutil import display_width


def texts(cues):
    return [list(c.lines) for c in cues]


class SplitSentencesTest(unittest.TestCase):
    def test_sentence_end(self):
        self.assertEqual(split_sentences("はい、そうです。次へ"), ["はい、そうです。", "次へ"])

    def test_closers_and_repeated_marks_stay_with_sentence(self):
        self.assertEqual(split_sentences("「本当！？」はい"), ["「本当！？」", "はい"])

    def test_period_is_sentence_end_only_before_space_or_end(self):
        self.assertEqual(split_sentences("3.5 times. OK."), ["3.5 times.", "OK."])
        self.assertEqual(split_sentences("wait... ok"), ["wait...", "ok"])
        self.assertEqual(split_sentences("example.com is"), ["example.com is"])

    def test_full_width_period_between_digits_is_not_sentence_end(self):
        self.assertEqual(split_sentences("約１．５倍です。次"), ["約１．５倍です。", "次"])
        self.assertEqual(split_sentences("第１．次へ"), ["第１．", "次へ"])


class BreakPenaltyTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(break_penalty("、", "か"), BREAK_PENALTY["good"])
        self.assertEqual(break_penalty(" ", "w"), BREAK_PENALTY["good"])
        self.assertEqual(break_penalty("た", "「"), BREAK_PENALTY["good"])
        self.assertEqual(break_penalty("を", "温"), BREAK_PENALTY["phrase"])
        self.assertEqual(break_penalty("を", "パ"), BREAK_PENALTY["phrase"])
        self.assertEqual(break_penalty("い", "う"), BREAK_PENALTY["plain"])
        self.assertEqual(break_penalty("ピ", "ュ"), BREAK_PENALTY["avoid_start"])

    def test_splits_word(self):
        for before, after in (("コ", "ン"), ("a", "b"), ("1", "2"), ("１", "２"), ("ｶ", "ﾀ")):
            with self.subTest(pair=before + after):
                self.assertTrue(splits_word(before, after))
        for before, after in (("を", "温"), ("a", "あ"), ("い", "う"), ("漢", "字"), ("a", " ")):
            with self.subTest(pair=before + after):
                self.assertFalse(splits_word(before, after))


class BreakLinesTest(unittest.TestCase):
    def test_balanced_two_lines(self):
        self.assertEqual(break_lines("あいうえおかきくけこ", 12), ["あいうえお", "かきくけこ"])

    def test_comma_beats_balance_tie(self):
        self.assertEqual(break_lines("あいうえ、かきくけこさ", 12), ["あいうえ、", "かきくけこさ"])

    def test_phrase_boundary_beats_one_char_imbalance(self):
        # 全角30文字を幅32（全角16）で2行に。15/15 で揃うより、14/16 でも「あ|漢」（文節の境目らしい所）で切る
        text = "あ" * 14 + "漢" + "い" * 15
        self.assertEqual(break_lines(text, 32), ["あ" * 14, "漢" + "い" * 15])

    def test_long_katakana_word_is_cut_only_when_needed(self):
        lines = break_lines("これはスーパーウルトラハイパーメガトンデモナイワードです", 16)
        for line in lines:
            self.assertLessEqual(display_width(line), 16)
        self.assertEqual("".join(lines), "これはスーパーウルトラハイパーメガトンデモナイワードです")

    def test_katakana_word_is_not_split(self):
        self.assertEqual(break_lines("わたしはコンピューター", 14), ["わたしは", "コンピューター"])

    def test_english_words_are_not_split(self):
        # 「sent|ence」で切れば3行に収まるが、単語を切らずに4行にする
        lines = break_lines("This is a pretty long English sentence for wrapping", 20)
        self.assertEqual(len(lines), 4)
        self.assertEqual(" ".join(lines), "This is a pretty long English sentence for wrapping")
        for line in lines:
            self.assertLessEqual(len(line), 20)
            self.assertEqual(line, line.strip())

    def test_numbers_with_separators_are_not_split(self):
        # 「1,|000」「3.|14159」は読点・句点の後ろとして良い切れ目に見えるが、数字の途中なので切らない
        for text in ("価格は1,000円です", "金額は1,000,000円になりました", "円周率は3.14159です", "税込み１，０００円です",
                     "約１．５倍になりました"):
            for width in range(10, 30):
                with self.subTest(text=text, width=width):
                    lines = break_lines(text, width)
                    self.assertEqual("".join(lines), text)
                    for before, after in zip(lines, lines[1:]):
                        self.assertFalse(before[-1] in ",.，．" and after[0].isdecimal(), lines)
                        self.assertFalse(before[-1].isdecimal() and after[0].isdecimal(), lines)

    def test_english_apostrophe_and_quotes(self):
        # 「don'|t」で切らない。開き引用符（"の前が空白）を行末に置かず、行頭に置くのはよい
        for text in ("I don't know what you mean", "it's a wonderful day isn't it", "they're sure we'll win",
                     "you shouldn't've done that", 'She said "hello world" to me',
                     'He told me "no way" and left', 'Say "yes" or "no" now please'):
            for width in range(max(len(word) for word in text.split()), 25):  # どの単語も1行に収まる幅
                with self.subTest(text=text, width=width):
                    lines = break_lines(text, width)
                    self.assertEqual(" ".join(lines), text)
                    for before, after in zip(lines, lines[1:]):
                        self.assertNotEqual(before[-1], "'", lines)
                        self.assertNotEqual(after[0], "'", lines)
                        self.assertFalse(before.endswith(' "') or before == '"', lines)

    def test_kinsoku_wins_over_fewer_lines(self):
        # 幅4（全角2文字）: 「あい|、う」なら2行だが行頭が読点。禁則を守って3行にする
        self.assertEqual(break_lines("あい、う", 4), ["あ", "い、", "う"])

    def test_zero_width_flood_is_linear_and_complete(self):
        import time
        text = "e" + "́" * 20_000
        started = time.perf_counter()
        lines = break_lines(text, 8)
        self.assertLess(time.perf_counter() - started, 5)
        self.assertEqual("".join(lines), text)


class WrapCuesTest(unittest.TestCase):
    def test_short_text_is_one_line(self):
        self.assertEqual(wrap_cues("こんにちは", ShapeOptions()), [("こんにちは",)])

    def test_sentences_become_separate_cues(self):
        self.assertEqual(wrap_cues("はい。そうです。", ShapeOptions()), [("はい。",), ("そうです。",)])

    def test_long_text_without_punctuation_is_cut_by_width(self):
        cues = wrap_cues("あ" * 20, ShapeOptions(max_width=8, max_lines=2))
        self.assertEqual(cues, [("ああああ", "ああああ"), ("ああああ", "ああああ"), ("ああああ",)])

    def test_line_never_starts_with_punctuation(self):
        cues = wrap_cues("ああああ。", ShapeOptions(max_width=8))
        self.assertEqual(len(cues), 1)
        self.assertEqual(len(cues[0]), 2)
        self.assertNotEqual(cues[0][1][0], "。")
        self.assertEqual("".join(cues[0]), "ああああ。")

    def test_text_is_preserved(self):
        text = "今日は、とても良い天気ですね。散歩に行きましょうか？ええ、行きましょう！" * 3
        cues = wrap_cues(text, ShapeOptions(max_width=10))
        self.assertEqual("".join("".join(c) for c in cues), text)

    def test_max_lines_one(self):
        cues = wrap_cues("あいうえおかきくけこ", ShapeOptions(max_width=10, max_lines=1))
        self.assertEqual(cues, [("あいうえお",), ("かきくけこ",)])


class OptionsTest(unittest.TestCase):
    def test_rejects_out_of_range(self):
        for kwargs in ({"max_width": 3}, {"max_width": 101}, {"max_lines": 0}, {"max_lines": 5},
                       {"min_duration_ms": MIN_VISIBLE_MS - 1}, {"max_duration_ms": 60_001},
                       {"min_duration_ms": 3000, "max_duration_ms": 2000}, {"max_width": True}, {"max_width": 10.0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ShapeOptions(**kwargs)


class TimingTest(unittest.TestCase):
    def test_single_segment_keeps_its_time(self):
        report = shape([Segment(1000, 3500, "こんにちは")])
        self.assertEqual(report.cues, [Cue(1000, 3500, ("こんにちは",))])

    def test_duration_is_split_by_characters(self):
        report = shape([Segment(0, 4000, "はい。そうです。")])  # 3文字 : 5文字（句点も数える）
        self.assertEqual([(c.start_ms, c.end_ms) for c in report.cues], [(0, 1500), (1500, 4000)])

    def test_overlap_is_resolved_by_trimming_previous(self):
        report = shape([Segment(0, 3000, "前のセリフ"), Segment(2000, 4000, "次のセリフ")])
        self.assertEqual([(c.start_ms, c.end_ms) for c in report.cues], [(0, 2000), (2000, 4000)])
        self.assertEqual(report.overlaps_fixed, 1)

    def test_out_of_order_input_is_sorted(self):
        report = shape([Segment(5000, 6000, "後"), Segment(0, 1500, "先")])
        self.assertEqual(texts(report.cues), [["先"], ["後"]])

    def test_same_start_keeps_both_visible(self):
        report = shape([Segment(1000, 2000, "A"), Segment(1000, 2000, "B")])
        a, b = report.cues
        self.assertEqual(a.lines, ("A",))
        self.assertGreaterEqual(a.end_ms - a.start_ms, MIN_VISIBLE_MS)
        self.assertLessEqual(a.end_ms, b.start_ms)
        self.assertGreater(b.end_ms, b.start_ms)

    def test_min_duration_extends_but_not_into_next(self):
        report = shape([Segment(0, 200, "短い"), Segment(600, 2000, "次"), Segment(5000, 5100, "最後")],
                       ShapeOptions(min_duration_ms=1000))
        self.assertEqual([(c.start_ms, c.end_ms) for c in report.cues], [(0, 600), (600, 2000), (5000, 6000)])
        self.assertEqual(report.extended, 2)

    def test_zero_length_segment_gets_min_duration(self):
        report = shape([Segment(1000, 1000, "一瞬")])
        self.assertEqual((report.cues[0].start_ms, report.cues[0].end_ms), (1000, 2000))

    def test_max_duration_clamps(self):
        report = shape([Segment(0, 30_000, "長い無音を含む")], ShapeOptions(max_duration_ms=7000))
        self.assertEqual(report.cues[0].end_ms, 7000)
        self.assertEqual(report.clamped, 1)

    def test_extension_does_not_reach_100_hours(self):
        # 入力の上限（開始 359999 秒）でも、延長した終わりは 99:59:59.999 まで（SRT の時が3桁にならない）
        report = shape([Segment(359_999_000, 359_999_000, "最後")], ShapeOptions(min_duration_ms=60_000, max_duration_ms=60_000))
        self.assertEqual(report.cues[0].end_ms, MAX_END_MS)
        self.assertEqual(MAX_END_MS, 100 * 3600 * 1000 - 1)

    def test_empty_input(self):
        self.assertEqual(shape([]).cues, [])

    def test_invariants_on_random_input(self):
        rng = random.Random(84)
        pool = "あいうえおかきくけこ、。！？「」 abcXYZ.,"
        for _ in range(200):
            options = ShapeOptions(max_width=rng.randint(4, 40), max_lines=rng.randint(1, 3),
                                   min_duration_ms=rng.randint(100, 2000), max_duration_ms=rng.randint(2000, 8000))
            segments = []
            for _ in range(rng.randint(0, 12)):
                start = rng.randint(0, 20_000)
                text = "".join(rng.choice(pool) for _ in range(rng.randint(1, 60))).strip() or "x"
                segments.append(Segment(start, start + rng.randint(0, 6000), " ".join(text.split())))
            cues = shape(segments, options).cues
            for i, cue in enumerate(cues):
                self.assertLess(cue.start_ms, cue.end_ms)
                self.assertLessEqual(cue.end_ms - cue.start_ms, options.max_duration_ms)
                self.assertLessEqual(len(cue.lines), options.max_lines)
                for line in cue.lines:
                    self.assertTrue(line)
                    self.assertLessEqual(display_width(line), options.max_width, line)
                if i + 1 < len(cues):
                    self.assertLessEqual(cue.end_ms, cues[i + 1].start_ms)

    def test_no_line_starts_with_forbidden_mark_in_hard_splits(self):
        # 句読点が連続しない文なら、どの幅でも行頭に禁則文字は来ない
        # （「。、、、」のように行幅を超える連続は収まらないので、行幅の上限を優先する。docs/requirements.md F3）
        rng = random.Random(7)
        for _ in range(500):
            chars = []
            for _ in range(rng.randint(1, 40)):
                chars.append(rng.choice("あいうえお。、") if chars and chars[-1] not in "。、" else rng.choice("あいうえお"))
            text = "".join(chars)
            for cue in wrap_cues(text, ShapeOptions(max_width=rng.randint(4, 12))):
                for line in cue:
                    self.assertNotIn(line[0], NO_LINE_START, (text, cue))

    def test_long_run_of_marks_keeps_width_limit(self):
        for cue in wrap_cues("あ。、、、、", ShapeOptions(max_width=4)):
            for line in cue:
                self.assertLessEqual(display_width(line), 4)

    def test_large_input_is_fast(self):
        import time
        segments = [Segment(i * 1000, i * 1000 + 900, "あ" * 4000) for i in range(50)]
        started = time.perf_counter()
        shape(segments)
        self.assertLess(time.perf_counter() - started, 10)
        # 最悪形: 句読点も空白も無い半角の長文 × 最大の行幅（1文字ごとに行幅ぶん遡る）
        segments = [Segment(i * 1000, i * 1000 + 900, "a" * 5000) for i in range(20)]
        started = time.perf_counter()
        shape(segments, ShapeOptions(max_width=100))
        self.assertLess(time.perf_counter() - started, 15)


if __name__ == "__main__":
    unittest.main()
