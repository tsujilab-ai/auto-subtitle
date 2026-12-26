import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auto_subtitle import segments as seg_mod
from auto_subtitle.segments import LoadError, Segment, load_segments, parse_segments, seconds_to_ms
from auto_subtitle.textutil import clean_text, display_width


def dump(items) -> str:
    return json.dumps({"segments": items}, ensure_ascii=False)


class SecondsToMsTest(unittest.TestCase):
    def test_converts_to_integer_milliseconds(self):
        self.assertEqual(seconds_to_ms(0), 0)
        self.assertEqual(seconds_to_ms(61.5), 61500)
        self.assertEqual(seconds_to_ms(3723.004), 3723004)

    def test_rejects_non_numbers(self):
        for value in (True, False, "1.5", None, [1]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                seconds_to_ms(value)

    def test_rejects_out_of_range(self):
        for value in (-0.001, float("inf"), float("nan"), seg_mod.MAX_TIME_SECONDS + 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                seconds_to_ms(value)
        self.assertEqual(seconds_to_ms(seg_mod.MAX_TIME_SECONDS), seg_mod.MAX_TIME_SECONDS * 1000)


class ParseSegmentsTest(unittest.TestCase):
    def test_reads_whisper_dict_and_bare_list(self):
        items = [{"id": 0, "start": 0.0, "end": 1.2, "text": " こんにちは"}, {"start": 1.2, "end": 2, "text": "元気？"}]
        expected = [Segment(0, 1200, "こんにちは"), Segment(1200, 2000, "元気？")]
        self.assertEqual(parse_segments(dump(items)).segments, expected)
        self.assertEqual(parse_segments(json.dumps(items, ensure_ascii=False)).segments, expected)

    def test_empty_text_is_skipped_without_warning(self):
        result = parse_segments(dump([{"start": 0, "end": 1, "text": "  \n "}, {"start": 1, "end": 2, "text": "はい"}]))
        self.assertEqual([s.text for s in result.segments], ["はい"])
        self.assertEqual(result.empty_count, 1)
        self.assertEqual(result.warnings, [])

    def test_invalid_items_become_warnings_and_others_survive(self):
        bad = [
            {"end": 1, "text": "start なし"},
            {"start": "0", "end": 1, "text": "文字列の時刻"},
            {"start": True, "end": 1, "text": "bool の時刻"},
            {"start": -1, "end": 1, "text": "負"},
            {"start": 2, "end": 1, "text": "逆転"},
            {"start": 0, "end": 1, "text": 123},
            {"start": 0, "end": 1, "text": "あ" * (seg_mod.MAX_TEXT_CHARS + 1)},
            "オブジェクトでない",
        ]
        result = parse_segments(dump(bad + [{"start": 5, "end": 6, "text": "生き残る"}]))
        self.assertEqual([s.text for s in result.segments], ["生き残る"])
        self.assertEqual(result.skipped_count, len(bad))
        self.assertEqual(len(result.warnings), len(bad))
        self.assertIn("セグメント 0", result.warnings[0])
        self.assertIn("end が start より前", result.warnings[4])

    def test_zero_length_segment_is_kept(self):
        self.assertEqual(parse_segments(dump([{"start": 3, "end": 3, "text": "一瞬"}])).segments, [Segment(3000, 3000, "一瞬")])

    def test_nan_and_infinity_tokens_are_rejected(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            raw = '{"segments": [{"start": %s, "end": 1, "text": "x"}]}' % token
            with self.subTest(token=token), self.assertRaises(LoadError):
                parse_segments(raw)

    def test_warnings_are_capped(self):
        bad = [{"start": -1, "end": 1, "text": "x"}] * (seg_mod.MAX_WARNINGS_SHOWN + 5)
        result = parse_segments(dump(bad))
        self.assertEqual(result.skipped_count, seg_mod.MAX_WARNINGS_SHOWN + 5)
        self.assertEqual(len(result.warnings), seg_mod.MAX_WARNINGS_SHOWN + 1)
        self.assertIn("ほか 5 件", result.warnings[-1])

    def test_whole_input_errors(self):
        cases = {
            "not json": "{",
            "no segments key": '{"text": "x"}',
            "segments not list": '{"segments": {}}',
            "scalar": '"x"',
        }
        for name, raw in cases.items():
            with self.subTest(name), self.assertRaises(LoadError):
                parse_segments(raw)

    def test_deeply_nested_json_is_a_load_error(self):
        with self.assertRaises(LoadError):
            parse_segments("[" * 200_000 + "]" * 200_000)

    def test_too_many_segments(self):
        with mock.patch.object(seg_mod, "MAX_SEGMENTS", 2):
            with self.assertRaises(LoadError):
                parse_segments(dump([{"start": 0, "end": 1, "text": "x"}] * 3))

    def test_control_and_bidi_characters_are_removed(self):
        result = parse_segments(dump([{"start": 0, "end": 1, "text": "あ\x1b[31m‮い\tう\r\nえ"}]))
        self.assertEqual(result.segments[0].text, "あ[31mい う え")


class LoadSegmentsFileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_utf8_with_bom(self):
        path = self.dir / "s.json"
        path.write_bytes("﻿".encode("utf-8") + dump([{"start": 0, "end": 1, "text": "はい"}]).encode("utf-8"))
        self.assertEqual(load_segments(path).segments[0].text, "はい")

    def test_missing_non_utf8_and_too_large(self):
        with self.assertRaises(LoadError):
            load_segments(self.dir / "none.json")
        sjis = self.dir / "sjis.json"
        sjis.write_bytes(dump([{"start": 0, "end": 1, "text": "はい"}]).encode("cp932"))
        with self.assertRaises(LoadError):
            load_segments(sjis)
        big = self.dir / "big.json"
        big.write_bytes(b"[]" + b" " * 100)
        with mock.patch.object(seg_mod, "MAX_BYTES", 50), self.assertRaises(LoadError):
            load_segments(big)

    def test_folder_is_not_a_file(self):
        with self.assertRaises(LoadError):
            load_segments(self.dir)


class TextUtilTest(unittest.TestCase):
    def test_display_width(self):
        self.assertEqual(display_width("abc"), 3)
        self.assertEqual(display_width("あい"), 4)
        self.assertEqual(display_width("ｱｲ"), 2)  # 半角カナ
        self.assertEqual(display_width("Ａ１"), 4)  # 全角英数
        self.assertEqual(display_width("é"), 1)  # 結合文字は幅0

    def test_clean_text_collapses_spaces(self):
        self.assertEqual(clean_text("  a 　 b\n\nc  "), "a b c")


if __name__ == "__main__":
    unittest.main()
