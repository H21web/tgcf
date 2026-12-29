"""MediaInfo plugin: append quality/codec/duration/audio/subtitle info.

Fast by design ("smart partial scanning"): the file is streamed once
and probed at checkpoints (256KB, then 1MB, then up to max_probe_mb),
appending to the same temp file and stopping as soon as codec/
resolution + duration + audio info are known. There is deliberately
no full-download fallback. Any failure or timeout forwards the
original message unchanged — this plugin must never block or drop a
forward. Containers whose metadata sits at the end of the file (e.g.
MP4 with moov at the end) may yield partial info; unknown fields are
omitted rather than printed as "Unknown".
"""

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import tempfile
from typing import Dict, List, Optional

from tgcf.plugin_models import FileType
from tgcf.plugins import TgcfMessage, TgcfPlugin

_VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".m2ts",
    ".wmv", ".flv", ".mpg", ".mpeg", ".3gp",
}

_LANGUAGE_MAP = {
    "en": "English", "eng": "English",
    "hi": "Hindi", "hin": "Hindi",
    "ta": "Tamil", "tam": "Tamil",
    "te": "Telugu", "tel": "Telugu",
    "ml": "Malayalam", "mal": "Malayalam",
    "kn": "Kannada", "kan": "Kannada",
    "bn": "Bengali", "ben": "Bengali",
    "mr": "Marathi", "mar": "Marathi",
    "gu": "Gujarati", "guj": "Gujarati",
    "pa": "Punjabi", "pun": "Punjabi",
    "bho": "Bhojpuri",
    "zh": "Chinese", "chi": "Chinese", "cmn": "Chinese",
    "ko": "Korean", "kor": "Korean",
    "pt": "Portuguese", "por": "Portuguese",
    "th": "Thai", "tha": "Thai",
    "tl": "Tagalog", "tgl": "Tagalog", "fil": "Tagalog",
    "ja": "Japanese", "jpn": "Japanese",
    "es": "Spanish", "spa": "Spanish",
    "fr": "French", "fra": "French", "fre": "French",
    "de": "German", "deu": "German", "ger": "German",
    "it": "Italian", "ita": "Italian",
    "ru": "Russian", "rus": "Russian",
    "ar": "Arabic", "ara": "Arabic",
    "tr": "Turkish", "tur": "Turkish",
    "nl": "Dutch", "nld": "Dutch", "dut": "Dutch",
    "pl": "Polish", "pol": "Polish",
    "vi": "Vietnamese", "vie": "Vietnamese",
    "id": "Indonesian", "ind": "Indonesian",
    "ms": "Malay", "msa": "Malay", "may": "Malay",
    "fa": "Persian", "fas": "Persian", "per": "Persian",
    "ur": "Urdu", "urd": "Urdu",
    "und": "Original Audio", "unknown": "Original Audio",
}

_CODEC_MAP = {
    "h264": "x264", "avc": "x264", "avc1": "x264",
    "hevc": "HEVC", "h265": "HEVC",
    "av1": "AV1", "vp9": "VP9", "vp8": "VP8",
    "mpeg4": "MPEG4", "xvid": "MPEG4",
    "mpeg2video": "MPEG2", "vc1": "VC-1",
}

_MEDIA_INFO_MARKERS = ("🎬", "⏳", "🔊", "💬")
_MAX_CAPTION = 1024  # Telegram media caption limit


def caption_has_media_info(caption: str) -> bool:
    if not caption:
        return False
    return sum(marker in caption for marker in _MEDIA_INFO_MARKERS) >= 2


def language_name(code: str) -> str:
    if not code:
        return "Original Audio"
    cleaned = code.split("(")[0].strip().lower()
    return _LANGUAGE_MAP.get(cleaned, cleaned.upper())


def quality_label(width: Optional[int], height: Optional[int]) -> Optional[str]:
    dims = [d for d in (width, height) if d]
    if not dims:
        return None
    effective = min(dims)
    for bucket in (240, 360, 480, 540, 720, 1080, 1440, 2160):
        if effective <= bucket * 1.1:
            return f"{bucket}p"
    return "2160p+"


def _parse_duration(value) -> float:
    try:
        if value is None:
            return 0.0
        text = str(value).strip()
        if ":" in text:
            parts = [float(p) for p in text.split(":")]
            seconds = 0.0
            for part in parts:
                seconds = seconds * 60 + part
            return seconds
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def format_duration(seconds: float) -> Optional[str]:
    if not seconds or seconds <= 0:
        return None
    total = int(round(seconds))
    return f"{total // 3600:02}:{(total % 3600) // 60:02}:{total % 60:02}"


