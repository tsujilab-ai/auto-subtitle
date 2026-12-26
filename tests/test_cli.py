import contextlib
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

from auto_subtitle.__main__ import main
from auto_subtitle.textutil import display_width
from auto_subtitle.transcribe import FasterWhisperTranscriber

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def run(argv, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv, **kwargs)
        except SystemExit as exc:  # argparse の使い方エラー
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def unavailable_factory(model, device):
    return FasterWhisperTranscriber(model, device, importer=lambda name: (_ for _ in ()).throw(ModuleNotFoundError(name)))


class CliTestBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write_segments(self, items, name="s.json"):
        path = self.dir / name
        path.write_bytes(json.dumps({"segments": items}, ensure_ascii=False).encode("utf-8"))
        return path


class BuildTest(CliTestBase):
    def test_srt_to_stdout(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "こんにちは"}])
        code, out, err = run(["build", str(path)])
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "1\n00:00:00,000 --> 00:00:02,000\nこんにちは\n\n")
        self.assertIn("1 キュー（srt）", err)

    def test_vtt_by_out_suffix(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "こんにちは"}])
        out_path = self.dir / "movie.vtt"
        code, out, err = run(["build", str(path), "--out", str(out_path)])
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        self.assertTrue(out_path.read_bytes().decode("utf-8").startswith("WEBVTT\n\n00:00:00.000 --> 00:00:02.000"))

    def test_format_option_wins_over_suffix(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "x"}])
        out_path = self.dir / "movie.txt"
        self.assertEqual(run(["build", str(path), "--out", str(out_path), "--format", "vtt"])[0], 0)
        self.assertTrue(out_path.read_text(encoding="utf-8").startswith("WEBVTT"))

    def test_existing_out_needs_force(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "x"}])
        out_path = self.dir / "a.srt"
        out_path.write_bytes(b"keep")
        code, _, err = run(["build", str(path), "--out", str(out_path)])
        self.assertEqual(code, 1)
        self.assertIn("--force", err)
        self.assertEqual(out_path.read_bytes(), b"keep")
        self.assertEqual(run(["build", str(path), "--out", str(out_path), "--force"])[0], 0)
        self.assertIn(b"-->", out_path.read_bytes())

    def test_out_same_as_input_is_refused_even_with_force(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "x"}])
        before = path.read_bytes()
        code, _, err = run(["build", str(path), "--out", str(path), "--force"])
        self.assertEqual(code, 1)
        self.assertIn("入力ファイルと同じ", err)
        self.assertEqual(path.read_bytes(), before)

    def test_out_folder_problems(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "x"}])
        self.assertEqual(run(["build", str(path), "--out", str(self.dir), "--force"])[0], 1)
        self.assertEqual(run(["build", str(path), "--out", str(self.dir / "no" / "a.srt")])[0], 1)

    def test_file_errors_exit_1_without_traceback(self):
        cases = {
            "missing": self.dir / "none.json",
            "broken": self.dir / "broken.json",
            "deep": self.dir / "deep.json",
            "empty-only": self.write_segments([{"start": 0, "end": 1, "text": " "}], "empty.json"),
        }
        cases["broken"].write_bytes(b"{")
        cases["deep"].write_bytes(b"[" * 300_000 + b"]" * 300_000)
        for name, path in cases.items():
            with self.subTest(name):
                code, out, err = run(["build", str(path)])
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn("エラー:", err)
                self.assertNotIn("Traceback", err)

    def test_skipped_segments_write_output_but_exit_1(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "ok"}, {"start": "x", "end": 1, "text": "bad"}])
        code, out, err = run(["build", str(path)])
        self.assertEqual(code, 1)
        self.assertIn("ok", out)
        self.assertIn("警告: セグメント 1 を飛ばしました", err)

    def test_all_segments_invalid_shows_reasons_before_error(self):
        # QA u11: 全部が不正のとき、飛ばした理由を出さずに「字幕にする文字がありません」だけになっていた
        path = self.write_segments([{"start": "x", "end": 1, "text": "a"}, {"start": 0, "end": 1, "text": "b" * 6000}])
        code, out, err = run(["build", str(path)])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("警告: セグメント 0 を飛ばしました: start が不正です", err)
        self.assertIn("警告: セグメント 1 を飛ばしました: text が長すぎます", err)
        self.assertLess(err.index("警告:"), err.index("字幕にする文字がありません"))

    def test_srt_angle_brackets_fit_max_width_after_full_width(self):
        # SRT は < > を全角（幅2）にするので、幅は全角にした後の文字で数える
        path = self.write_segments([{"start": 0, "end": 2, "text": "<b>" * 4}])
        for fmt in ("srt", "vtt"):
            with self.subTest(fmt=fmt):
                code, out, err = run(["build", str(path), "--format", fmt, "--max-width", "8", "--max-lines", "4"])
                self.assertEqual(code, 0, err)
                body = [line for line in out.split("\n") if line and "-->" not in line and not line.isdigit()
                        and line != "WEBVTT"]
                self.assertTrue(body)
                for line in body:
                    shown = line.replace("&lt;", "<").replace("&gt;", ">")
                    self.assertLessEqual(display_width(shown), 8, line)

    def test_usage_errors_exit_2(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "x"}])
        for extra in (["--max-width", "１６"], ["--max-width", "3"], ["--max-lines", "9"], ["--min-duration", "-1"],
                      ["--min-duration", "1,5"], ["--min-duration", "5", "--max-duration", "2"],
                      ["--min-ratio", "1.5"], ["--format", "ass"]):
            with self.subTest(extra=extra):
                code, _, err = run(["build", str(path), *extra])
                self.assertEqual(code, 2)
                self.assertNotIn("Traceback", err)

    def test_shape_options_are_applied(self):
        path = self.write_segments([{"start": 0, "end": 30, "text": "あいうえおかきくけこ"}])
        code, out, _ = run(["build", str(path), "--max-width", "10", "--max-lines", "1", "--max-duration", "2.5"])
        self.assertEqual(code, 0)
        self.assertIn("00:00:00,000 --> 00:00:02,500\nあいうえお\n\n2\n00:00:15,000 --> 00:00:17,500\nかきくけこ", out)

    def test_script_alignment(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "こんにちわ"}])
        script = self.dir / "script.txt"
        script.write_bytes("# 架空\nこんにちは！\n".encode("utf-8"))
        code, out, err = run(["build", str(path), "--script", str(script)])
        self.assertEqual(code, 0, err)
        self.assertIn("こんにちは！", out)
        self.assertIn("台本寄せ: 一致率 80%", err)

    def test_script_alignment_reports_adlib_kept_inside_segment(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "今日はいい天気、最高だね"}])
        script = self.dir / "script.txt"
        script.write_bytes("今日はいい天気。\n".encode("utf-8"))
        code, out, err = run(["build", str(path), "--script", str(script)])
        self.assertEqual(code, 0, err)
        self.assertIn("今日はいい天気。\n\n2\n00:00:01,333 --> 00:00:02,333\n最高だね\n", out)  # 句点でキューが分かれる
        self.assertIn("セグメントの中に残したアドリブ 4 字", err)

    def test_unrelated_script_warns_and_exits_1(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "今日は晴れ"}])
        script = self.dir / "script.txt"
        script.write_bytes("全然ちがう文章".encode("utf-8"))
        code, out, err = run(["build", str(path), "--script", str(script)])
        self.assertEqual(code, 1)
        self.assertIn("今日は晴れ", out)
        self.assertIn("台本寄せをしませんでした", err)

    def test_script_errors(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "x"}])
        empty = self.dir / "empty.txt"
        empty.write_bytes(b"# only comment\n")
        for script in (self.dir / "none.txt", empty):
            with self.subTest(script=script.name):
                code, out, err = run(["build", str(path), "--script", str(script)])
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertNotIn("Traceback", err)

    def test_sample_files_end_to_end(self):
        out_path = self.dir / "sample.srt"
        code, _, err = run(["build", str(SAMPLES / "sample_segments.json"), "--script", str(SAMPLES / "sample_script.txt"),
                            "--out", str(out_path)])
        self.assertEqual(code, 0, err)
        srt = out_path.read_text(encoding="utf-8")
        self.assertIn("皆さん、こんにちは。", srt)
        self.assertIn("えーと", srt)  # 台本に無いので残る
        self.assertNotIn("こんにちわ", srt)


