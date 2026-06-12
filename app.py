from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
import sys
import traceback
from fractions import Fraction
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


APP_NAME = "LocalMux"
APP_AUTHOR = "Shridhuu"
APP_AUTHOR_GITHUB = "https://github.com/Shridhuu"
HOST = "localhost"
PORT = 8080
FFPROBE_TIMEOUT_SECONDS = 30
FFMPEG_TIMEOUT_SECONDS = 3600
SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".flv", ".m4v"}
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".vtt", ".sub"}
FONT_EXTENSIONS = {".ttf", ".otf", ".ttc"}
METADATA_FIELDS = (
    "title",
    "artist",
    "album",
    "genre",
    "date",
    "comment",
    "description",
    "encoder",
    "copyright",
)
MISSING = "—"
MISSING = "--"


def esc(value: Any) -> str:
    """Escape all values before inserting them into HTML."""
    if value is None or value == "":
        return MISSING
    return html.escape(str(value), quote=True)


def first_or_missing(*values: Any) -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return None


def parse_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def format_duration(value: Any) -> str:
    seconds_float = parse_float(value)
    if seconds_float is None:
        return MISSING

    seconds = int(round(seconds_float))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def format_size(value: Any) -> str:
    try:
        size = float(value)
    except (TypeError, ValueError):
        return MISSING

    units = ("B", "KB", "MB", "GB", "TB")
    unit_index = 0
    while size >= 1024 and unit_index < len(units) - 1:
        size /= 1024
        unit_index += 1

    if unit_index == 0:
        return f"{int(size)} {units[unit_index]}"
    return f"{size:.2f} {units[unit_index]}"


def format_bitrate(value: Any) -> str:
    try:
        bitrate = float(value)
    except (TypeError, ValueError):
        return MISSING

    if bitrate >= 1_000_000:
        return f"{bitrate / 1_000_000:.2f} Mbps"
    if bitrate >= 1_000:
        return f"{bitrate / 1_000:.0f} Kbps"
    return f"{int(bitrate)} bps"


def format_frame_rate(value: Any) -> str:
    if not value or value == "0/0":
        return MISSING

    try:
        rate = float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError):
        return esc(value)

    if rate == 0:
        return MISSING
    formatted = f"{rate:.3f}".rstrip("0").rstrip(".")
    return f"{formatted} fps"


def value_for(field: str, value: Any) -> str:
    if field in {"duration"}:
        return format_duration(value)
    if field in {"size"}:
        return format_size(value)
    if field in {"bit_rate", "bitrate"}:
        return format_bitrate(value)
    if field in {"r_frame_rate", "avg_frame_rate", "frame_rate"}:
        return format_frame_rate(value)
    return esc(value)


def read_json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0") or 0)
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    return json.loads(raw.decode("utf-8"))


def ffprobe_path() -> str | None:
    return shutil.which("ffprobe")


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def validate_video_path(raw_path: Any) -> Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("Enter a video file path first.")

    path = Path(raw_path.strip()).expanduser()
    if not path.exists():
        raise ValueError("File does not exist.")
    if not path.is_file():
        raise ValueError("Path must point to a file.")
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise ValueError(f"Unsupported video format. Supported: {allowed}")
    return path.resolve()


