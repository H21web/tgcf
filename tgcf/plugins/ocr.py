"""OCR plugin (optional dependency: pip install 'tgcf[ocr]')."""

import logging

from tgcf.plugins import TgcfMessage, TgcfPlugin
from tgcf.utils import cleanup


class TgcfOcr(TgcfPlugin):
    id_ = "ocr"

    def __init__(self, data) -> None:
        self.data = data

    async def modify(self, tm: TgcfMessage) -> TgcfMessage:
        if tm.file_type.value != "photo":
            return tm
        try:
            import pytesseract
            from PIL import Image
        except ImportError:
            logging.error(
                "OCR plugin needs the optional 'pytesseract' package: "
                "pip install 'tgcf[ocr]'"
            )
            return tm
        file = await tm.get_file()
        try:
            with Image.open(file) as image:
                tm.text = pytesseract.image_to_string(image)
        finally:
            cleanup(file)
        return tm