class TtyWrapper(io.TextIOWrapper):
    def isatty(self):
        return True


class EncodingTest(CliTestBase):
    def run_with_cp932_streams(self, argv, stream_class=io.TextIOWrapper):
        # Windows でリダイレクトしたときと同じ: cp932・errors=strict・改行は CRLF に変換
        buffer = io.BytesIO()
        stream = stream_class(buffer, encoding="cp932", newline="\r\n")
        err_buffer = io.BytesIO()
        err_stream = io.TextIOWrapper(err_buffer, encoding="cp932", newline="\r\n")
        saved = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = stream, err_stream
        try:
            code = main(argv)
            stream.flush()
            err_stream.flush()
        finally:
            sys.stdout, sys.stderr = saved
        return code, buffer.getvalue(), err_buffer.getvalue()

    def test_redirected_stdout_is_utf8_with_lf(self):
        # QA/レビュー u11: リダイレクト先のファイルが cp932・CRLF になっていた（WebVTT は UTF-8 必須）
        path = self.write_segments([{"start": 0, "end": 2, "text": "最高😀です"}])
        for fmt, expected in (("vtt", "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\n最高😀です\n\n"),
                              ("srt", "1\n00:00:00,000 --> 00:00:02,000\n最高😀です\n\n")):
            with self.subTest(fmt=fmt):
                code, out, err = self.run_with_cp932_streams(["build", str(path), "--format", fmt])
                self.assertEqual(code, 0, err.decode("cp932", "replace"))
                self.assertEqual(out, expected.encode("utf-8"))
                self.assertIn("1 キュー".encode("cp932"), err)

    def test_terminal_stdout_does_not_crash_on_emoji(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "最高😀です"}])
        code, out, _ = self.run_with_cp932_streams(["build", str(path)], TtyWrapper)
        self.assertEqual(code, 0)
        self.assertIn("最高?です".encode("cp932"), out)

    def test_out_file_keeps_emoji_in_utf8(self):
        path = self.write_segments([{"start": 0, "end": 2, "text": "最高😀です"}])
        out_path = self.dir / "a.srt"
        self.assertEqual(run(["build", str(path), "--out", str(out_path)])[0], 0)
        self.assertIn("最高😀です", out_path.read_bytes().decode("utf-8"))


