"""`python -m auto_subtitle` の入口。

    python -m auto_subtitle build segments.json                          # SRT を標準出力へ
    python -m auto_subtitle build segments.json --format vtt --out movie.vtt
    python -m auto_subtitle build segments.json --script script.txt --out movie.srt --force
    python -m auto_subtitle transcribe voice.wav --out segments.json    # faster-whisper が入っているときだけ

終了コード: 0 = 問題なし ／ 1 = 読めない・書けない、または出力はしたが一部を飛ばした・台本寄せをしなかった（警告参照）
／ 2 = 使い方の誤り。
"""
from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable
from pathlib import Path

from auto_subtitle import describe
from auto_subtitle.align import DEFAULT_MIN_RATIO, MAX_SCRIPT_BYTES, AlignError, align_to_script
from auto_subtitle.segments import LoadError, Segment, load_segments, read_text_file
from auto_subtitle.shape import MAX_LINES_RANGE, MAX_WIDTH_RANGE, ShapeOptions, shape
from auto_subtitle.textutil import for_terminal
from auto_subtitle.transcribe import (
    DEFAULT_DEVICE,
    DEFAULT_MODEL,
    DEVICE_CHOICES,
    MODEL_CHOICES,
    FasterWhisperTranscriber,
    TranscribeError,
    Transcriber,
    TranscriberUnavailable,
    segments_to_json,
)
from auto_subtitle.writers import FORMATS, displayed_text, render

# 全角数字や他の文字体系の数字を通さない（\d は「１」「٣」も通す）
INT_RE = re.compile(r"[0-9]{1,4}")
SECONDS_RE = re.compile(r"[0-9]{1,2}(\.[0-9]{1,3})?")
RATIO_RE = re.compile(r"0(\.[0-9]{1,3})?|1(\.0{1,3})?")
LANGUAGE_RE = re.compile(r"[a-z]{2,3}")


class CliError(Exception):
    """利用者に理由を見せて終了コード 1 で止める。"""


def _int_in(low: int, high: int) -> Callable[[str], int]:
    def parse(value: str) -> int:
        if not INT_RE.fullmatch(value) or not low <= int(value) <= high:
            raise argparse.ArgumentTypeError(f"{low}〜{high} の半角整数で指定してください: {value!r}")
        return int(value)
    return parse


def _seconds(value: str) -> int:
    """秒（小数3桁まで）→ ミリ秒。"""
    if not SECONDS_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(f"半角の秒数（例 1.5）で指定してください: {value!r}")
    whole, _, frac = value.partition(".")
    return int(whole) * 1000 + int((frac + "000")[:3])


def _ratio(value: str) -> float:
    if not RATIO_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(f"0〜1 の半角小数で指定してください: {value!r}")
    return float(value)


def _language(value: str) -> str:
    if not LANGUAGE_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(f"言語コードは半角英小文字 2〜3 字で指定してください（例 ja）: {value!r}")
    return value


def _parser() -> argparse.ArgumentParser:
    defaults = ShapeOptions()
    parser = argparse.ArgumentParser(prog="python -m auto_subtitle", description=describe())
    sub = parser.add_subparsers(dest="command")

    build = sub.add_parser("build", help="文字起こし結果（segments JSON）を字幕ファイルにする")
    build.add_argument("segments", help="whisper 互換の segments JSON（UTF-8）")
    build.add_argument("--format", choices=FORMATS,
                       help="srt / vtt（省略時は --out の拡張子、それも無ければ srt）")
    build.add_argument("--out", help="書き出すファイル（省略時は標準出力）")
    build.add_argument("--force", action="store_true", help="--out が既にあれば上書きする")
    build.add_argument("--script", help="台本テキスト（UTF-8）。文字起こしの文面を台本に寄せる。# で始まる行は読まない")
    build.add_argument("--min-ratio", type=_ratio, default=DEFAULT_MIN_RATIO,
                       help=f"台本寄せをする一致率の下限（既定 {DEFAULT_MIN_RATIO}）")
    build.add_argument("--max-width", type=_int_in(*MAX_WIDTH_RANGE), default=defaults.max_width,
                       help=f"1行の表示幅（半角=1・全角=2。既定 {defaults.max_width} = 全角{defaults.max_width // 2}文字）")
    build.add_argument("--max-lines", type=_int_in(*MAX_LINES_RANGE), default=defaults.max_lines,
                       help=f"1キューの最大行数（既定 {defaults.max_lines}）")
    build.add_argument("--min-duration", type=_seconds, default=defaults.min_duration_ms,
                       help=f"最短表示時間（秒・既定 {defaults.min_duration_ms / 1000:g}）")
    build.add_argument("--max-duration", type=_seconds, default=defaults.max_duration_ms,
                       help=f"最長表示時間（秒・既定 {defaults.max_duration_ms / 1000:g}）")

    tr = sub.add_parser("transcribe", help="音声を文字起こしして segments JSON にする（faster-whisper が必要）")
    tr.add_argument("audio", help="音声・動画ファイル")
    tr.add_argument("--out", help="書き出す JSON（省略時は標準出力）")
    tr.add_argument("--force", action="store_true", help="--out が既にあれば上書きする")
    tr.add_argument("--model", choices=MODEL_CHOICES, default=DEFAULT_MODEL, help=f"モデルの大きさ（既定 {DEFAULT_MODEL}）")
    tr.add_argument("--device", choices=DEVICE_CHOICES, default=DEFAULT_DEVICE,
                    help=f"計算に使う装置（既定 {DEFAULT_DEVICE}。GPU で失敗するときは cpu）")
    tr.add_argument("--language", type=_language, help="言語コード（例 ja。省略時は自動判定）")
    return parser