def run_ffprobe(video_path: Path) -> dict[str, Any]:
    probe = ffprobe_path()
    if not probe:
        raise RuntimeError("ffprobe is not installed or is not available on PATH.")

    command = [
        probe,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        "-show_chapters",
        "-show_programs",
        str(video_path),
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=FFPROBE_TIMEOUT_SECONDS,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ffprobe timed out while analyzing this file.") from exc

    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or "ffprobe failed."
        raise RuntimeError(message)

    try:
        return json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("ffprobe returned invalid JSON.") from exc


def require_ffmpeg() -> str:
    binary = ffmpeg_path()
    if not binary:
        raise RuntimeError("ffmpeg is not installed or is not available on PATH.")
    return binary


def validate_local_file(raw_path: Any, allowed_extensions: set[str] | None = None, label: str = "File") -> Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError(f"{label} path is required.")
    path = Path(raw_path.strip()).expanduser()
    if not path.exists():
        raise ValueError(f"{label} does not exist.")
    if not path.is_file():
        raise ValueError(f"{label} must point to a file.")
    if allowed_extensions and path.suffix.lower() not in allowed_extensions:
        allowed = ", ".join(sorted(allowed_extensions))
        raise ValueError(f"{label} must be one of: {allowed}")
    return path.resolve()


def safe_output_path(input_path: Path, requested_path: Any = None, suffix: str = "_edited") -> Path:
    if isinstance(requested_path, (str, os.PathLike)) and str(requested_path).strip():
        candidate = Path(str(requested_path).strip()).expanduser()
        if not candidate.is_absolute():
            candidate = input_path.parent / candidate
    else:
        candidate = input_path.with_name(f"{input_path.stem}{suffix}{input_path.suffix}")

    candidate = candidate.resolve()
    if candidate == input_path.resolve():
        candidate = input_path.with_name(f"{input_path.stem}{suffix}{input_path.suffix}").resolve()

    candidate.parent.mkdir(parents=True, exist_ok=True)
    base = candidate.with_suffix("")
    ext = candidate.suffix
    counter = 1
    while candidate.exists():
        candidate = Path(f"{base}_{counter}{ext}").resolve()
        counter += 1
    return candidate


def quote_command_part(part: str) -> str:
    if not part:
        return '""'
    if any(char.isspace() for char in part) or any(char in part for char in '"&()[]{};'):
        return '"' + part.replace('"', r'\"') + '"'
    return part


def command_to_text(command: list[str]) -> str:
    return " ".join(quote_command_part(str(part)) for part in command)


def build_metadata_args(payload: dict[str, Any]) -> list[str]:
    args: list[str] = []
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    for key in METADATA_FIELDS:
        if key in metadata:
            args.extend(["-metadata", f"{key}={metadata.get(key, '')}"])

    custom = payload.get("customMetadata") if isinstance(payload.get("customMetadata"), list) else []
    for item in custom:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key", "")).strip()
        value = str(item.get("value", ""))
        if key:
            args.extend(["-metadata", f"{key}={value}"])
    return args


def stream_list_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    streams = payload.get("streams")
    return streams if isinstance(streams, list) else []


def build_stream_mapping_args(streams: list[dict[str, Any]]) -> tuple[list[str], list[dict[str, Any]]]:
    if not streams or all(stream.get("copy", True) for stream in streams):
        return ["-map", "0"], streams

    args: list[str] = []
    kept: list[dict[str, Any]] = []
    for stream in streams:
        if not stream.get("copy", True):
            continue
        try:
            index = int(stream.get("index"))
        except (TypeError, ValueError):
            continue
        args.extend(["-map", f"0:{index}"])
        kept.append(stream)
    if not kept:
        raise ValueError("At least one stream must be copied.")
    return args, kept


def build_stream_metadata_args(kept_streams: list[dict[str, Any]]) -> list[str]:
    args: list[str] = []
    for output_index, stream in enumerate(kept_streams):
        title = str(stream.get("title", "")).strip()
        language = str(stream.get("language", "")).strip()
        handler = str(stream.get("handler", "")).strip()
        if title:
            args.extend([f"-metadata:s:{output_index}", f"title={title}"])
        if language:
            args.extend([f"-metadata:s:{output_index}", f"language={language}"])
        if handler:
            args.extend([f"-metadata:s:{output_index}", f"handler_name={handler}"])

        dispositions = []
        if stream.get("dispositionChanged"):
            if stream.get("default"):
                dispositions.append("default")
            if stream.get("forced"):
                dispositions.append("forced")
            args.extend([f"-disposition:{output_index}", "+".join(dispositions) if dispositions else "0"])
    return args


def parse_time_to_ms(value: Any) -> int:
    text = str(value or "").strip()
    if not text:
        return 0
    if ":" not in text:
        return int(float(text) * 1000)
    parts = text.split(":")
    if len(parts) == 2:
        hours = 0
        minutes, seconds = parts
    elif len(parts) == 3:
        hours, minutes, seconds = parts
    else:
        raise ValueError(f"Invalid chapter time: {text}")
    return int((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000)


def ffmetadata_escape(value: Any) -> str:
    text = str(value or "")
    return (
        text.replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\n", " ")
    )


def build_chapter_file(chapters: list[dict[str, Any]], output_path: Path) -> Path:
    chapter_path = safe_output_path(output_path, output_path.with_name(f".{output_path.stem}_chapters.ffmetadata"), "")
    lines = [";FFMETADATA1"]
    for idx, chapter in enumerate(chapters):
        start_ms = parse_time_to_ms(chapter.get("start"))
        end_ms = parse_time_to_ms(chapter.get("end"))
        if end_ms <= start_ms:
            end_ms = start_ms + 1000
        title = ffmetadata_escape(chapter.get("title") or f"Chapter {idx + 1}")
        lines.extend(["", "[CHAPTER]", "TIMEBASE=1/1000", f"START={start_ms}", f"END={end_ms}", f"title={title}"])
    chapter_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return chapter_path


def normalized_chapters(payload: dict[str, Any]) -> list[dict[str, Any]]:
    chapters = payload.get("chapters")
    return chapters if isinstance(chapters, list) else []


def container_warning(input_path: Path, mode: str) -> str:
    suffix = input_path.suffix.lower()
    if suffix == ".mkv":
        return "MKV is best for subtitles, fonts, attachments, chapters, and lossless remux editing."
    if suffix in {".mp4", ".m4v", ".mov"}:
        return "MP4/MOV has limited subtitle support and no normal embedded font attachments; MKV is recommended for advanced subtitle/font edits."
    if suffix == ".webm":
        return "WebM has limited codec and container support; preview command carefully before export."
    if suffix == ".avi":
        return "AVI is old and limited for metadata, subtitles, and chapters; MKV output is recommended."
    if mode == "burnin":
        return "Burn-in mode re-encodes video. This is not lossless."
    return "Lossless remux mode preserves streams, metadata, chapters, and attachments by default."


def add_input_files(command: list[str], paths: list[Path]) -> None:
    for path in paths:
        command.extend(["-i", str(path)])


def build_ffmpeg_command(payload: dict[str, Any], for_save: bool = False) -> tuple[list[str], Path, str, list[Path]]:
    binary = require_ffmpeg()
    input_path = validate_video_path(payload.get("path"))
    mode = str(payload.get("mode") or "remux")
    output_path = safe_output_path(input_path, payload.get("outputPath"))
    cleanup: list[Path] = []

    streams = stream_list_from_payload(payload)
    map_args, kept_streams = build_stream_mapping_args(streams)
    subtitle_paths = [
        validate_local_file(item.get("path"), SUBTITLE_EXTENSIONS, "Subtitle")
        for item in payload.get("subtitlesToAdd", [])
        if isinstance(item, dict) and str(item.get("path", "")).strip()
    ]
    font_paths = [
        validate_local_file(item.get("path"), FONT_EXTENSIONS, "Font")
        for item in payload.get("fontsToAdd", [])
        if isinstance(item, dict) and str(item.get("path", "")).strip()
    ]

    command = [binary, "-hide_banner", "-n", "-i", str(input_path)]
    add_input_files(command, subtitle_paths)

    chapter_input_index: int | None = None
    if payload.get("chaptersEdited"):
        chapter_path = build_chapter_file(normalized_chapters(payload), output_path)
        cleanup.append(chapter_path)
        chapter_input_index = 1 + len(subtitle_paths)
        command.extend(["-i", str(chapter_path)])

    command.extend(map_args)
    for offset, _subtitle in enumerate(subtitle_paths):
        command.extend(["-map", f"{1 + offset}:0"])

    command.extend(["-map_metadata", "0"])
    if chapter_input_index is None:
        command.extend(["-map_chapters", "0"])
    else:
        command.extend(["-map_chapters", str(chapter_input_index)])

    command.extend(["-c", "copy"])
    command.extend(build_metadata_args(payload))
    command.extend(build_stream_metadata_args(kept_streams))

    output_stream_count = len(kept_streams) if kept_streams else len(streams)
    for offset, subtitle in enumerate(payload.get("subtitlesToAdd", [])):
        if not isinstance(subtitle, dict) or not str(subtitle.get("path", "")).strip():
            continue
        out_index = output_stream_count + offset
        language = str(subtitle.get("language") or "eng").strip()
        title = str(subtitle.get("title") or Path(str(subtitle.get("path"))).stem).strip()
        command.extend([f"-metadata:s:{out_index}", f"language={language}"])
        command.extend([f"-metadata:s:{out_index}", f"title={title}"])
        command.extend([f"-disposition:{out_index}", "default" if subtitle.get("default") else "0"])

    for attach_index, font_path in enumerate(font_paths):
        mime = "application/vnd.ms-opentype" if font_path.suffix.lower() == ".otf" else "application/x-truetype-font"
        command.extend(["-attach", str(font_path)])
        command.extend([f"-metadata:s:t:{attach_index}", f"mimetype={mime}"])
        command.extend([f"-metadata:s:t:{attach_index}", f"filename={font_path.name}"])

    if mode == "burnin":
        subtitle_filter = validate_local_file(payload.get("burnSubtitlePath"), SUBTITLE_EXTENSIONS, "Burn-in subtitle")
        crf = str(payload.get("crf") or "18").strip()
        preset = str(payload.get("preset") or "medium").strip()
        command = [
            binary,
            "-hide_banner",
            "-n",
            "-i",
            str(input_path),
            "-vf",
            f"subtitles={str(subtitle_filter).replace('\\', '/')}",
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-map_metadata",
            "0",
            "-map_chapters",
            "0",
            "-c:v",
            "libx264",
            "-crf",
            crf,
            "-preset",
            preset,
            "-c:a",
            "copy",
            "-sn",
        ]
        command.extend(build_metadata_args(payload))

    command.append(str(output_path))
    explanation = container_warning(input_path, mode)
    if mode == "remux":
        explanation += " Command uses lossless copy mode and never overwrites the original."
    elif mode == "soft":
        explanation += " Command keeps video/audio copied and adds soft subtitle/font inputs where selected."
    elif mode == "burnin":
        explanation += " Command burns subtitles into pixels and re-encodes video."
    return command, output_path, explanation, cleanup


def run_ffmpeg(command: list[str]) -> dict[str, Any]:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=FFMPEG_TIMEOUT_SECONDS,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ffmpeg timed out while exporting this file.") from exc

    return {
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "ok": result.returncode == 0,
    }


def subtitle_extension(codec_name: str | None) -> str:
    codec = (codec_name or "").lower()
    if codec in {"ass", "ssa"}:
        return ".ass"
    if codec in {"subrip", "srt"}:
        return ".srt"
    if codec in {"webvtt"}:
        return ".vtt"
    return ".sub"


def build_extract_subtitle_command(payload: dict[str, Any]) -> tuple[list[str], Path]:
    binary = require_ffmpeg()
    input_path = validate_video_path(payload.get("path"))
    stream_index = int(payload.get("streamIndex"))
    codec_name = str(payload.get("codecName") or "")
    output_path = safe_output_path(input_path, payload.get("outputPath") or input_path.with_name(f"{input_path.stem}_sub_{stream_index}{subtitle_extension(codec_name)}"), "")
    return [binary, "-hide_banner", "-n", "-i", str(input_path), "-map", f"0:{stream_index}", "-c", "copy", str(output_path)], output_path


def export_chapters_to_json(input_path: Path, chapters: list[dict[str, Any]]) -> Path:
    output_path = safe_output_path(input_path, input_path.with_name(f"{input_path.stem}_chapters.json"), "")
    output_path.write_text(json.dumps(chapters, indent=2), encoding="utf-8")
    return output_path


def parse_ass_styles(text: str) -> dict[str, Any]:
    lines = text.splitlines()
    in_styles = False
    fields: list[str] = []
    styles: list[dict[str, str]] = []
    for line in lines:
        stripped = line.strip()
        if stripped.lower() == "[v4+ styles]" or stripped.lower() == "[v4 styles]":
            in_styles = True
            continue
        if in_styles and stripped.startswith("[") and stripped.endswith("]"):
            break
        if not in_styles:
            continue
        if stripped.lower().startswith("format:"):
            fields = [part.strip() for part in stripped.split(":", 1)[1].split(",")]
        elif stripped.lower().startswith("style:") and fields:
            values = [part.strip() for part in stripped.split(":", 1)[1].split(",", len(fields) - 1)]
            styles.append(dict(zip(fields, values)))
    return {"fields": fields, "styles": styles}


def update_ass_style(text: str, style_name: str, updates: dict[str, Any]) -> str:
    lines = text.splitlines()
    in_styles = False
    fields: list[str] = []
    updated_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.lower() == "[v4+ styles]" or stripped.lower() == "[v4 styles]":
            in_styles = True
            updated_lines.append(line)
            continue
        if in_styles and stripped.startswith("[") and stripped.endswith("]"):
            in_styles = False
        if in_styles and stripped.lower().startswith("format:"):
            fields = [part.strip() for part in stripped.split(":", 1)[1].split(",")]
            updated_lines.append(line)
            continue
        if in_styles and stripped.lower().startswith("style:") and fields:
            values = [part.strip() for part in stripped.split(":", 1)[1].split(",", len(fields) - 1)]
            style = dict(zip(fields, values))
            if style.get("Name") == style_name:
                for key, value in updates.items():
                    if key in style:
                        style[key] = str(value)
                values = [style.get(field, "") for field in fields]
                updated_lines.append("Style: " + ",".join(values))
                continue
        updated_lines.append(line)
    return "\n".join(updated_lines) + "\n"


def srt_time_to_ass(value: str) -> str:
    return value.strip().replace(",", ".")[:-1]


def convert_srt_to_ass_text(srt_text: str, style: dict[str, Any]) -> str:
    style_values = {
        "Name": "Default",
        "Fontname": style.get("Fontname") or "Arial",
        "Fontsize": style.get("Fontsize") or "42",
        "PrimaryColour": style.get("PrimaryColour") or "&H00FFFFFF",
        "SecondaryColour": style.get("SecondaryColour") or "&H000000FF",
        "OutlineColour": style.get("OutlineColour") or "&H00000000",
        "BackColour": style.get("BackColour") or "&H64000000",
        "Bold": "-1" if style.get("Bold") else "0",
        "Italic": "-1" if style.get("Italic") else "0",
        "Underline": "-1" if style.get("Underline") else "0",
        "StrikeOut": "0",
        "ScaleX": "100",
        "ScaleY": "100",
        "Spacing": "0",
        "Angle": "0",
        "BorderStyle": style.get("BorderStyle") or "1",
        "Outline": style.get("Outline") or "2",
        "Shadow": style.get("Shadow") or "0",
        "Alignment": style.get("Alignment") or "2",
        "MarginL": style.get("MarginL") or "20",
        "MarginR": style.get("MarginR") or "20",
        "MarginV": style.get("MarginV") or "40",
        "Encoding": "1",
    }
    fields = list(style_values)
    events = []
    for block in srt_text.replace("\r\n", "\n").strip().split("\n\n"):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if len(lines) < 2 or "-->" not in lines[1]:
            continue
        start, end = [part.strip() for part in lines[1].split("-->", 1)]
        text = r"\N".join(lines[2:]).replace(",", r"\,")
        events.append(f"Dialogue: 0,{srt_time_to_ass(start)},{srt_time_to_ass(end)},Default,,0,0,0,,{text}")
    return (
        "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\n"
        f"Format: {','.join(fields)}\n"
        f"Style: {','.join(style_values[field] for field in fields)}\n\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
        + "\n".join(events)
        + "\n"
    )


def row(label: str, value: Any, field: str | None = None) -> str:
    rendered = value_for(field or "", value)
    return f"<tr><th>{esc(label)}</th><td>{rendered}</td></tr>"


def card(title: str, body: str, classes: str = "") -> str:
    class_attr = f"card {classes}".strip()
    return f'<section class="{class_attr}"><h2>{esc(title)}</h2>{body}</section>'


def table(rows: list[tuple[str, Any, str | None]]) -> str:
    body = "".join(row(label, value, field) for label, value, field in rows)
    return f'<div class="table-wrap"><table>{body}</table></div>'


def tag_table(tags: dict[str, Any] | None) -> str:
    if not tags:
        return '<p class="muted">No metadata tags found.</p>'
    rows = [(str(key), value, None) for key, value in sorted(tags.items(), key=lambda item: item[0].lower())]
    return table(rows)


def stream_header(stream: dict[str, Any], index: int) -> str:
    title = first_or_missing(stream.get("codec_long_name"), stream.get("codec_name"), f"Stream {index}")
    language = (stream.get("tags") or {}).get("language")
    suffix = f'<span class="chip">#{esc(index)}</span>'
    if language:
        suffix += f'<span class="chip">{esc(language)}</span>'
    return f'<div class="stream-title"><h3>{esc(title)}</h3><div>{suffix}</div></div>'


def stream_block(stream: dict[str, Any], index: int, rows: list[tuple[str, Any, str | None]]) -> str:
    return f'<article class="stream">{stream_header(stream, index)}{table(rows)}</article>'


def chapter_block(chapter: dict[str, Any], index: int) -> str:
    tags = chapter.get("tags") or {}
    title = first_or_missing(tags.get("title"), f"Chapter {index + 1}")
    rows = [
        ("ID", chapter.get("id"), None),
        ("Title", title, None),
        ("Start", chapter.get("start_time"), "duration"),
        ("End", chapter.get("end_time"), "duration"),
        ("Time base", chapter.get("time_base"), None),
    ]
    return f'<article class="stream">{stream_header({"codec_long_name": title}, index)}{table(rows)}</article>'


def build_results_html(video_path: Path, data: dict[str, Any]) -> str:
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    chapters = data.get("chapters") or []
    programs = data.get("programs") or []

    video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    subtitle_streams = [stream for stream in streams if stream.get("codec_type") == "subtitle"]

    first_video = video_streams[0] if video_streams else {}
    first_audio = audio_streams[0] if audio_streams else {}
    resolution = None
    if first_video.get("width") and first_video.get("height"):
        resolution = f'{first_video.get("width")} x {first_video.get("height")}'

    overview = table(
        [
            ("File name", video_path.name, None),
            ("Full path", str(video_path), None),
            ("Format", first_or_missing(fmt.get("format_long_name"), fmt.get("format_name")), None),
            ("Duration", fmt.get("duration"), "duration"),
            ("File size", first_or_missing(fmt.get("size"), video_path.stat().st_size), "size"),
            ("Overall bitrate", fmt.get("bit_rate"), "bit_rate"),
            ("Resolution", resolution, None),
            ("Video codec", first_video.get("codec_name"), None),
            ("Audio codec", first_audio.get("codec_name"), None),
            ("Frame rate", first_or_missing(first_video.get("avg_frame_rate"), first_video.get("r_frame_rate")), "frame_rate"),
            ("Number of streams", len(streams), None),
        ]
    )

    container = table(
        [
            ("Format name", fmt.get("format_name"), None),
            ("Format long name", fmt.get("format_long_name"), None),
            ("Duration", fmt.get("duration"), "duration"),
            ("Size", first_or_missing(fmt.get("size"), video_path.stat().st_size), "size"),
            ("Bitrate", fmt.get("bit_rate"), "bit_rate"),
            ("Probe score", fmt.get("probe_score"), None),
            ("Number of streams", fmt.get("nb_streams"), None),
            ("Number of programs", len(programs), None),
        ]
    )
    container += '<h3 class="subhead">Container Metadata</h3>' + tag_table(fmt.get("tags"))

    video_html = ""
    for index, stream in enumerate(video_streams):
        display_aspect = first_or_missing(stream.get("display_aspect_ratio"), stream.get("sample_aspect_ratio"))
        video_html += stream_block(
            stream,
            stream.get("index", index),
            [
                ("Codec name", stream.get("codec_name"), None),
                ("Codec long name", stream.get("codec_long_name"), None),
                ("Profile", stream.get("profile"), None),
                ("Width", stream.get("width"), None),
                ("Height", stream.get("height"), None),
                ("Aspect ratio", display_aspect, None),
                ("Pixel format", stream.get("pix_fmt"), None),
                ("Color range", stream.get("color_range"), None),
                ("Color space", stream.get("color_space"), None),
                ("Color transfer", stream.get("color_transfer"), None),
                ("Color primaries", stream.get("color_primaries"), None),
                ("Frame rate", stream.get("r_frame_rate"), "r_frame_rate"),
                ("Average frame rate", stream.get("avg_frame_rate"), "avg_frame_rate"),
                ("Bitrate", stream.get("bit_rate"), "bit_rate"),
                ("Duration", stream.get("duration"), "duration"),
                ("Time base", stream.get("time_base"), None),
                ("Number of frames", stream.get("nb_frames"), None),
            ],
        )
    if not video_html:
        video_html = '<p class="muted">No video streams found.</p>'

    audio_html = ""
    for index, stream in enumerate(audio_streams):
        tags = stream.get("tags") or {}
        audio_html += stream_block(
            stream,
            stream.get("index", index),
            [
                ("Codec name", stream.get("codec_name"), None),
                ("Codec long name", stream.get("codec_long_name"), None),
                ("Sample rate", stream.get("sample_rate"), None),
                ("Channels", stream.get("channels"), None),
                ("Channel layout", stream.get("channel_layout"), None),
                ("Sample format", stream.get("sample_fmt"), None),
                ("Bitrate", stream.get("bit_rate"), "bit_rate"),
                ("Duration", stream.get("duration"), "duration"),
                ("Language", tags.get("language"), None),
            ],
        )
    if not audio_html:
        audio_html = '<p class="muted">No audio streams found.</p>'

    subtitle_html = ""
    for index, stream in enumerate(subtitle_streams):
        tags = stream.get("tags") or {}
        disposition = stream.get("disposition") or {}
        subtitle_html += stream_block(
            stream,
            stream.get("index", index),
            [
                ("Codec name", stream.get("codec_name"), None),
                ("Codec long name", stream.get("codec_long_name"), None),
                ("Language", tags.get("language"), None),
                ("Title", tags.get("title"), None),
                ("Default", disposition.get("default"), None),
                ("Forced", disposition.get("forced"), None),
                ("Duration", stream.get("duration"), "duration"),
                ("Time base", stream.get("time_base"), None),
            ],
        )

    metadata_tags = []
    for stream in streams:
        tags = stream.get("tags") or {}
        if tags:
            label = f'{stream.get("codec_type", "stream")} stream #{stream.get("index", "")}'
            metadata_tags.append(f'<h3 class="subhead">{esc(label)}</h3>{tag_table(tags)}')
    metadata_body = tag_table(fmt.get("tags")) + "".join(metadata_tags)

    chapters_html = "".join(chapter_block(chapter, index) for index, chapter in enumerate(chapters))
    if not chapters_html:
        chapters_html = '<p class="muted">No chapters found.</p>'

    raw_json = esc(json.dumps(data, indent=2, ensure_ascii=False))
    raw_body = f"""
        <details>
            <summary>Show raw ffprobe JSON</summary>
            <pre>{raw_json}</pre>
        </details>
    """

    sections = [
        card("Quick Overview", overview, "overview-card"),
        card("Container Info", container),
        card("Video Stream Info", video_html),
        card("Audio Stream Info", audio_html),
    ]
    if subtitle_streams:
        sections.append(card("Subtitle Info", subtitle_html))
    sections.extend(
        [
            card("Metadata Tags", metadata_body),
            card("Chapters", chapters_html),
            card("Raw JSON", raw_body),
        ]
    )
    return "".join(sections)


def input_field(name: str, label: str, value: Any = "", extra: str = "") -> str:
    return (
        f'<label>{esc(label)}'
        f'<input type="text" name="{esc(name)}" value="{esc(value or "")}" {extra}></label>'
    )


def checkbox_field(name: str, label: str, checked: bool = False) -> str:
    attr = " checked" if checked else ""
    return f'<label class="check"><input type="checkbox" name="{esc(name)}"{attr}> {esc(label)}</label>'


def build_editor_html(video_path: Path, data: dict[str, Any]) -> str:
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    chapters = data.get("chapters") or []
    tags = fmt.get("tags") or {}
    suffix = video_path.suffix.lower()
    default_output = video_path.with_name(f"{video_path.stem}_edited{video_path.suffix}")

    metadata_inputs = "".join(
        input_field(field, field.replace("_", " ").title(), tags.get(field, ""))
        for field in METADATA_FIELDS
    )

    stream_cards = []
    subtitle_cards = []
    attachment_cards = []
    for stream in streams:
        index = stream.get("index")
        codec_type = stream.get("codec_type") or "stream"
        codec_name = stream.get("codec_name") or ""
        stream_tags = stream.get("tags") or {}
        disposition = stream.get("disposition") or {}
        language = stream_tags.get("language", "")
        title = first_or_missing(stream_tags.get("title"), stream_tags.get("handler_name"), "")
        card_html = f"""
            <article class="edit-stream" data-stream-index="{esc(index)}" data-stream-type="{esc(codec_type)}" data-codec="{esc(codec_name)}" data-default="{esc(1 if disposition.get("default") else 0)}" data-forced="{esc(1 if disposition.get("forced") else 0)}">
                <div class="edit-stream-head">
                    <strong>#{esc(index)} {esc(codec_type)}</strong>
                    <span class="chip">{esc(codec_name)}</span>
                </div>
                <div class="editor-grid compact">
                    {input_field("language", "Language", language)}
                    {input_field("title", "Track title", title)}
                    {input_field("handler", "Handler/name", stream_tags.get("handler_name", ""))}
                </div>
                <div class="toggle-row">
                    {checkbox_field("copy", "Copy to output", True)}
                    {checkbox_field("default", "Default", bool(disposition.get("default")))}
                    {checkbox_field("forced", "Forced", bool(disposition.get("forced")))}
                </div>
                <p class="hint">Codec: {esc(stream.get("codec_long_name") or codec_name)}. Existing streams are preserved unless Copy is turned off.</p>
            </article>
        """
        if codec_type == "subtitle":
            subtitle_cards.append(card_html)
        elif codec_type == "attachment":
            attachment_cards.append(card_html)
        stream_cards.append(card_html)

    chapter_rows = []
    for idx, chapter in enumerate(chapters):
        chapter_tags = chapter.get("tags") or {}
        chapter_rows.append(
            f"""
            <tr class="chapter-row">
                <td><input type="text" name="title" value="{esc(chapter_tags.get("title") or f"Chapter {idx + 1}")}"></td>
                <td><input type="text" name="start" value="{esc(format_duration(chapter.get("start_time")))}"></td>
                <td><input type="text" name="end" value="{esc(format_duration(chapter.get("end_time")))}"></td>
                <td><button type="button" class="secondary mini remove-row">Remove</button></td>
            </tr>
            """
        )

    chapter_body = "".join(chapter_rows) or """
        <tr class="chapter-row">
            <td><input type="text" name="title" value="Chapter 1"></td>
            <td><input type="text" name="start" value="00:00:00"></td>
            <td><input type="text" name="end" value="00:01:00"></td>
            <td><button type="button" class="secondary mini remove-row">Remove</button></td>
        </tr>
    """

    subtitle_note = "SRT stores text timing, not font styling. Convert SRT to ASS or use burn-in mode for visible styling."
    if suffix in {".mp4", ".m4v", ".mov"}:
        subtitle_note += " MP4/MOV subtitle support is limited; MKV is safer for advanced subtitle edits."

    return f"""
    <section class="editor-shell" data-video-path="{esc(str(video_path))}">
        <div class="editor-top">
            <div>
                <p class="eyebrow">Safe local editor</p>
                <h2>Editor Workspace</h2>
                <p class="subtitle small">{esc(container_warning(video_path, "remux"))}</p>
            </div>
            <span class="chip">Preserve by default</span>
        </div>

        <nav class="tabs" aria-label="Editor tabs">
            <button type="button" class="tab active" data-tab="overview">Overview</button>
            <button type="button" class="tab" data-tab="metadata">Metadata</button>
            <button type="button" class="tab" data-tab="streams">Streams</button>
            <button type="button" class="tab" data-tab="subtitles">Subtitles</button>
            <button type="button" class="tab" data-tab="fonts">Fonts</button>
            <button type="button" class="tab" data-tab="chapters">Chapters</button>
            <button type="button" class="tab" data-tab="output">Output</button>
            <button type="button" class="tab" data-tab="command">Command</button>
            <button type="button" class="tab" data-tab="logs">Logs</button>
        </nav>

        <div class="tab-panel active" data-panel="overview">
            <div class="notice">Default export uses <code>-map 0</code>, <code>-map_metadata 0</code>, <code>-map_chapters 0</code>, and <code>-c copy</code>. Original file is never overwritten.</div>
        </div>

        <div class="tab-panel" data-panel="metadata">
            <h3>Container Metadata</h3>
            <div class="editor-grid">{metadata_inputs}</div>
            <h3>Custom Metadata</h3>
            <div id="customMetadata" class="stack"></div>
            <button type="button" class="secondary" id="addCustomMetadata">Add Custom Field</button>
        </div>

        <div class="tab-panel" data-panel="streams">
            <h3>Stream Editor</h3>
            <div class="stack" id="streamEditor">{''.join(stream_cards) or '<p class="muted">No streams detected.</p>'}</div>
        </div>

        <div class="tab-panel" data-panel="subtitles">
            <h3>Subtitle Manager</h3>
            <p class="hint">{esc(subtitle_note)}</p>
            <div class="stack">{''.join(subtitle_cards) or '<p class="muted">No subtitle streams detected.</p>'}</div>
            <h3>Add External Subtitle</h3>
            <div id="subtitleAddList" class="stack"></div>
            <button type="button" class="secondary" id="addSubtitleInput">Add Subtitle Path</button>
            <h3>ASS/SRT Style Tools</h3>
            <div class="editor-grid">
                {input_field("stylePath", "ASS/SRT file path")}
                {input_field("styleName", "ASS style name", "Default")}
                {input_field("Fontname", "Font family", "Arial")}
                {input_field("Fontsize", "Font size", "42")}
                {input_field("PrimaryColour", "Primary color", "&H00FFFFFF")}
                {input_field("OutlineColour", "Outline color", "&H00000000")}
                {input_field("BackColour", "Shadow color", "&H64000000")}
                {input_field("Alignment", "Alignment", "2")}
                {input_field("MarginL", "Margin left", "20")}
                {input_field("MarginR", "Margin right", "20")}
                {input_field("MarginV", "Margin vertical", "40")}
                {input_field("Outline", "Outline thickness", "2")}
                {input_field("Shadow", "Shadow depth", "0")}
                {input_field("BorderStyle", "Border style", "1")}
            </div>
            <div class="toggle-row">
                {checkbox_field("Bold", "Bold", False)}
                {checkbox_field("Italic", "Italic", False)}
                {checkbox_field("Underline", "Underline", False)}
            </div>
            <div class="button-row">
                <button type="button" class="secondary" id="loadAssStyles">Load ASS Styles</button>
                <button type="button" class="secondary" id="saveAssStyle">Save Styled ASS Copy</button>
                <button type="button" class="secondary" id="convertSrtAss">Convert SRT to ASS</button>
            </div>
        </div>

        <div class="tab-panel" data-panel="fonts">
            <h3>Font Attachments</h3>
            <p class="hint">MKV supports embedded font attachments. MP4/MOV normally do not.</p>
            <div class="stack">{''.join(attachment_cards) or '<p class="muted">No attachment streams detected.</p>'}</div>
            <h3>Add Font Attachment</h3>
            <div id="fontAddList" class="stack"></div>
            <button type="button" class="secondary" id="addFontInput">Add Font Path</button>
        </div>

        <div class="tab-panel" data-panel="chapters">
            <h3>Chapter Editor</h3>
            <div class="table-wrap">
                <table>
                    <thead><tr><th>Title</th><th>Start</th><th>End</th><th>Action</th></tr></thead>
                    <tbody id="chapterEditor">{chapter_body}</tbody>
                </table>
            </div>
            <div class="button-row">
                <button type="button" class="secondary" id="addChapter">Add Chapter</button>
                <button type="button" class="secondary" id="exportChapters">Export Chapters JSON</button>
                <button type="button" class="secondary" id="importChapters">Import Chapters JSON</button>
                {input_field("chapterImportPath", "Import JSON path")}
            </div>
        </div>

        <div class="tab-panel" data-panel="output">
            <h3>Output Settings</h3>
            <div class="editor-grid">
                {input_field("outputPath", "Output path", default_output)}
                <label>Mode
                    <select name="mode">
                        <option value="remux">Lossless Remux Mode</option>
                        <option value="soft">Soft Subtitle Styling Mode</option>
                        <option value="burnin">Burn-in Subtitle Mode</option>
                    </select>
                </label>
                {input_field("burnSubtitlePath", "Burn-in subtitle path")}
                {input_field("crf", "CRF", "18")}
                {input_field("preset", "Preset", "medium")}
            </div>
            <div class="notice warn">Burn-in mode re-encodes video. Remux and soft-subtitle modes copy video/audio where possible.</div>
        </div>

        <div class="tab-panel" data-panel="command">
            <h3>FFmpeg Command Preview</h3>
            <div class="button-row">
                <button type="button" class="primary" id="previewCommand">Preview Command</button>
                <button type="button" class="secondary" id="copyCommand">Copy Command</button>
                <button type="button" class="primary" id="saveExport">Confirm Export</button>
            </div>
            <p id="commandExplain" class="hint"></p>
            <pre id="commandPreview">No command generated yet.</pre>
        </div>

        <div class="tab-panel" data-panel="logs">
            <h3>Export Logs</h3>
            <pre id="exportLogs">No export has run yet.</pre>
        </div>
    </section>
    """


def pick_video_file() -> str:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise RuntimeError("File picker is unavailable in this Python environment.") from exc

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    filetypes = [
        ("Video files", "*.mp4 *.mov *.mkv *.webm *.avi *.flv *.m4v"),
        ("All files", "*.*"),
    ]
    selected = filedialog.askopenfilename(title="Select video file", filetypes=filetypes)
    root.destroy()
    return selected


HTML_PAGE = r"""<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>LocalMux</title>
    <style>
        :root {
            color-scheme: light;
            --bg: #f6f4ef;
            --surface: #fffdf8;
            --surface-strong: #ffffff;
            --ink: #1c1d20;
            --muted: #6b6f76;
            --line: #dfddd6;
            --accent: #315c5a;
            --accent-strong: #1f403f;
            --ok: #256f4a;
            --warn: #986a19;
            --bad: #b42318;
            --bad-bg: #fff0ee;
            --shadow: 0 18px 45px rgba(35, 33, 28, 0.08);
            --radius: 8px;
        }

        * {
            box-sizing: border-box;
        }

        body {
            margin: 0;
            min-height: 100vh;
            background:
                linear-gradient(180deg, rgba(255,255,255,0.75), rgba(246,244,239,0) 320px),
                radial-gradient(circle at top left, rgba(49, 92, 90, 0.08), transparent 420px),
                var(--bg);
            color: var(--ink);
            font-family: ui-serif, Georgia, Cambria, "Times New Roman", serif;
        }

        button,
        input {
            font: inherit;
        }

        .page {
            width: min(1160px, calc(100% - 32px));
            margin: 0 auto;
            padding: 44px 0 64px;
        }

        header {
            display: grid;
            grid-template-columns: 1fr auto;
            gap: 20px;
            align-items: start;
            margin-bottom: 28px;
        }

        .eyebrow {
            color: var(--accent);
            font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
            font-size: 12px;
            font-weight: 700;
            letter-spacing: 0;
            text-transform: uppercase;
            margin: 0 0 14px;
        }

        h1 {
            font-size: clamp(42px, 7vw, 82px);
            line-height: 0.92;
            letter-spacing: 0;
            margin: 0;
            max-width: 820px;
        }

        .subtitle {
            color: var(--muted);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 16px;
            line-height: 1.55;
            margin: 18px 0 0;
            max-width: 620px;
        }

        .credit {
            margin: 12px 0 0;
            color: var(--muted);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 14px;
            font-weight: 700;
        }

        .credit a {
            color: var(--accent-strong);
            text-decoration: none;
            border-bottom: 1px solid rgba(31, 64, 63, 0.35);
        }

        .status {
            justify-self: end;
            display: inline-flex;
            align-items: center;
            gap: 9px;
            min-height: 36px;
            padding: 8px 12px;
            border: 1px solid var(--line);
            border-radius: 999px;
            background: rgba(255, 253, 248, 0.78);
            color: var(--muted);
            box-shadow: 0 8px 22px rgba(35, 33, 28, 0.06);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 13px;
            font-weight: 700;
            white-space: nowrap;
        }

        .dot {
            width: 9px;
            height: 9px;
            border-radius: 50%;
            background: var(--warn);
        }

        .status.ok .dot { background: var(--ok); }
        .status.bad .dot { background: var(--bad); }

        .input-card,
        .card {
            border: 1px solid rgba(223, 221, 214, 0.9);
            border-radius: var(--radius);
            background: rgba(255, 253, 248, 0.92);
            box-shadow: var(--shadow);
        }

        .input-card {
            padding: 18px;
            margin-bottom: 22px;
        }

        .path-form {
            display: grid;
            grid-template-columns: minmax(0, 1fr) auto auto;
            gap: 10px;
            align-items: center;
        }

        label {
            display: block;
            color: var(--muted);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 13px;
            font-weight: 800;
            margin-bottom: 8px;
        }

        input[type="text"],
        select {
            width: 100%;
            min-height: 48px;
            border: 1px solid var(--line);
            border-radius: var(--radius);
            background: var(--surface-strong);
            color: var(--ink);
            padding: 0 14px;
            outline: none;
            font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
            font-size: 14px;
        }

        input[type="text"]:focus,
        select:focus {
            border-color: rgba(49, 92, 90, 0.65);
            box-shadow: 0 0 0 4px rgba(49, 92, 90, 0.12);
        }

        button {
            min-height: 48px;
            border: 1px solid transparent;
            border-radius: var(--radius);
            padding: 0 18px;
            cursor: pointer;
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 14px;
            font-weight: 800;
            transition: transform 160ms ease, box-shadow 160ms ease, border-color 160ms ease, background 160ms ease;
        }

        button:hover {
            transform: translateY(-1px);
        }

        button:disabled {
            cursor: not-allowed;
            opacity: 0.65;
            transform: none;
        }

        .primary {
            background: var(--accent);
            color: #fff;
            box-shadow: 0 12px 24px rgba(49, 92, 90, 0.22);
        }

        .primary:hover {
            background: var(--accent-strong);
        }

        .secondary {
            background: #f4f1e9;
            color: var(--ink);
            border-color: var(--line);
        }

        .hint {
            color: var(--muted);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 13px;
            line-height: 1.5;
            margin: 10px 0 0;
        }

        .alert {
            display: none;
            margin: 0 0 18px;
            border: 1px solid rgba(180, 35, 24, 0.25);
            border-radius: var(--radius);
            background: var(--bad-bg);
            color: var(--bad);
            padding: 14px 16px;
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 14px;
            font-weight: 750;
        }

        .results {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 16px;
        }

        .card {
            padding: 20px;
            min-width: 0;
        }

        .card h2 {
            margin: 0 0 16px;
            font-size: 24px;
            line-height: 1;
            letter-spacing: 0;
        }

        .overview-card {
            grid-column: 1 / -1;
        }

        .table-wrap {
            width: 100%;
            overflow-x: auto;
            border: 1px solid var(--line);
            border-radius: var(--radius);
            background: var(--surface-strong);
        }

        table {
            width: 100%;
            border-collapse: collapse;
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 14px;
        }

        th,
        td {
            padding: 11px 12px;
            border-bottom: 1px solid #ebe8e1;
            vertical-align: top;
            text-align: left;
        }

        tr:last-child th,
        tr:last-child td {
            border-bottom: 0;
        }

        th {
            width: 34%;
            color: #5d6168;
            font-weight: 750;
            background: #fbfaf6;
        }

        td {
            color: #232529;
            overflow-wrap: anywhere;
        }

        .stream {
            padding: 14px;
            border: 1px solid var(--line);
            border-radius: var(--radius);
            background: #fbfaf6;
            margin-bottom: 12px;
        }

        .stream:last-child {
            margin-bottom: 0;
        }

        .stream-title {
            display: flex;
            justify-content: space-between;
            gap: 12px;
            align-items: center;
            margin-bottom: 10px;
        }

        .stream-title h3,
        .subhead {
            margin: 0;
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 15px;
            line-height: 1.35;
            letter-spacing: 0;
        }

        .subhead {
            margin: 16px 0 10px;
        }

        .chip {
            display: inline-flex;
            align-items: center;
            min-height: 24px;
            margin-left: 6px;
            padding: 3px 8px;
            border-radius: 999px;
            background: #eef3f1;
            color: var(--accent-strong);
            font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
            font-size: 12px;
            font-weight: 800;
        }

        .muted {
            color: var(--muted);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            margin: 0;
        }

        details {
            border: 1px solid var(--line);
            border-radius: var(--radius);
            background: var(--surface-strong);
            overflow: hidden;
        }

        summary {
            cursor: pointer;
            padding: 14px;
            color: var(--accent-strong);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-weight: 850;
        }

        pre {
            max-height: 520px;
            overflow: auto;
            margin: 0;
            padding: 16px;
            border-top: 1px solid var(--line);
            background: #151715;
            color: #f7f1df;
            font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
            font-size: 12px;
            line-height: 1.55;
        }

        .loading {
            display: none;
            color: var(--accent-strong);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-weight: 800;
            margin: 0 0 16px;
        }

        .editor-shell {
            grid-column: 1 / -1;
            border: 1px solid rgba(223, 221, 214, 0.95);
            border-radius: var(--radius);
            background: rgba(255, 253, 248, 0.96);
            box-shadow: var(--shadow);
            padding: 20px;
        }

        .editor-top {
            display: flex;
            justify-content: space-between;
            gap: 16px;
            align-items: flex-start;
            margin-bottom: 16px;
        }

        .editor-top h2 {
            font-size: 32px;
            line-height: 1;
            margin: 0;
        }

        .subtitle.small {
            font-size: 14px;
            margin-top: 10px;
        }

        .tabs {
            display: flex;
            gap: 8px;
            overflow-x: auto;
            padding-bottom: 10px;
            margin-bottom: 16px;
            border-bottom: 1px solid var(--line);
        }

        .tab {
            min-height: 36px;
            padding: 0 12px;
            background: #f4f1e9;
            color: var(--muted);
            border-color: var(--line);
            white-space: nowrap;
        }

        .tab.active {
            background: var(--accent);
            color: #fff;
        }

        .tab-panel {
            display: none;
        }

        .tab-panel.active {
            display: block;
        }

        .editor-grid {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 12px;
            align-items: end;
        }

        .editor-grid.compact {
            grid-template-columns: repeat(3, minmax(0, 1fr));
        }

        .stack {
            display: grid;
            gap: 12px;
            margin: 12px 0;
        }

        .edit-stream,
        .inline-row,
        .notice {
            border: 1px solid var(--line);
            border-radius: var(--radius);
            background: #fbfaf6;
            padding: 14px;
        }

        .edit-stream-head,
        .button-row,
        .toggle-row {
            display: flex;
            gap: 10px;
            align-items: center;
            flex-wrap: wrap;
        }

        .edit-stream-head {
            justify-content: space-between;
            margin-bottom: 12px;
        }

        .check {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            margin: 0;
            color: var(--ink);
            font-weight: 750;
        }

        .check input {
            width: 16px;
            height: 16px;
        }

        .mini {
            min-height: 34px;
            padding: 0 10px;
            font-size: 12px;
        }

        .notice {
            color: var(--accent-strong);
            font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            font-size: 14px;
            line-height: 1.5;
        }

        .notice.warn {
            color: var(--warn);
            background: #fff7e8;
        }

        code {
            font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
            font-size: 0.92em;
        }

        @media (max-width: 820px) {
            .page {
                width: min(100% - 22px, 1160px);
                padding-top: 28px;
            }

            header {
                grid-template-columns: 1fr;
            }

            .status {
                justify-self: start;
            }

            .path-form {
                grid-template-columns: 1fr;
            }

            .results {
                grid-template-columns: 1fr;
            }

            .editor-top {
                display: block;
            }

            .editor-grid,
            .editor-grid.compact {
                grid-template-columns: 1fr;
            }

            th {
                width: 42%;
            }
        }
    </style>
</head>
<body>
    <main class="page">
        <header>
            <div>
                <p class="eyebrow">Local FFmpeg utility</p>
                <h1>LocalMux</h1>
                <p class="subtitle">Inspect, edit, and safely remux local video files with FFmpeg/ffprobe. Built for metadata, streams, subtitles, fonts, chapters, and lossless output control.</p>
                <p class="credit">Developed by <a href="https://github.com/Shridhuu" target="_blank" rel="noreferrer">Shridhuu</a></p>
            </div>
            <div id="status" class="status"><span class="dot"></span><span>Checking ffprobe</span></div>
        </header>

        <section class="input-card">
            <label for="videoPath">Video file path</label>
            <form id="form" class="path-form">
                <input id="videoPath" name="videoPath" type="text" placeholder="C:\Videos\sample.mkv" autocomplete="off">
                <button id="browse" type="button" class="secondary">Browse</button>
                <button id="analyze" type="submit" class="primary">Analyze</button>
            </form>
            <p class="hint">Supported: mp4, mov, mkv, webm, avi, flv, m4v.</p>
        </section>

        <div id="error" class="alert"></div>
        <p id="loading" class="loading">Analyzing video...</p>
        <section id="results" class="results" aria-live="polite"></section>
    </main>

    <script>
        const statusEl = document.getElementById("status");
        const statusText = statusEl.querySelector("span:last-child");
        const form = document.getElementById("form");
        const pathInput = document.getElementById("videoPath");
        const analyzeBtn = document.getElementById("analyze");
        const browseBtn = document.getElementById("browse");
        const errorEl = document.getElementById("error");
        const loadingEl = document.getElementById("loading");
        const resultsEl = document.getElementById("results");

        function showError(message) {
            errorEl.textContent = message;
            errorEl.style.display = "block";
        }

        function clearError() {
            errorEl.textContent = "";
            errorEl.style.display = "none";
        }

        async function fetchJson(url, options = {}) {
            const response = await fetch(url, options);
            const data = await response.json();
            if (!response.ok || data.ok === false) {
                throw new Error(data.error || "Request failed.");
            }
            return data;
        }

        async function refreshStatus() {
            try {
                const data = await fetchJson("/api/status");
                statusEl.classList.remove("bad");
                statusEl.classList.add(data.ffprobe && data.ffmpeg ? "ok" : "bad");
                statusText.textContent = data.ffprobe && data.ffmpeg ? "ffprobe + ffmpeg ready" : "FFmpeg tools missing";
            } catch (error) {
                statusEl.classList.add("bad");
                statusText.textContent = "status unavailable";
            }
        }

        function editorRoot() {
            return document.querySelector(".editor-shell");
        }

        function activePanel(name) {
            const root = editorRoot();
            if (!root) return;
            root.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.tab === name));
            root.querySelectorAll(".tab-panel").forEach((panel) => panel.classList.toggle("active", panel.dataset.panel === name));
        }

        function addInlineRow(containerId, fields) {
            const root = editorRoot();
            if (!root) return;
            const container = root.querySelector("#" + containerId);
            const row = document.createElement("div");
            row.className = "inline-row editor-grid";
            row.innerHTML = fields.map((field) => `
                <label>${field.label}<input type="text" name="${field.name}" value="${field.value || ""}"></label>
            `).join("") + '<button type="button" class="secondary mini remove-inline">Remove</button>';
            container.appendChild(row);
        }

        function collectNamedInputs(scope) {
            const data = {};
            scope.querySelectorAll("input[type='text'], select").forEach((input) => {
                if (input.name) data[input.name] = input.value;
            });
            scope.querySelectorAll("input[type='checkbox']").forEach((input) => {
                if (input.name) data[input.name] = input.checked;
            });
            return data;
        }

        function escapeAttr(value) {
            return String(value ?? "")
                .replaceAll("&", "&amp;")
                .replaceAll('"', "&quot;")
                .replaceAll("<", "&lt;")
                .replaceAll(">", "&gt;");
        }

        function collectEditorState() {
            const root = editorRoot();
            if (!root) throw new Error("Analyze a video first.");
            const metadata = {};
            const metadataPanel = root.querySelector('[data-panel="metadata"]');
            metadataPanel.querySelectorAll("input[type='text']").forEach((input) => {
                if (input.name && input.closest("#customMetadata") === null) metadata[input.name] = input.value;
            });

            const customMetadata = Array.from(root.querySelectorAll("#customMetadata .inline-row")).map((row) => ({
                key: row.querySelector('[name="key"]')?.value || "",
                value: row.querySelector('[name="value"]')?.value || ""
            })).filter((item) => item.key.trim());

            const streams = Array.from(root.querySelectorAll(".edit-stream")).map((card) => ({
                index: Number(card.dataset.streamIndex),
                type: card.dataset.streamType,
                codec: card.dataset.codec,
                language: card.querySelector('[name="language"]')?.value || "",
                title: card.querySelector('[name="title"]')?.value || "",
                handler: card.querySelector('[name="handler"]')?.value || "",
                copy: card.querySelector('[name="copy"]')?.checked ?? true,
                default: card.querySelector('[name="default"]')?.checked ?? false,
                forced: card.querySelector('[name="forced"]')?.checked ?? false,
                dispositionChanged:
                    String(Number(card.querySelector('[name="default"]')?.checked ?? false)) !== card.dataset.default ||
                    String(Number(card.querySelector('[name="forced"]')?.checked ?? false)) !== card.dataset.forced
            }));

            const subtitlesToAdd = Array.from(root.querySelectorAll("#subtitleAddList .inline-row")).map((row) => ({
                path: row.querySelector('[name="path"]')?.value || "",
                language: row.querySelector('[name="language"]')?.value || "eng",
                title: row.querySelector('[name="title"]')?.value || "",
                default: row.querySelector('[name="default"]')?.checked ?? false
            })).filter((item) => item.path.trim());

            const fontsToAdd = Array.from(root.querySelectorAll("#fontAddList .inline-row")).map((row) => ({
                path: row.querySelector('[name="path"]')?.value || ""
            })).filter((item) => item.path.trim());

            const chapters = Array.from(root.querySelectorAll("#chapterEditor .chapter-row")).map((row) => ({
                title: row.querySelector('[name="title"]')?.value || "",
                start: row.querySelector('[name="start"]')?.value || "00:00:00",
                end: row.querySelector('[name="end"]')?.value || "00:00:01"
            }));

            const outputPanel = root.querySelector('[data-panel="output"]');
            const output = collectNamedInputs(outputPanel);
            return {
                path: root.dataset.videoPath,
                metadata,
                customMetadata,
                streams,
                subtitlesToAdd,
                fontsToAdd,
                chapters,
                chaptersEdited: root.dataset.chaptersEdited === "true",
                outputPath: output.outputPath,
                mode: output.mode || "remux",
                burnSubtitlePath: output.burnSubtitlePath,
                crf: output.crf,
                preset: output.preset
            };
        }

        function stylePayload() {
            const root = editorRoot();
            const panel = root.querySelector('[data-panel="subtitles"]');
            const values = collectNamedInputs(panel);
            return {
                path: values.stylePath,
                styleName: values.styleName || "Default",
                updates: values,
                style: values
            };
        }

        async function previewCommand() {
            clearError();
            const data = await fetchJson("/api/preview-command", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(collectEditorState())
            });
            const root = editorRoot();
            root.querySelector("#commandPreview").textContent = data.commandText;
            root.querySelector("#commandExplain").textContent = data.explanation + " Output: " + data.outputPath;
            activePanel("command");
            return data.commandText;
        }

        async function saveExport() {
            const command = await previewCommand();
            if (!confirm("Run this FFmpeg export now?\\n\\n" + command)) return;
            const data = await fetchJson("/api/save", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(collectEditorState())
            });
            const root = editorRoot();
            root.querySelector("#exportLogs").textContent =
                "Output: " + data.outputPath + "\\nReturn code: " + data.returncode + "\\n\\n" +
                (data.stderr || data.stdout || "Export completed.");
            activePanel("logs");
        }

        resultsEl.addEventListener("click", async (event) => {
            const target = event.target;
            if (!(target instanceof HTMLElement)) return;
            const root = editorRoot();
            if (!root) return;

            if (target.matches(".tab")) activePanel(target.dataset.tab);
            if (target.matches(".remove-inline")) target.closest(".inline-row")?.remove();
            if (target.matches(".remove-row")) {
                target.closest("tr")?.remove();
                root.dataset.chaptersEdited = "true";
            }
            if (target.id === "addCustomMetadata") {
                addInlineRow("customMetadata", [{ name: "key", label: "Key" }, { name: "value", label: "Value" }]);
            }
            if (target.id === "addSubtitleInput") {
                addInlineRow("subtitleAddList", [
                    { name: "path", label: "Subtitle path" },
                    { name: "language", label: "Language", value: "eng" },
                    { name: "title", label: "Title" }
                ]);
                const row = root.querySelector("#subtitleAddList .inline-row:last-child");
                row.insertAdjacentHTML("beforeend", '<label class="check"><input type="checkbox" name="default"> Default</label>');
            }
            if (target.id === "addFontInput") {
                addInlineRow("fontAddList", [{ name: "path", label: "Font path (.ttf/.otf)" }]);
            }
            if (target.id === "addChapter") {
                root.dataset.chaptersEdited = "true";
                root.querySelector("#chapterEditor").insertAdjacentHTML("beforeend", `
                    <tr class="chapter-row">
                        <td><input type="text" name="title" value="New Chapter"></td>
                        <td><input type="text" name="start" value="00:00:00"></td>
                        <td><input type="text" name="end" value="00:01:00"></td>
                        <td><button type="button" class="secondary mini remove-row">Remove</button></td>
                    </tr>
                `);
            }
            if (target.id === "previewCommand") {
                try { await previewCommand(); } catch (error) { showError(error.message); }
            }
            if (target.id === "copyCommand") {
                const command = root.querySelector("#commandPreview").textContent;
                await navigator.clipboard.writeText(command);
            }
            if (target.id === "saveExport") {
                try { await saveExport(); } catch (error) { showError(error.message); }
            }
            if (target.id === "exportChapters") {
                try {
                    const state = collectEditorState();
                    const data = await fetchJson("/api/export-chapters", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(state)
                    });
                    root.querySelector("#exportLogs").textContent = "Chapters exported: " + data.outputPath;
                    activePanel("logs");
                } catch (error) { showError(error.message); }
            }
            if (target.id === "importChapters") {
                try {
                    const chapterPath = root.querySelector('[name="chapterImportPath"]').value;
                    const data = await fetchJson("/api/import-chapters", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ chapterPath })
                    });
                    root.querySelector("#chapterEditor").innerHTML = data.chapters.map((chapter) => `
                        <tr class="chapter-row">
                            <td><input type="text" name="title" value="${escapeAttr(chapter.title || "")}"></td>
                            <td><input type="text" name="start" value="${escapeAttr(chapter.start || "00:00:00")}"></td>
                            <td><input type="text" name="end" value="${escapeAttr(chapter.end || "00:00:01")}"></td>
                            <td><button type="button" class="secondary mini remove-row">Remove</button></td>
                        </tr>
                    `).join("");
                    root.dataset.chaptersEdited = "true";
                } catch (error) { showError(error.message); }
            }
            if (target.id === "loadAssStyles") {
                try {
                    const payload = stylePayload();
                    const data = await fetchJson("/api/ass-styles", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ path: payload.path })
                    });
                    root.querySelector("#exportLogs").textContent = JSON.stringify(data.styles, null, 2);
                    activePanel("logs");
                } catch (error) { showError(error.message); }
            }
            if (target.id === "saveAssStyle") {
                try {
                    const payload = stylePayload();
                    const data = await fetchJson("/api/save-ass-style", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload)
                    });
                    root.querySelector("#exportLogs").textContent = "Styled ASS saved: " + data.outputPath;
                    activePanel("logs");
                } catch (error) { showError(error.message); }
            }
            if (target.id === "convertSrtAss") {
                try {
                    const payload = stylePayload();
                    const data = await fetchJson("/api/convert-srt-to-ass", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload)
                    });
                    root.querySelector("#exportLogs").textContent = "ASS saved: " + data.outputPath;
                    activePanel("logs");
                } catch (error) { showError(error.message); }
            }
        });

        resultsEl.addEventListener("input", (event) => {
            const target = event.target;
            if (target instanceof HTMLElement && target.closest("#chapterEditor")) {
                const root = editorRoot();
                if (root) root.dataset.chaptersEdited = "true";
            }
        });

        browseBtn.addEventListener("click", async () => {
            clearError();
            browseBtn.disabled = true;
            try {
                const data = await fetchJson("/api/pick", { method: "POST" });
                if (data.path) {
                    pathInput.value = data.path;
                    pathInput.focus();
                }
            } catch (error) {
                showError(error.message);
            } finally {
                browseBtn.disabled = false;
            }
        });

        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            clearError();
            resultsEl.innerHTML = "";
            loadingEl.style.display = "block";
            analyzeBtn.disabled = true;

            try {
                const data = await fetchJson("/api/analyze", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ path: pathInput.value })
                });
                resultsEl.innerHTML = data.html;
            } catch (error) {
                showError(error.message);
            } finally {
                loadingEl.style.display = "none";
                analyzeBtn.disabled = false;
                refreshStatus();
            }
        });

        refreshStatus();
    </script>
</body>
</html>
"""


class VideoInfoHandler(BaseHTTPRequestHandler):
    server_version = "VideoInfoInspector/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write("%s - - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), format % args))

    def send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, body: str) -> None:
        encoded = body.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.send_html(HTML_PAGE)
            return
        if parsed.path == "/api/status":
            self.send_json({"ok": True, "ffprobe": ffprobe_path() is not None, "ffmpeg": ffmpeg_path() is not None})
            return
        self.send_json({"ok": False, "error": "Not found."}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/analyze":
                payload = read_json_body(self)
                video_path = validate_video_path(payload.get("path"))
                data = run_ffprobe(video_path)
                rendered = build_results_html(video_path, data) + build_editor_html(video_path, data)
                self.send_json({"ok": True, "html": rendered, "probe": data})
                return

            if parsed.path == "/api/probe":
                payload = read_json_body(self)
                video_path = validate_video_path(payload.get("path"))
                data = run_ffprobe(video_path)
                self.send_json({"ok": True, "probe": data, "html": build_results_html(video_path, data)})
                return

            if parsed.path == "/api/preview-command":
                payload = read_json_body(self)
                command, output_path, explanation, cleanup = build_ffmpeg_command(payload, for_save=False)
                for path in cleanup:
                    path.unlink(missing_ok=True)
                self.send_json(
                    {
                        "ok": True,
                        "command": command,
                        "commandText": command_to_text(command),
                        "outputPath": str(output_path),
                        "explanation": explanation,
                    }
                )
                return

            if parsed.path == "/api/save":
                payload = read_json_body(self)
                command, output_path, explanation, cleanup = build_ffmpeg_command(payload, for_save=True)
                result = run_ffmpeg(command)
                for path in cleanup:
                    path.unlink(missing_ok=True)
                self.send_json(
                    {
                        "ok": result["ok"],
                        "outputPath": str(output_path),
                        "commandText": command_to_text(command),
                        "explanation": explanation,
                        "stdout": result["stdout"],
                        "stderr": result["stderr"],
                        "returncode": result["returncode"],
                    },
                    HTTPStatus.OK if result["ok"] else HTTPStatus.BAD_REQUEST,
                )
                return

            if parsed.path == "/api/extract-subtitle":
                payload = read_json_body(self)
                command, output_path = build_extract_subtitle_command(payload)
                result = run_ffmpeg(command)
                self.send_json(
                    {
                        "ok": result["ok"],
                        "outputPath": str(output_path),
                        "commandText": command_to_text(command),
                        "stdout": result["stdout"],
                        "stderr": result["stderr"],
                    },
                    HTTPStatus.OK if result["ok"] else HTTPStatus.BAD_REQUEST,
                )
                return

            if parsed.path == "/api/add-subtitle":
                payload = read_json_body(self)
                validate_local_file(payload.get("subtitlePath"), SUBTITLE_EXTENSIONS, "Subtitle")
                self.send_json({"ok": True, "message": "Subtitle path is valid. Use Preview Command, then Confirm Export to mux it."})
                return

            if parsed.path == "/api/extract-attachment":
                payload = read_json_body(self)
                input_path = validate_video_path(payload.get("path"))
                stream_index = int(payload.get("streamIndex"))
                output_path = safe_output_path(input_path, payload.get("outputPath") or input_path.with_name(f"{input_path.stem}_attachment_{stream_index}.bin"), "")
                command = [require_ffmpeg(), "-hide_banner", "-n", "-i", str(input_path), "-map", f"0:{stream_index}", "-c", "copy", str(output_path)]
                result = run_ffmpeg(command)
                self.send_json(
                    {
                        "ok": result["ok"],
                        "outputPath": str(output_path),
                        "commandText": command_to_text(command),
                        "stdout": result["stdout"],
                        "stderr": result["stderr"],
                    },
                    HTTPStatus.OK if result["ok"] else HTTPStatus.BAD_REQUEST,
                )
                return

            if parsed.path == "/api/add-font":
                payload = read_json_body(self)
                validate_local_file(payload.get("fontPath"), FONT_EXTENSIONS, "Font")
                self.send_json({"ok": True, "message": "Font path is valid. Use Preview Command, then Confirm Export to attach it."})
                return

            if parsed.path == "/api/export-chapters":
                payload = read_json_body(self)
                input_path = validate_video_path(payload.get("path"))
                output_path = export_chapters_to_json(input_path, normalized_chapters(payload))
                self.send_json({"ok": True, "outputPath": str(output_path)})
                return

            if parsed.path == "/api/import-chapters":
                payload = read_json_body(self)
                import_path = validate_local_file(payload.get("chapterPath"), {".json"}, "Chapter JSON")
                chapters = json.loads(import_path.read_text(encoding="utf-8"))
                if not isinstance(chapters, list):
                    raise ValueError("Chapter JSON must contain a list.")
                self.send_json({"ok": True, "chapters": chapters})
                return

            if parsed.path == "/api/ass-styles":
                payload = read_json_body(self)
                sub_path = validate_local_file(payload.get("path"), {".ass", ".ssa"}, "ASS/SSA subtitle")
                styles = parse_ass_styles(sub_path.read_text(encoding="utf-8-sig"))
                self.send_json({"ok": True, "styles": styles})
                return

            if parsed.path == "/api/save-ass-style":
                payload = read_json_body(self)
                sub_path = validate_local_file(payload.get("path"), {".ass", ".ssa"}, "ASS/SSA subtitle")
                style_name = str(payload.get("styleName") or "Default")
                updates = payload.get("updates") if isinstance(payload.get("updates"), dict) else {}
                output_path = safe_output_path(sub_path, payload.get("outputPath") or sub_path.with_name(f"{sub_path.stem}_styled{sub_path.suffix}"), "")
                new_text = update_ass_style(sub_path.read_text(encoding="utf-8-sig"), style_name, updates)
                output_path.write_text(new_text, encoding="utf-8")
                self.send_json({"ok": True, "outputPath": str(output_path)})
                return

            if parsed.path == "/api/convert-srt-to-ass":
                payload = read_json_body(self)
                sub_path = validate_local_file(payload.get("path"), {".srt"}, "SRT subtitle")
                style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
                output_path = safe_output_path(sub_path, payload.get("outputPath") or sub_path.with_suffix(".ass"), "")
                output_path.write_text(convert_srt_to_ass_text(sub_path.read_text(encoding="utf-8-sig"), style), encoding="utf-8")
                self.send_json({"ok": True, "outputPath": str(output_path)})
                return

            if parsed.path == "/api/pick":
                selected = pick_video_file()
                self.send_json({"ok": True, "path": selected})
                return

            self.send_json({"ok": False, "error": "Not found."}, HTTPStatus.NOT_FOUND)
        except (ValueError, RuntimeError, json.JSONDecodeError) as exc:
            self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception:
            traceback.print_exc()
            self.send_json({"ok": False, "error": "Unexpected server error."}, HTTPStatus.INTERNAL_SERVER_ERROR)


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), VideoInfoHandler)
    print(f"{APP_NAME} running at http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\nStopping {APP_NAME}.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