def parse_ffprobe(data: Dict) -> Dict:
    """Extract the fields we display from ffprobe JSON (pure, testable)."""
    info: Dict = {
        "width": None, "height": None, "codec": None, "bit_depth": None,
        "hdr": False, "duration": 0.0,
        "audio_languages": [], "subtitle_languages": [], "has_subtitles": False,
        "has_audio": False, "has_video": False,
    }
    fmt = data.get("format") or {}
    info["duration"] = _parse_duration(fmt.get("duration"))
    for stream in data.get("streams") or []:
        codec_type = (stream.get("codec_type") or "").lower()
        tags = stream.get("tags") or {}
        if codec_type == "video":
            info["has_video"] = True
        if codec_type == "video" and info["codec"] is None:
            info["width"] = stream.get("width") or stream.get("coded_width")
            info["height"] = stream.get("height") or stream.get("coded_height")
            codec = (stream.get("codec_name") or "").lower()
            info["codec"] = _CODEC_MAP.get(codec, codec.upper() or None)
            bits = str(stream.get("bits_per_raw_sample") or "")
            if not bits.isdigit() or bits == "0":
                match = re.search(r"p(\d{2})", stream.get("pix_fmt") or "")
                bits = match.group(1) if match else ""
            if bits.isdigit() and int(bits) > 8:
                info["bit_depth"] = int(bits)
            transfer = (stream.get("color_transfer") or "").lower()
            side_data = json.dumps(stream.get("side_data_list") or []).lower()
            if transfer in ("smpte2084", "arib-std-b67") or "dolby" in side_data:
                info["hdr"] = True
            if not info["duration"]:
                info["duration"] = _parse_duration(
                    stream.get("duration") or tags.get("DURATION") or tags.get("duration")
                )
        elif codec_type == "audio":
            info["has_audio"] = True
            name = language_name(tags.get("language") or tags.get("LANGUAGE") or "")
            if name not in info["audio_languages"]:
                info["audio_languages"].append(name)
        elif codec_type == "subtitle":
            info["has_subtitles"] = True
            code = tags.get("language") or tags.get("LANGUAGE") or ""
            if code:
                name = language_name(code)
                if name not in info["subtitle_languages"]:
                    info["subtitle_languages"].append(name)
    return info


def _escape(text: str) -> str:
    return re.sub(r"([*_`\[\]])", r"\\\1", text)


def format_media_info(info: Dict) -> Optional[str]:
    """Build the caption block, omitting fields we don't know."""
    lines: List[str] = []
    video_parts = [
        quality_label(info.get("width"), info.get("height")),
        info.get("codec"),
        f"{info['bit_depth']}bit" if info.get("bit_depth") else None,
        "HDR" if info.get("hdr") else None,
    ]
    video_line = " ".join(part for part in video_parts if part)
    duration = format_duration(info.get("duration") or 0)
    first = []
    if video_line:
        first.append(f"🎬 {video_line}")
    if duration:
        first.append(f"⏳ {duration}")
    if first:
        lines.append(" | ".join(first))
    if info.get("audio_languages"):
        lines.append("🔊 " + ", ".join(info["audio_languages"]))
    if info.get("subtitle_languages"):
        lines.append("💬 " + ", ".join(info["subtitle_languages"]))
    elif info.get("has_subtitles"):
        lines.append("💬 ESUB")
    if not lines:
        return None
    return "\n".join(lines)


def _info_score(info: Dict) -> int:
    """How complete a probe result is (for picking the best checkpoint)."""
    return sum(bool(x) for x in (
        info.get("codec"), info.get("width") and info.get("height"),
        info.get("duration"), info.get("audio_languages"),
        info.get("subtitle_languages") or info.get("has_subtitles"),
    ))


def _is_complete(info: Dict) -> bool:
    """Enough to stop scanning: codec/resolution + duration + audio."""
    return bool(
        info.get("codec")
        and (info.get("width") or info.get("height"))
        and info.get("duration")
        and info.get("audio_languages")
    )


def _checkpoints(max_bytes: int) -> List[int]:
    points = [256 * 1024, 1024 * 1024, max_bytes]
    return sorted({min(point, max_bytes) for point in points if point > 0})


