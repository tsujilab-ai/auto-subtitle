"""音声 → 文字起こし（segments）の差し替え口。

このリポは依存ライブラリを持たない。音声の文字起こしは Transcriber インターフェースの実装に任せ、
同梱するのは faster-whisper を使うアダプタだけ（faster-whisper が import できなければ導入手順を示して止まる）。
faster-whisper の導入は依存の追加になるので、利用者が判断して自分の環境に入れる（docs/decisions.md ADR-0003）。
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Protocol

from auto_subtitle.segments import Segment, seconds_to_ms
from auto_subtitle.textutil import clean_text

FASTER_WHISPER_MODULE = "faster_whisper"
DEFAULT_MODEL = "small"
# large-v3-turbo は faster-whisper のモデル名として通る想定（この環境に faster-whisper が無いため実物では未確認。ADR-0003）
MODEL_CHOICES = ("tiny", "base", "small", "medium", "large-v3", "large-v3-turbo")
DEFAULT_DEVICE = "auto"
DEVICE_CHOICES = ("auto", "cpu", "cuda")
CPU_HINT = "GPU（CUDA）のライブラリが無い・合わない環境ではこの失敗になることがあります。--device cpu を試してください"

INSTALL_GUIDE = """\
faster-whisper が見つかりません。音声からの文字起こしには faster-whisper が必要です（このリポには同梱していません）。

導入する場合（依存の追加になります。自分の環境で判断してください）:
  python -m pip install faster-whisper
  - 初回の文字起こしでモデルを Hugging Face からダウンロードします（small で数百 MB）
  - 音声の読み込みは faster-whisper 同梱の PyAV が行うので、ffmpeg の別途インストールは不要です

導入しない場合:
  whisper 互換の segments JSON（{"segments": [{"start": 秒, "end": 秒, "text": "..."}]}）を別の方法で用意し、
  python -m auto_subtitle build <segments.json> で字幕にできます。"""


class TranscriberUnavailable(Exception):
    """文字起こしエンジンが使えない（未導入など）。メッセージに導入手順を含む。"""


class TranscribeError(Exception):
    """文字起こしの実行に失敗した。"""


class Transcriber(Protocol):
    def transcribe(self, audio: Path, language: str | None = None) -> list[Segment]:
        """音声ファイルを文字起こしして、時刻順のセグメントを返す。"""
        ...


class FasterWhisperTranscriber:
    """faster-whisper（https://github.com/SYSTRAN/faster-whisper）のアダプタ。

    実物の faster-whisper ではまだ動かしていない（この開発環境に未導入）。テストは同じ形の偽モジュールで行う。
    使う API: WhisperModel(model_size, device=..., compute_type=...) と model.transcribe(path, language=...) が返す
    (segments, info)。segments は start / end / text を持つ要素の列。
    """

    def __init__(self, model_size: str = DEFAULT_MODEL, device: str = DEFAULT_DEVICE, compute_type: str = "default",
                 importer=importlib.import_module):
        if device not in DEVICE_CHOICES:
            raise ValueError(f"device は {' / '.join(DEVICE_CHOICES)} のどれかにしてください: {device!r}")
        try:
            module = importer(FASTER_WHISPER_MODULE)
        except ImportError:
            raise TranscriberUnavailable(INSTALL_GUIDE) from None
        except OSError as exc:  # 入ってはいるが、依存する DLL 等が読めない
            raise TranscriberUnavailable(f"faster_whisper を読み込めません（{type(exc).__name__}）。\n" + INSTALL_GUIDE) from None
        self._model_class = getattr(module, "WhisperModel", None)
        if self._model_class is None:
            raise TranscriberUnavailable("faster_whisper に WhisperModel が見つかりません（版の違いの可能性）。\n" + INSTALL_GUIDE)
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type

    def transcribe(self, audio: Path, language: str | None = None) -> list[Segment]:
        try:
            model = self._model_class(self.model_size, device=self.device, compute_type=self.compute_type)
            raw_segments, _info = model.transcribe(str(audio), language=language)
            out: list[Segment] = []
            for item in raw_segments:
                text = clean_text(str(getattr(item, "text", "")))
                if not text:
                    continue
                start = seconds_to_ms(float(item.start))
                end = max(start, seconds_to_ms(float(item.end)))
                out.append(Segment(start, end, text))
        except (TranscriberUnavailable, TranscribeError):
            raise
        except Exception as exc:  # 外部ライブラリの例外の型は版で変わる。型名だけを見せる
            message = f"faster-whisper での文字起こしに失敗しました（{type(exc).__name__}）"
            if isinstance(exc, RuntimeError) and self.device != "cpu":
                message += "。" + CPU_HINT
            raise TranscribeError(message) from None
        return out


def segments_to_json(segments: list[Segment], language: str | None = None) -> str:
    """whisper 互換の segments JSON（このリポの build がそのまま読める形）。"""
    data: dict = {"segments": [
        {"id": index, "start": s.start_ms / 1000, "end": s.end_ms / 1000, "text": s.text}
        for index, s in enumerate(segments)
    ]}
    if language:
        data["language"] = language
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