class TranscribeCliTest(CliTestBase):
    def test_missing_faster_whisper_prints_guide_and_exits_1(self):
        audio = self.dir / "voice.wav"
        audio.write_bytes(b"RIFF")
        code, out, err = run(["transcribe", str(audio)], transcriber_factory=unavailable_factory)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("pip install faster-whisper", err)
        self.assertNotIn("Traceback", err)

    def test_with_fake_engine_writes_segments_json(self):
        from auto_subtitle.segments import Segment

        class Fake:
            def transcribe(self, audio, language=None):
                return [Segment(0, 1500, f"{language}:{audio.name}")]

        audio = self.dir / "voice.wav"
        audio.write_bytes(b"RIFF")
        out_path = self.dir / "seg.json"
        code, _, err = run(["transcribe", str(audio), "--language", "ja", "--out", str(out_path)],
                           transcriber_factory=lambda model, device: Fake())
        self.assertEqual(code, 0, err)
        data = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual(data["segments"][0], {"id": 0, "start": 0.0, "end": 1.5, "text": "ja:voice.wav"})
        # そのまま build に渡せる
        self.assertEqual(run(["build", str(out_path)])[0], 0)

    def test_missing_audio_and_bad_language(self):
        fake = types.SimpleNamespace(transcribe=lambda audio, language=None: [])
        code, _, err = run(["transcribe", str(self.dir / "none.wav")], transcriber_factory=lambda model, device: fake)
        self.assertEqual(code, 1)
        self.assertIn("音声ファイルがありません", err)
        self.assertEqual(run(["transcribe", "a.wav", "--language", "JA"])[0], 2)
        self.assertEqual(run(["transcribe", "a.wav", "--device", "gpu"])[0], 2)

    def test_model_and_device_are_passed_to_factory(self):
        calls = []
        fake = types.SimpleNamespace(transcribe=lambda audio, language=None: [])
        audio = self.dir / "voice.wav"
        audio.write_bytes(b"RIFF")
        for extra, expected in (([], ("small", "auto")),
                                (["--model", "large-v3-turbo", "--device", "cpu"], ("large-v3-turbo", "cpu")),
                                (["--device", "cuda"], ("small", "cuda"))):
            with self.subTest(extra=extra):
                code, _, err = run(["transcribe", str(audio), *extra],
                                   transcriber_factory=lambda model, device: calls.append((model, device)) or fake)
                self.assertEqual(code, 0, err)
                self.assertEqual(calls[-1], expected)


if __name__ == "__main__":
    unittest.main()
