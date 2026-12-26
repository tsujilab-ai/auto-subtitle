import json
import types
import unittest
from pathlib import Path

from auto_subtitle.segments import Segment, parse_segments
from auto_subtitle.transcribe import (
    DEVICE_CHOICES,
    INSTALL_GUIDE,
    MODEL_CHOICES,
    FasterWhisperTranscriber,
    TranscribeError,
    TranscriberUnavailable,
    segments_to_json,
)


def missing(_name):
    raise ModuleNotFoundError("No module named 'faster_whisper'")


def fake_module(segments=None, error=None):
    calls = {}

    class WhisperModel:
        def __init__(self, size, device, compute_type):
            calls["init"] = (size, device, compute_type)

        def transcribe(self, path, language=None):
            calls["transcribe"] = (path, language)
            if error:
                raise error
            return iter(segments or []), types.SimpleNamespace(language=language or "ja")

    module = types.SimpleNamespace(WhisperModel=WhisperModel)
    return (lambda name: module), calls


def item(start, end, text):
    return types.SimpleNamespace(start=start, end=end, text=text)


class FasterWhisperAdapterTest(unittest.TestCase):
    def test_missing_library_explains_how_to_install(self):
        with self.assertRaises(TranscriberUnavailable) as ctx:
            FasterWhisperTranscriber(importer=missing)
        self.assertIn("pip install faster-whisper", str(ctx.exception))
        self.assertEqual(str(ctx.exception), INSTALL_GUIDE)

    def test_broken_install_is_unavailable(self):
        def broken(_name):
            raise OSError("DLL load failed")
        with self.assertRaises(TranscriberUnavailable):
            FasterWhisperTranscriber(importer=broken)
        with self.assertRaises(TranscriberUnavailable):
            FasterWhisperTranscriber(importer=lambda name: types.SimpleNamespace())

    def test_converts_library_segments(self):
        importer, calls = fake_module([item(0.0, 1.25, " こんにちは"), item(1.25, 1.0, "逆転は開始に寄せる"), item(2, 3, "  ")])
        result = FasterWhisperTranscriber("tiny", importer=importer).transcribe(Path("voice.wav"), "ja")
        self.assertEqual(result, [Segment(0, 1250, "こんにちは"), Segment(1250, 1250, "逆転は開始に寄せる")])
        self.assertEqual(calls["init"], ("tiny", "auto", "default"))
        self.assertEqual(calls["transcribe"], ("voice.wav", "ja"))

    def test_library_failure_is_wrapped_without_message(self):
        importer, _ = fake_module(error=RuntimeError("secret path C:/x"))
        with self.assertRaises(TranscribeError) as ctx:
            FasterWhisperTranscriber(importer=importer).transcribe(Path("a.wav"))
        self.assertIn("RuntimeError", str(ctx.exception))
        self.assertNotIn("secret", str(ctx.exception))

    def test_device_is_passed_and_runtime_error_suggests_cpu(self):
        importer, calls = fake_module([item(0, 1, "はい")])
        FasterWhisperTranscriber("large-v3-turbo", "cpu", importer=importer).transcribe(Path("a.wav"))
        self.assertEqual(calls["init"], ("large-v3-turbo", "cpu", "default"))
        # GPU（CUDA）のライブラリが無い環境の失敗は RuntimeError で来る。auto / cuda なら --device cpu を案内する
        for device, hinted in (("auto", True), ("cuda", True), ("cpu", False)):
            with self.subTest(device=device):
                importer, _ = fake_module(error=RuntimeError("CUDA failed"))
                with self.assertRaises(TranscribeError) as ctx:
                    FasterWhisperTranscriber(device=device, importer=importer).transcribe(Path("a.wav"))
                self.assertEqual("--device cpu" in str(ctx.exception), hinted)
        importer, _ = fake_module(error=ValueError("x"))
        with self.assertRaises(TranscribeError) as ctx:
            FasterWhisperTranscriber(importer=importer).transcribe(Path("a.wav"))
        self.assertNotIn("--device cpu", str(ctx.exception))

    def test_choices(self):
        self.assertIn("large-v3-turbo", MODEL_CHOICES)
        self.assertEqual(DEVICE_CHOICES, ("auto", "cpu", "cuda"))
        with self.assertRaises(ValueError):
            FasterWhisperTranscriber(device="gpu", importer=fake_module()[0])


class SegmentsJsonTest(unittest.TestCase):
    def test_round_trip(self):
        original = [Segment(0, 1250, "こんにちは"), Segment(3_600_500, 3_601_000, "1時間後")]
        text = segments_to_json(original, "ja")
        self.assertEqual(json.loads(text)["language"], "ja")
        self.assertEqual(parse_segments(text).segments, original)


if __name__ == "__main__":
    unittest.main()