def _err(message: str) -> None:
    print(for_terminal(message), file=sys.stderr)


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _check_out(out_arg: str | None, force: bool, inputs: list[Path]) -> Path | None:
    if not out_arg:
        return None
    out = Path(out_arg)
    if any(_same_file(out, path) for path in inputs):
        raise CliError(f"出力先が入力ファイルと同じです: {out}")
    if out.exists() and (not out.is_file() or not force):
        raise CliError(f"出力先が既にあります（ファイルの上書きは --force）: {out}")
    if not out.parent.is_dir():
        raise CliError(f"出力先のフォルダがありません: {out.parent}")
    return out


def _emit(text: str, out: Path | None) -> None:
    """字幕・JSON を書く。端末以外の標準出力（リダイレクト・パイプ）には --out と同じ UTF-8・LF のバイト列を書く。

    Windows の標準出力はリダイレクト先でも cp932・CRLF になり、WebVTT（UTF-8 必須）が壊れるため。
    """
    try:
        if out is not None:
            out.write_bytes(text.encode("utf-8"))
            return
        buffer = getattr(sys.stdout, "buffer", None)  # テストの StringIO 等には無い
        if buffer is not None and not sys.stdout.isatty():
            sys.stdout.flush()
            buffer.write(text.encode("utf-8"))
            buffer.flush()
        else:
            sys.stdout.write(for_terminal(text))
            sys.stdout.flush()
    except OSError as exc:
        raise CliError(f"書き出せません（{type(exc).__name__}）: {out or '標準出力'}") from None


def _format(args: argparse.Namespace) -> str:
    if args.format:
        return args.format
    suffix = Path(args.out).suffix.lower().lstrip(".") if args.out else ""
    return suffix if suffix in FORMATS else "srt"


def _run_build(args: argparse.Namespace, options: ShapeOptions) -> int:
    source = Path(args.segments)
    script_path = Path(args.script) if args.script else None
    out = _check_out(args.out, args.force, [source] + ([script_path] if script_path else []))
    loaded = load_segments(source)
    problems = list(loaded.warnings)
    segments: list[Segment] = loaded.segments
    if script_path is not None:
        script = read_text_file(script_path, "台本", MAX_SCRIPT_BYTES)
        aligned = align_to_script(segments, script, args.min_ratio)
        problems.extend(aligned.warnings)
        segments = aligned.segments
        if aligned.applied:
            _err(f"台本寄せ: 一致率 {aligned.ratio:.0%}・置き換え {aligned.replaced} 件"
                 f"・台本に対応が無く文字起こしのまま残した {aligned.kept} 件"
                 f"・セグメントの中に残したアドリブ {aligned.adlib_chars} 字"
                 f"・使わなかった台本 {aligned.unused_script_chars} 字（撮っていない・順序が違う等）")
    if not segments:
        _show_warnings(problems)  # 全部を飛ばしたときこそ理由が要る
        raise CliError("字幕にする文字がありません（セグメントが無いか、すべて空・不正でした）")
    fmt = _format(args)
    report = shape([Segment(s.start_ms, s.end_ms, displayed_text(s.text, fmt)) for s in segments], options)
    _emit(render(report.cues, fmt), out)
    _show_warnings(problems)
    _err(f"{len(report.cues)} キュー（{fmt}）・入力 {len(segments)} 件・空で飛ばした {loaded.empty_count} 件"
         f"・重なり解消 {report.overlaps_fixed}・延長 {report.extended}・短縮 {report.clamped}"
         + (f" → {out}" if out else ""))
    return 1 if problems else 0


def _show_warnings(problems: list[str]) -> None:
    for warning in problems:
        _err(f"警告: {warning}")


def _run_transcribe(args: argparse.Namespace, factory: Callable[[str, str], Transcriber]) -> int:
    audio = Path(args.audio)
    transcriber = factory(args.model, args.device)
    if not audio.is_file():
        raise CliError(f"音声ファイルがありません: {audio}")
    out = _check_out(args.out, args.force, [audio])
    segments = transcriber.transcribe(audio, args.language)
    _emit(segments_to_json(segments, args.language), out)
    _err(f"{len(segments)} セグメント" + (f" → {out}" if out else ""))
    return 0


def _tolerate_unencodable_output() -> None:
    """出力先の文字コードで表せない文字を「?」にする。

    Windows でリダイレクト・パイプすると標準出力は cp932・errors=strict になり、絵文字等だけで
    UnicodeEncodeError で落ちる（主に標準エラー。字幕・JSON の本体は _emit が UTF-8 のバイト列で書く）。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)  # テストの StringIO 等には無い
        if callable(reconfigure):
            reconfigure(errors="replace")


def main(argv: list[str] | None = None, *,
         transcriber_factory: Callable[[str, str], Transcriber] = FasterWhisperTranscriber) -> int:
    _tolerate_unencodable_output()
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            try:
                options = ShapeOptions(args.max_width, args.max_lines, args.min_duration, args.max_duration)
            except ValueError as exc:
                parser.error(str(exc))
            return _run_build(args, options)
        if args.command == "transcribe":
            return _run_transcribe(args, transcriber_factory)
    except TranscriberUnavailable as exc:
        _err(str(exc))
        return 1
    except (CliError, LoadError, AlignError, TranscribeError) as exc:
        _err(f"エラー: {exc}")
        return 1
    print(describe())
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
