"""Watermark plugin (optional dependency: pip install 'tgcf[watermark]')."""

import logging
import os
from urllib.parse import urlparse

import requests

from tgcf.plugins import TgcfMessage, TgcfPlugin
from tgcf.utils import cleanup

_MAX_IMAGE_BYTES = 5 * 1024 * 1024
_IMAGE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")


def download_image(url: str, filename: str = "image.png") -> bool:
    """Download a watermark image: https only, timed out, size-capped,
    and checked to actually be an image."""
    if os.path.exists(filename):
        logging.info("Image for watermarking already exists.")
        return True
    if urlparse(url).scheme != "https":
        logging.error("Watermark image URL must be https.")
        return False
    try:
        with requests.get(url, stream=True, timeout=(5, 15)) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if content_type and not content_type.startswith("image/"):
                logging.error(f"Watermark URL is not an image: {content_type}")
                return False
            data = bytearray()
            for chunk in response.iter_content(chunk_size=64 * 1024):
                data.extend(chunk)
                if len(data) > _MAX_IMAGE_BYTES:
                    logging.error("Watermark image too large.")
                    return False
        if not any(bytes(data).startswith(magic) for magic in _IMAGE_MAGIC):
            logging.error("Downloaded watermark is not a PNG/JPEG/GIF image.")
            return False
        with open(filename, "wb") as file:
            file.write(data)
        return True
    except requests.RequestException as err:
        logging.error(f"Could not download watermark image: {err}")
        return False


class TgcfMark(TgcfPlugin):
    id_ = "mark"

    def __init__(self, data) -> None:
        self.data = data

    async def modify(self, tm: TgcfMessage) -> TgcfMessage:
        if tm.file_type.value not in ("gif", "video", "photo"):
            return tm
        try:
            from watermark import File, Position, Watermark, apply_watermark
        except ImportError:
            logging.error(
                "Watermark plugin needs the optional 'watermark.py' package: "
                "pip install 'tgcf[watermark]'"
            )
            return tm
        downloaded_file = await tm.get_file()
        if str(self.data.image).startswith("https://"):
            if not download_image(self.data.image):
                return tm
            overlay_path = "image.png"
        else:
            overlay_path = self.data.image
        position = getattr(Position, str(self.data.position), None)
        if position is None:
            try:
                position = Position(int(self.data.position))
            except (TypeError, ValueError):
                position = Position.centre
        watermark = Watermark(File(overlay_path), position)
        tm.new_file = apply_watermark(
            File(downloaded_file), watermark, frame_rate=self.data.frame_rate
        )
        cleanup(downloaded_file)
        tm.cleanup = True
        return tm
