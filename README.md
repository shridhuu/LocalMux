# LocalMux

> Inspect, edit, preview, and safely remux local video files using FFmpeg and ffprobe.

[![Python](https://img.shields.io/badge/Python-3-blue.svg)](https://www.python.org/)
[![FFmpeg](https://img.shields.io/badge/FFmpeg-required-green.svg)](https://ffmpeg.org/)
[![Localhost](https://img.shields.io/badge/Localhost-8080-lightgrey.svg)](http://localhost:8080)

LocalMux is a clean Python localhost dashboard for video metadata, streams, subtitles, fonts, chapters, and output control. It gives you FFmpeg power through a simple browser UI while keeping the original file safe.

---

## Features

- **Localhost dashboard** - runs in your browser at `http://localhost:8080`
- **No heavy web framework** - no Flask, no React, no Node, no CDN
- **ffprobe inspection** - reads format, duration, bitrate, resolution, codecs, streams, chapters, tags, and raw JSON
- **Editable metadata** - update title, artist, album, genre, date, comment, description, encoder, copyright, and custom tags
- **Stream editor** - edit language, title, handler/name, default flag, forced flag, copy, and remove controls
- **Subtitle manager** - add, extract, tag, replace, and prepare subtitle tracks
- **ASS/SSA style tools** - parse and update subtitle styles while preserving dialogue lines
- **SRT to ASS conversion** - convert plain SRT subtitles into styled ASS subtitle files
- **Font attachments** - add `.ttf`, `.otf`, and `.ttc` fonts for MKV workflows
- **Chapter editor** - view, edit, import, and export chapter data
- **Output modes** - lossless remux, soft subtitle workflow, and burn-in subtitle workflow
- **Command preview** - see the exact FFmpeg command before export
- **Export logs** - review FFmpeg output directly in the UI
- **Safe output naming** - exports to a new file and never overwrites the original

---

## Safety Defaults

LocalMux is designed to preserve media unless you explicitly change it.

Default remux exports preserve everything with:

```bash
-map 0
-map_metadata 0
-map_chapters 0
-c copy
```

LocalMux also uses:

```bash
-n
```

This tells FFmpeg not to overwrite existing files.

---

## Requirements

- Python 3
- FFmpeg
- ffprobe

Check your FFmpeg install:

```bash
ffmpeg -version
ffprobe -version
```

---

## Installation

**Clone the repository:**

```bash
git clone https://github.com/shridhuu/LocalMux.git
cd LocalMux
```

Or download `app.py` directly and place it in any folder where you want to run the tool.

---

## Usage

Run:

```bash
python app.py
```

On systems where `python3` is configured:

```bash
python3 app.py
```

Then open:

```text
http://localhost:8080
```

---

## Main Workflow

1. Enter or browse for a local video file.
2. Click Analyze.
3. Review overview, container, streams, subtitles, metadata, chapters, and raw JSON.
4. Edit metadata, streams, subtitles, fonts, chapters, or output settings.
5. Preview the FFmpeg command.
6. Confirm export.
7. Check logs and output path.

---

## Output Modes

### Lossless Remux Mode

Default mode. Copies streams without quality loss.

Best for:

- metadata edits
- stream title/language changes
- chapter edits
- safe container remuxing
- MKV subtitle/font workflows

### Soft Subtitle Mode

Adds or replaces subtitle tracks while keeping video and audio copied when possible.

Best for:

- adding `.ass` subtitles
- adding `.srt` subtitles
- tagging subtitle language/title
- keeping subtitles selectable in media players

### Burn-in Subtitle Mode

Burns subtitles into the video image.

Best for:

- hardcoded subtitles
- players that do not support subtitle styling

Note: burn-in mode re-encodes video.

---

## Supported Video Formats

| Container | Extension |
|---|---|
| Matroska | `.mkv` |
| MPEG-4 | `.mp4` |
| iTunes Video | `.m4v` |
| QuickTime | `.mov` |
| AVI | `.avi` |
| WebM | `.webm` |
| Flash Video | `.flv` |

---

## Supported Subtitle Formats

| Format | Extension |
|---|---|
| SubRip | `.srt` |
| Advanced SubStation Alpha | `.ass` |
| SubStation Alpha | `.ssa` |
| WebVTT | `.vtt` |
| SUB | `.sub` |

---

## Supported Font Attachments

| Font Type | Extension |
|---|---|
| TrueType | `.ttf` |
| OpenType | `.otf` |
| TrueType Collection | `.ttc` |

---

## What Gets Preserved / Changed

| Preserved by default | Changed only if selected |
|---|---|
| Video streams | Container metadata |
| Audio streams | Stream title/language |
| Subtitle streams | Default/forced flags |
| Chapters | Added subtitle tracks |
| Attachments/fonts | Added font attachments |
| Existing metadata | Edited chapters |

Default export behavior is preservation-first. Streams, chapters, metadata, and attachments stay intact unless you explicitly change them in the UI.

---

## Container Notes

### MKV

Best container for advanced edits.

Recommended for:

- soft subtitles
- ASS/SSA styling
- embedded fonts
- attachments
- chapters
- multiple audio/subtitle tracks

### MP4 / MOV

Limited subtitle support.

Notes:

- embedded font attachments are not normally supported
- subtitle support usually depends on `mov_text`
- MKV is recommended for advanced subtitle workflows

### WebM

Limited codec and container support.

### AVI

Older format with limited metadata, subtitle, and chapter support.

---

## Related Shridhuu Project: Mux-Sub

Mux-Sub is another FFmpeg project by Shridhuu:

https://github.com/shridhuu/Mux-Sub

Mux-Sub is built for automated batch muxing of anime, donghua, TV series, and fansub releases.

Mux-Sub focuses on:

- automatic episode-to-subtitle matching
- subtitle muxing
- font embedding
- optional chapter markers
- metadata preservation
- custom output naming
- lossless video/audio copying

LocalMux focuses on:

- per-file inspection
- manual editing
- command preview
- safe local export
- browser-based control

Both projects are Shridhuu FFmpeg tools.

---

## Disclaimer

LocalMux is a local FFmpeg utility. It does not upload your files anywhere. Lossless remux mode does not encode video or audio. Burn-in subtitle mode is different because the subtitle text becomes part of the video image, so video re-encoding is required.

---

## Author

Created by **Shridhuu**

GitHub: [https://github.com/Shridhuu](https://github.com/Shridhuu)

Repository: [https://github.com/shridhuu/LocalMux](https://github.com/shridhuu/LocalMux)

---

## Notes

- LocalMux is a local tool. It does not upload files anywhere.
- FFmpeg and ffprobe must be available in your system PATH.
- MKV is recommended for subtitle, font, attachment, and chapter workflows.
- Lossless remux mode does not change video/audio quality.
- Burn-in subtitle mode requires video re-encoding.
- Original files are never overwritten.
