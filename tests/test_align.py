import random
import time
import unittest
from unittest import mock

from auto_subtitle import align as align_mod
from auto_subtitle.align import AlignError, align_to_script, script_body
from auto_subtitle.segments import Segment


def segs(*texts):
    return [Segment(i * 2000, i * 2000 + 1500, t) for i, t in enumerate(texts)]


class AlignTest(unittest.TestCase):
    def test_transcript_wording_is_replaced_by_script(self):
        result = align_to_script(segs("こんにちわ", "今日はいい天気"), "こんにちは。今日はいい天気ですね。")
        self.assertTrue(result.applied)
        self.assertEqual([s.text for s in result.segments], ["こんにちは。", "今日はいい天気ですね。"])
        self.assertEqual(result.replaced, 2)

    def test_times_are_unchanged(self):
        original = segs("こんにちわ", "今日はいい天気")
        result = align_to_script(original, "こんにちは。今日はいい天気ですね。")
        self.assertEqual([(s.start_ms, s.end_ms) for s in result.segments],
                         [(s.start_ms, s.end_ms) for s in original])

    def test_adlib_not_in_script_is_kept(self):
        result = align_to_script(segs("おはようございます", "えーと", "それでは始めます"),
                                 "おはようございます。それでは始めます。")
        self.assertEqual([s.text for s in result.segments], ["おはようございます。", "えーと", "それでは始めます。"])
        self.assertEqual(result.kept, 1)

    def test_script_numbers_and_width_are_normalized_for_matching(self):
        result = align_to_script(segs("ＡＢＣ社の売上は３割増"), "ABC社の売上は3割増！")
        self.assertEqual(result.segments[0].text, "ABC社の売上は3割増！")

    def test_leading_bracket_moves_with_first_character(self):
        result = align_to_script(segs("はいわかりました"), "「はい、分かりました」")
        self.assertEqual(result.segments[0].text, "「はい、分かりました」")
        self.assertTrue(result.applied)

    def test_script_only_text_at_boundary_is_split_at_punctuation(self):
        result = align_to_script(segs("おはよう", "始めます"), "おはようございます。それでは始めます。")
        self.assertEqual([s.text for s in result.segments], ["おはようございます。", "それでは始めます。"])

    def test_script_only_text_after_punctuation_goes_to_next(self):
        result = align_to_script(segs("おはよう", "始めます"), "おはよう。それでは始めます。")
        self.assertEqual([s.text for s in result.segments], ["おはよう。", "それでは始めます。"])

    def test_script_only_text_without_punctuation_goes_to_previous(self):
        result = align_to_script(segs("おはよう", "始めます"), "おはようそれでは始めます")
        self.assertEqual([s.text for s in result.segments], ["おはようそれでは", "始めます"])

    def test_script_outside_the_recording_is_not_used(self):
        result = align_to_script(segs("今日はいい天気", "散歩に行こう"),
                                 "前の場面の台詞です。今日はいい天気。散歩に行こう。次の場面の台詞です。")
        self.assertEqual([s.text for s in result.segments], ["今日はいい天気。", "散歩に行こう。"])
        self.assertEqual(result.unused_script_chars, 18)  # 「前の場面の台詞です」「次の場面の台詞です」

    def test_long_script_only_part_in_the_middle_is_not_used(self):
        middle = "撮らなかった場面の長い台詞がここに入ります。とても長いです。"
        result = align_to_script(segs("今日はいい天気", "散歩に行こう"), f"今日はいい天気。{middle}散歩に行こう。")
        self.assertEqual([s.text for s in result.segments], ["今日はいい天気。", "散歩に行こう。"])
        self.assertGreater(result.unused_script_chars, align_mod.MAX_INSERT_KEYS)

    def test_opening_bracket_moves_with_next_line(self):
        result = align_to_script(segs("はい", "そうです"), "はい。「そうです」")
        self.assertEqual([s.text for s in result.segments], ["はい。", "「そうです」"])

    def test_unrelated_script_is_not_applied(self):
        original = segs("今日は晴れです", "明日は雨です")
        result = align_to_script(original, "まったく関係のない文章をここに書きます")
        self.assertFalse(result.applied)
        self.assertEqual(result.segments, original)
        self.assertTrue(result.warnings)

    def test_min_ratio_boundary(self):
        # 文字起こし10字のうち台本と一致するのは8字（80%）
        original = segs("あいうえおかきくけこ")
        self.assertTrue(align_to_script(original, "あいうえおかきくXY", min_ratio=0.8).applied)
        self.assertFalse(align_to_script(original, "あいうえおかきくXY", min_ratio=0.81).applied)

    def test_comment_and_blank_lines_are_ignored(self):
        self.assertEqual(script_body("# シーン1\n\n田中：こんにちは\n  # メモ\nさようなら\n"), "田中：こんにちは さようなら")

    def test_empty_script_is_an_error(self):
        for script in ("", "\n\n", "# ト書きだけ\n", "。、！"):
            with self.subTest(script=script), self.assertRaises(AlignError):
                align_to_script(segs("はい"), script)

    def test_transcript_without_letters_is_not_applied(self):
        original = segs("♪", "……")
        result = align_to_script(original, "台本です")
        self.assertFalse(result.applied)
        self.assertEqual(result.segments, original)

    def test_too_long_is_an_error(self):
        with mock.patch.object(align_mod, "MAX_ALIGN_CHARS", 5):
            with self.assertRaises(AlignError):
                align_to_script(segs("あいう"), "あいうえおか")
            with self.assertRaises(AlignError):
                align_to_script(segs("あいうえおか"), "あいう")

    def test_adlib_is_not_replaced_by_unrecorded_script_line(self):
        # 2つ目の「えーと」は台本に無いアドリブ。撮っていない台本の台詞に置き換えない
        original = [Segment(0, 1000, "おはようございます"), Segment(1000, 2000, "えーと"),
                    Segment(2000, 3000, "それでは始めます")]
        result = align_to_script(original, "おはようございます。何か別の場面で話す長い台詞が入ります。それでは始めます。")
        self.assertEqual([s.text for s in result.segments], ["おはようございます。", "えーと", "それでは始めます。"])
        self.assertEqual(result.kept, 1)
        self.assertEqual(result.unused_script_chars, 18)  # 「何か別の場面で話す長い台詞が入ります」

    def test_adlib_of_similar_length_is_not_replaced(self):
        # 長さが近い（置換としては自然な）組でも、セグメントの自分の文字がほとんど一致しなければ寄せない
        result = align_to_script(segs("おはようございます", "えーと何だっけ", "それでは始めます"),
                                 "おはようございます。別の場面の台詞。それでは始めます。")
        self.assertEqual([s.text for s in result.segments], ["おはようございます。", "えーと何だっけ", "それでは始めます。"])
        self.assertEqual(result.unused_script_chars, 7)

    def test_adlib_sharing_one_kana_with_script_is_kept(self):
        # 「ね」1字だけ偶然一致しても、一致率 1/4 なので文字起こしのまま
        result = align_to_script(segs("おはようございます", "えーとね", "それでは始めます"),
                                 "おはようございます。別の場面で話す長い台詞ね。それでは始めます。")
        self.assertEqual([s.text for s in result.segments], ["おはようございます。", "えーとね", "それでは始めます。"])

    def test_segment_ratio_boundary(self):
        # 自分の4字のうち2字（50%）が一致。しきい値ちょうどは寄せる、上回るしきい値なら寄せない
        self.assertEqual(align_mod.SEGMENT_MIN_RATIO, 0.5)
        self.assertEqual(align_to_script(segs("あいうえ"), "あいかき", min_ratio=0).segments[0].text, "あいかき")
        with mock.patch.object(align_mod, "SEGMENT_MIN_RATIO", 0.51):
            result = align_to_script(segs("あいうえ"), "あいかき", min_ratio=0)
        self.assertEqual(result.segments[0].text, "あいうえ")
        self.assertEqual(result.unused_script_chars, 4)

    def test_long_adlib_against_short_script_part_is_kept(self):
        # 置換区間の長さが大きく違う（アドリブ 9 字 対 台本 2 字）ときは按分せず、アドリブを残して台本側を使わない
        result = align_to_script(segs("それではえーとですねあのー今日の料理を始めます"), "それでは早速今日の料理を始めます。")
        self.assertEqual(result.segments[0].text, "それではえーとですねあのー今日の料理を始めます。")
        self.assertEqual(result.adlib_chars, 9)
        self.assertEqual(result.unused_script_chars, 2)

    def test_long_script_only_part_without_sentence_end_is_not_used(self):
        # 文の切れ目が無くても、1か所で MAX_INSERT_KEYS を超える台本だけの部分は使わない
        middle = "撮らなかった場面の長い台詞がここに入りますとても長いです"
        for texts in (("今日はいい天気散歩に行こう",), ("今日はいい天気", "散歩に行こう")):
            with self.subTest(texts=texts):
                result = align_to_script(segs(*texts), f"今日はいい天気{middle}散歩に行こう")
                self.assertEqual("".join(s.text for s in result.segments), "今日はいい天気散歩に行こう")
                self.assertEqual(result.unused_script_chars, len(middle))

    def test_segment_never_becomes_empty(self):
        # ㍻ は比べる文字では「平成」の2字。2つ目の「成」だけを受け取るセグメントは文面が空になるので元のまま
        result = align_to_script(segs("平", "成"), "㍻", min_ratio=0)
        self.assertEqual([s.text for s in result.segments], ["㍻", "成"])

    def test_adlib_inside_segment_is_kept(self):
        result = align_to_script(segs("今日はいい天気、最高だね"), "今日はいい天気。")
        self.assertEqual(result.segments[0].text, "今日はいい天気。最高だね")
        self.assertEqual(result.adlib_chars, 4)
        result = align_to_script(segs("えーと、おはようございます"), "おはようございます。")
        self.assertEqual(result.segments[0].text, "えーと、おはようございます。")

    def test_swapped_script_lines_do_not_duplicate(self):
        # QA u11 C1: 台本の3行目と4行目が録音と逆。同じ文が2回（片方は誤った時刻に）出てはいけない
        lines = ["皆さんこんにちは、今日は簡単な朝ごはんを作ります。", "使うのは卵2個と食パン1枚、それからバターです。",
                 "まずフライパンを中火で温めます。", "バターが溶けたら卵を割り入れてください。",
                 "白身が固まってきたら火を止めます。", "パンにのせて塩を少しふったら完成です。", "それでは召し上がれ。"]
        script = "\n".join(lines[:2] + [lines[3], lines[2]] + lines[4:])
        result = align_to_script(segs(*lines), script)
        self.assertEqual([s.text for s in result.segments], lines)
        result = align_to_script(segs(*lines), "\n".join(reversed(lines)), min_ratio=0)  # 全部逆順でも寄せた場合
        self.assertEqual([s.text for s in result.segments], lines)

    def test_whole_sentence_is_not_swapped_in_by_substitution(self):
        # 長さの近い別の文どうしの置換で、録音の別の位置にある文を持ってこない（まとめられたセグメントは一致率が高い）
        original = segs("終わりに一言今日は晴れています", "明日は雨でしょう", "最初の挨拶です")
        result = align_to_script(original, "最初の挨拶です。今日は晴れています。明日は雨でしょう。終わりに一言。", min_ratio=0)
        self.assertEqual([s.text for s in result.segments],
                         ["終わりに一言今日は晴れています。", "明日は雨でしょう。", "最初の挨拶です"])

    def test_moved_line_inside_merged_segment_does_not_duplicate(self):
        result = align_to_script(segs("まずフライパンを温めますバターを溶かします", "卵を割ります"),
                                 "バターを溶かします。まずフライパンを温めます。卵を割ります。")
        joined = "".join(s.text for s in result.segments)
        self.assertEqual(joined.count("バター"), 1)
        self.assertEqual(joined.count("フライパン"), 1)

    def test_script_characters_are_used_at_most_once_and_adlib_segments_survive(self):
        # 性質テスト: 台本の文字はすべて別の字（漢字）。録音は台本の行を並べ替え・抜き・聞き落とし・誤認識し、
        # 2行を1セグメントにまとめ、アドリブ（ひらがな）のセグメントを挟む。台本の各文字は出力全体で高々1回、
        # アドリブのセグメントは元のまま
        rng = random.Random(1011)
        pool = [chr(c) for c in range(0x4E00, 0x4E00 + 3000)]
        adlib_kana = "".join(chr(c) for c in range(0x3042, 0x3093))
        katakana = "".join(chr(c) for c in range(0x30A2, 0x30F3))
        for trial in range(300):
            rng.shuffle(pool)
            chars = iter(pool)
            lines = ["".join(next(chars) for _ in range(rng.randint(3, 12))) for _ in range(rng.randint(2, 8))]
            order = list(range(len(lines)))
            for _ in range(rng.randint(0, 2)):
                a, b = rng.randrange(len(order)), rng.randrange(len(order))
                order[a], order[b] = order[b], order[a]
            texts, adlib_positions = [], []
            for index in order:
                if rng.random() < 0.15:
                    continue  # 撮っていない行
                line = list(lines[index])
                if rng.random() < 0.3:
                    del line[rng.randrange(len(line))]  # 聞き落とし
                if rng.random() < 0.3 and line:
                    line[rng.randrange(len(line))] = rng.choice(katakana)  # 誤認識
                if not line:
                    continue
                if texts and len(texts) - 1 not in adlib_positions and rng.random() < 0.3:
                    texts[-1] += "".join(line)  # 2行が1つのセグメントにまとまった
                else:
                    texts.append("".join(line))
                if rng.random() < 0.25:
                    adlib_positions.append(len(texts))
                    texts.append("".join(rng.choice(adlib_kana) for _ in range(rng.randint(1, 15))))
            if not texts:
                continue
            original = segs(*texts)
            script = rng.choice(["。", "\n", "！"]).join(lines)
            with self.subTest(trial=trial, script=script, texts=texts):
                result = align_to_script(original, script, min_ratio=0)
                self.assertEqual([(s.start_ms, s.end_ms) for s in result.segments],
                                 [(s.start_ms, s.end_ms) for s in original])
                joined = "".join(s.text for s in result.segments)
                for ch in set("".join(lines)):
                    self.assertLessEqual(joined.count(ch), 1, ch)
                for position in adlib_positions:
                    self.assertEqual(result.segments[position].text, texts[position])

    def test_alignment_at_size_limit_finishes_in_time(self):
        rng = random.Random(84)
        kana = "".join(chr(c) for c in range(0x3042, 0x3056))
        n = align_mod.MAX_ALIGN_CHARS
        transcript = "".join(rng.choice(kana) for _ in range(n))
        script = "".join(rng.choice(kana) for _ in range(n))
        segments = [Segment(i * 1000, i * 1000 + 900, transcript[i * 100:(i + 1) * 100]) for i in range(n // 100)]
        started = time.perf_counter()
        align_to_script(segments, script)
        self.assertLess(time.perf_counter() - started, 20)


if __name__ == "__main__":
    unittest.main()
