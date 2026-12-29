from enum import Enum
from typing import Dict, List

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_assignment=True)


class FileType(str, Enum):
    AUDIO = "audio"
    GIF = "gif"
    VIDEO = "video"
    VIDEO_NOTE = "video_note"
    STICKER = "sticker"
    CONTACT = "contact"
    PHOTO = "photo"
    DOCUMENT = "document"
    NOFILE = "nofile"


class FilterList(_Model):
    blacklist: List[str] = Field(default_factory=list)
    whitelist: List[str] = Field(default_factory=list)


class FilesFilterList(_Model):
    blacklist: List[FileType] = Field(default_factory=list)
    whitelist: List[FileType] = Field(default_factory=list)


class TextFilter(FilterList):
    case_sensitive: bool = False
    regex: bool = False


class Style(str, Enum):
    BOLD = "bold"
    ITALICS = "italics"
    CODE = "code"
    STRIKE = "strike"
    PLAIN = "plain"
    PRESERVE = "preserve"


STYLE_CODES = {"bold": "**", "italics": "__", "code": "`", "strike": "~~", "plain": ""}

# define plugin configs


class Filters(_Model):
    check: bool = False
    users: FilterList = Field(default_factory=FilterList)
    files: FilesFilterList = Field(default_factory=FilesFilterList)
    text: TextFilter = Field(default_factory=TextFilter)


class Format(_Model):
    check: bool = False
    style: Style = Style.PRESERVE


class MarkConfig(_Model):
    check: bool = False
    image: str = "image.png"
    # Plain string (not watermark.Position) so the core app does not need the
    # optional watermark package just to load its config. Old configs that
    # stored an int are normalised by the mark plugin.
    position: str = "centre"
    frame_rate: int = 15

    @field_validator("position", mode="before")
    @classmethod
    def _position_to_str(cls, value):
        return str(value) if value is not None else "centre"


class OcrConfig(_Model):
    check: bool = False


class Replace(_Model):
    check: bool = False
    text: Dict[str, str] = Field(default_factory=dict)
    text_raw: str = ""
    regex: bool = False


class Caption(_Model):
    check: bool = False
    header: str = ""
    footer: str = ""


class MediaInfoConfig(_Model):
    check: bool = False
    max_probe_mb: int = Field(default=4, ge=1, le=16)
    timeout_seconds: int = Field(default=10, ge=3, le=60)


class Sender(_Model):
    check: bool = False
    user_type: int = 0  # 0:bot, 1:user
    BOT_TOKEN: str = ""
    SESSION_STRING: str = ""


class PluginConfig(_Model):
    filter: Filters = Field(default_factory=Filters)
    fmt: Format = Field(default_factory=Format)
    mark: MarkConfig = Field(default_factory=MarkConfig)
    ocr: OcrConfig = Field(default_factory=OcrConfig)
    replace: Replace = Field(default_factory=Replace)
    mediainfo: MediaInfoConfig = Field(default_factory=MediaInfoConfig)
    caption: Caption = Field(default_factory=Caption)
    sender: Sender = Field(default_factory=Sender)


# List of plugins that need to load asynchronously
ASYNC_PLUGIN_IDS = ["sender"]
