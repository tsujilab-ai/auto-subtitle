import unittest

from auto_subtitle.shape import Cue
from auto_subtitle.writers import format_timestamp, render, to_srt, to_vtt


class TimestampTest(unittest.TestCase):
    def test_srt_uses_comma_and_vtt_uses_period(self):
        self.assertEqual(format_timestamp(1500, ","), "00:00:01,500")
        self.assertEqual(format_timestamp(1500, "."), "00:00:01.500")

    def test_over_one_hour(self):
        self.assertEqual(format_timestamp(3_661_001, ","), "01:01:01,001")
        self.assertEqual(format_timestamp(36_000_000 * 10 + 59_999, "."), "100:00:59.999")

    def test_zero_and_negative(self):
        self.assertEqual(format_timestamp(0, ","), "00:00:00,000")
        with self.assertRaises(ValueError):
            format_timestamp(-1, ",")


class WriterTest(unittest.TestCase):
    cues = [Cue(0, 1500, ("こんにちは",)), Cue(3_600_000, 3_602_250, ("一行目", "二行目"))]

    def test_srt_exact(self):
        self.assertEqual(to_srt(self.cues), (
            "1\n00:00:00,000 --> 00:00:01,500\nこんにちは\n\n"
            "2\n01:00:00,000 --> 01:00:02,250\n一行目\n二行目\n\n"))

    def test_vtt_exact(self):
        self.assertEqual(to_vtt(self.cues), (
            "WEBVTT\n\n"
            "00:00:00.000 --> 00:00:01.500\nこんにちは\n\n"
            "01:00:00.000 --> 01:00:02.250\n一行目\n二行目\n\n"))

    def test_empty(self):
        self.assertEqual(to_srt([]), "")
        self.assertEqual(to_vtt([]), "WEBVTT\n\n")

    def test_markup_and_arrow_are_neutralized(self):
        cue = [Cue(0, 1000, ("<i>a</i> & b --> c",))]
        vtt = to_vtt(cue)
        self.assertIn("&lt;i&gt;a&lt;/i&gt; &amp; b --&gt; c", vtt)
        self.assertEqual(vtt.count("-->"), 1)  # 時刻行の1つだけ
        srt = to_srt(cue)
        self.assertIn("＜i＞a＜/i＞ & b --＞ c", srt)
        self.assertEqual(srt.count("-->"), 1)
        self.assertNotIn("<", srt)

    def test_render_dispatch(self):
        self.assertTrue(render(self.cues, "vtt").startswith("WEBVTT"))
        self.assertTrue(render(self.cues, "srt").startswith("1\n"))
        with self.assertRaises(ValueError):
            render(self.cues, "ass")


if __name__ == "__main__":
    unittest.main()