class TgcfMediainfo(TgcfPlugin):
    id_ = "mediainfo"
    _semaphore = asyncio.Semaphore(2)
    _warned_missing_ffprobe = False

    def __init__(self, data) -> None:
        self.data = data

    def _is_video(self, tm: TgcfMessage) -> bool:
        if tm.file_type == FileType.VIDEO:
            return True
        if tm.file_type != FileType.DOCUMENT:
            return False
        document = getattr(tm.message, "document", None)
        mime = (getattr(document, "mime_type", "") or "").lower()
        if mime.startswith("video/"):
            return True
        name = self._file_name(tm) or ""
        return os.path.splitext(name)[1].lower() in _VIDEO_EXTENSIONS

    @staticmethod
    def _file_name(tm: TgcfMessage) -> Optional[str]:
        file = getattr(tm.message, "file", None)
        return getattr(file, "name", None)

    async def modify(self, tm: TgcfMessage) -> TgcfMessage:
        try:
            if caption_has_media_info(tm.text or ""):
                return tm
            if not self._is_video(tm):
                return tm
            if shutil.which("ffprobe") is None:
                if not TgcfMediainfo._warned_missing_ffprobe:
                    logging.warning(
                        "mediainfo plugin: ffprobe not found, forwarding unchanged. "
                        "Install ffmpeg (packages.txt on Streamlit Cloud)."
                    )
                    TgcfMediainfo._warned_missing_ffprobe = True
                return tm
            block = await asyncio.wait_for(
                self._probe(tm), timeout=float(self.data.timeout_seconds)
            )
            if not block:
                return tm
            original = (tm.text or "").strip()
            if original:
                new_text = f"{original}\n\n{block}"
            else:
                name = self._file_name(tm)
                new_text = f"{_escape(name)}\n\n{block}" if name else block
            tm.text = new_text[:_MAX_CAPTION]
        except Exception as err:  # never block/drop the forward
            logging.warning(f"mediainfo plugin failed, forwarding unchanged: {err}")
        return tm

    async def _probe(self, tm: TgcfMessage) -> Optional[str]:
        """Smart partial scan: stream once, probe at growing checkpoints,
        stop early when complete. Never downloads the whole file."""
        max_bytes = int(self.data.max_probe_mb) * 1024 * 1024
        suffix = os.path.splitext(self._file_name(tm) or "")[1].lower()
        if suffix not in _VIDEO_EXTENSIONS:
            suffix = ".bin"
        async with self._semaphore:
            fd, path = tempfile.mkstemp(prefix="tgcf-probe-", suffix=suffix)
            os.close(fd)
            try:
                best_info: Dict = {}
                written = 0
                buffered = b""  # chunk remainder beyond a checkpoint
                eof = False
                download = tm.client.iter_download(
                    tm.message.media, request_size=512 * 1024
                )
                async with contextlib.aclosing(download) as chunks:
                    iterator = chunks.__aiter__()
                    with open(path, "wb") as file:
                        for checkpoint in _checkpoints(max_bytes):
                            while written < checkpoint and not eof:
                                if not buffered:
                                    try:
                                        buffered = bytes(await iterator.__anext__())
                                    except StopAsyncIteration:
                                        eof = True
                                        break
                                    if not buffered:
                                        eof = True
                                        break
                                piece = buffered[: checkpoint - written]
                                buffered = buffered[len(piece):]
                                file.write(piece)
                                written += len(piece)
                            if written == 0:
                                return None
                            file.flush()
                            data = await self._run_ffprobe(path)
                            if data:
                                info = parse_ffprobe(data)
                                if _info_score(info) >= _info_score(best_info):
                                    best_info = info
                                if _is_complete(info):
                                    logging.debug(
                                        f"mediainfo: complete at {written} bytes"
                                    )
                                    break
                            if eof:
                                break
                if not best_info:
                    return None
                return format_media_info(best_info)
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass

    @staticmethod
    async def _run_ffprobe(path: str) -> Dict:
        process = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error",
            "-show_streams", "-show_format", "-of", "json", path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            stdout, _ = await process.communicate()
        except asyncio.CancelledError:
            process.kill()
            raise
        if not stdout:
            return {}
        try:
            return json.loads(stdout.decode(errors="replace"))
        except (ValueError, UnicodeDecodeError):
            return {}
