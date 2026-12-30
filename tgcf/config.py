"""Load all user defined config and env vars."""

import json
import logging
import os
import re
import sys
import tempfile
from typing import Any, Dict, List, Optional, Union

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo import MongoClient
from telethon import TelegramClient
from telethon.sessions import StringSession

from tgcf import storage as stg
from tgcf.const import CONFIG_FILE_NAME
from tgcf.plugin_models import PluginConfig

pwd = os.getcwd()
env_file = os.path.join(pwd, ".env")

load_dotenv(env_file)


def _get_secret(name: str) -> str:
    """Read a secret from the environment, or from Streamlit secrets.

    Streamlit Community Cloud secrets live in ``st.secrets`` and are not
    guaranteed to be environment variables, so check both. Streamlit is only
    consulted if it is already imported (i.e. we are the web UI process);
    the forwarding subprocess receives the values via its environment.
    """
    value = os.getenv(name, "")
    if value:
        return value
    streamlit = sys.modules.get("streamlit")
    if streamlit is not None:
        try:
            value = streamlit.secrets.get(name, "")
        except Exception:  # no secrets file configured
            value = ""
        if value:
            return str(value)
    return ""


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_assignment=True)


class Forward(_Model):
    """Blueprint for the forward object."""

    con_name: str = ""
    use_this: bool = True
    source: Union[int, str] = ""
    dest: List[Union[int, str]] = Field(default_factory=list)
    offset: int = 0
    end: Optional[int] = 0


class LiveSettings(_Model):
    """Settings to configure how tgcf operates in live mode."""

    sequential_updates: bool = False
    delete_sync: bool = False
    delete_on_edit: Optional[str] = ".deleteMe"


class PastSettings(_Model):
    """Configuration for past mode."""

    delay: int = 0

    @field_validator("delay", mode="before")
    @classmethod
    def validate_delay(cls, val):
        """Clamp the delay to 0..100 seconds."""
        try:
            val = int(val)
        except (TypeError, ValueError):
            return 0
        if val > 100:
            logging.warning("delay must be within 0 to 100 seconds")
            return 100
        if val < 0:
            logging.warning("delay must be within 0 to 100 seconds")
            return 0
        return val


class LoginConfig(_Model):
    API_ID: int = 0
    API_HASH: str = ""
    user_type: int = 0  # 0:bot, 1:user
    phone_no: int = 91
    USERNAME: str = ""
    SESSION_STRING: str = ""
    BOT_TOKEN: str = ""


class BotMessages(_Model):
    start: str = "Hi! I am alive"
    bot_help: str = "For details visit github.com/aahnik/tgcf"


class Config(_Model):
    """The blueprint for tgcf's whole config."""

    pid: int = 0
    theme: str = "light"
    login: LoginConfig = Field(default_factory=LoginConfig)
    admins: List[Union[int, str]] = Field(default_factory=list)
    forwards: List[Forward] = Field(default_factory=list)
    show_forwarded_from: bool = False
    mode: int = 0  # 0: live, 1:past
    # Start live forwarding automatically when the web UI loads/wakes.
    autostart: bool = True
    # Whether forwarding was running (set by Run/Stop in the web UI).
    was_running: bool = False
    # Last forwarding status, persisted so it survives Streamlit sleep
    # (the local logs.txt does not).
    last_status: str = ""
    live: LiveSettings = Field(default_factory=LiveSettings)
    past: PastSettings = Field(default_factory=PastSettings)
    plugins: PluginConfig = Field(default_factory=PluginConfig)
    bot_messages: BotMessages = Field(default_factory=BotMessages)


def write_config_to_file(config: Config):
    """Write the config atomically so a crash cannot corrupt it."""
    directory = os.path.dirname(os.path.abspath(CONFIG_FILE_NAME))
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".tgcf-config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf8") as file:
            file.write(config.model_dump_json())
        os.replace(tmp_path, CONFIG_FILE_NAME)
    except BaseException:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _mongo_client() -> MongoClient:
    return MongoClient(
        MONGO_CON_STR,
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000,
        retryWrites=True,
    )


def detect_config_type() -> int:
    if MONGO_CON_STR:
        logging.info("Using mongo db for storing config!")
        try:
            stg.mycol = setup_mongo(_mongo_client())
        except Exception as err:
            logging.error(f"Could not connect to MongoDB: {err}")
            stg.mycol = None
        return 2
    if os.path.exists(CONFIG_FILE_NAME):
        logging.info(f"{CONFIG_FILE_NAME} detected!")
        return 1
    logging.info("config file not found. mongo not found. creating local config file.")
    write_config_to_file(Config())
    logging.info(f"{CONFIG_FILE_NAME} created!")
    return 1


def read_config(count=1) -> Config:
    """Load the configuration defined by user."""
    if count > 3:
        logging.warning("Failed to read config, returning default config")
        return Config()
    try:
        if stg.CONFIG_TYPE == 1:
            with open(CONFIG_FILE_NAME, encoding="utf8") as file:
                return Config.model_validate_json(file.read())
        if stg.CONFIG_TYPE == 2:
            return read_db()
        return Config()
    except Exception as err:
        logging.warning(err)
        stg.CONFIG_TYPE = detect_config_type()
        return read_config(count=count + 1)


def write_config(config: Config, persist=True):
    """Write changes in config back to file/db."""
    if stg.CONFIG_TYPE in (0, 1):
        write_config_to_file(config)
    elif stg.CONFIG_TYPE == 2 and persist:
        update_db(config)


def get_env_var(name: str, optional: bool = False) -> str:
    """Fetch an env var."""
    var = os.getenv(name, "")
    while not var:
        if optional:
            return ""
        var = input(f"Enter {name}: ")
    return var


_dialogs_warmed = False


def _normalize_peer(peer):
    """Accept -100..., bare channel ids, numeric strings and t.me/c links."""
    if isinstance(peer, str):
        text = peer.strip()
        match = re.search(r"t\.me/c/(\d+)", text)
        if match:
            return -1000000000000 - int(match.group(1))
        if re.fullmatch(r"-?\d+", text):
            return int(text)
        return text
    return peer


async def get_id(client: TelegramClient, peer):
    """Resolve a peer to its marked id.

    A bare -100... channel id fails with "Cannot find any entity" when the
    session's entity cache is empty (fresh StringSession), even if the
    account is a member. Warm the cache from the account's dialogs once,
    then retry via PeerChannel so private channels resolve.
    """
    global _dialogs_warmed
    peer = _normalize_peer(peer)
    try:
        return await client.get_peer_id(peer)
    except Exception:
        if not isinstance(peer, int):
            raise
    from telethon.tl.types import PeerChannel, PeerChat

    candidates = []
    if peer <= -1000000000000:
        candidates.append(PeerChannel(-peer - 1000000000000))
    elif peer < 0:
        candidates.append(PeerChat(-peer))
    for candidate in candidates:
        try:
            return await client.get_peer_id(candidate)
        except Exception:
            pass
    if not _dialogs_warmed:
        _dialogs_warmed = True
        try:
            await client.get_dialogs()
        except Exception as err:
            logging.warning(f"Could not load dialogs to resolve peers: {err}")
    for candidate in [peer, *candidates]:
        try:
            return await client.get_peer_id(candidate)
        except Exception:
            continue
    raise ValueError(
        f"Cannot find any entity corresponding to {peer!r}. "
        "Make sure the logged-in Telegram account is a member of this "
        "channel/group (bots must be added to it)."
    )


async def load_from_to(
    client: TelegramClient, forwards: List[Forward]
) -> Dict[int, List[int]]:
    """Convert Forward objects to a {source_id: [dest_id, ...]} mapping.

    A single bad source/destination is logged and skipped instead of
    taking down every other forward.
    """
    from_to_dict: Dict[int, List[int]] = {}
    for forward in forwards:
        if not forward.use_this:
            continue
        source = forward.source
        if not isinstance(source, int) and str(source).strip() == "":
            continue
        try:
            src = await get_id(client, source)
        except Exception as err:
            logging.error(f"Skipping forward, bad source {source!r}: {err}")
            continue
        dests = []
        for dest in forward.dest:
            if not isinstance(dest, int) and str(dest).strip() == "":
                continue
            try:
                dests.append(await get_id(client, dest))
            except Exception as err:
                logging.error(f"Skipping bad destination {dest!r}: {err}")
        if dests:
            from_to_dict.setdefault(src, []).extend(dests)
    logging.info(f"From to dict is {from_to_dict}")
    return from_to_dict


async def load_admins(client: TelegramClient):
    ADMINS.clear()
    for admin in CONFIG.admins:
        if not isinstance(admin, int) and str(admin).strip() == "":
            continue
        try:
            ADMINS.append(await get_id(client, admin))
        except Exception as err:
            logging.error(f"Skipping bad admin {admin!r}: {err}")
    logging.info(f"Loaded admins are {ADMINS}")
    return ADMINS


def setup_mongo(client: MongoClient):
    mydb = client[MONGO_DB_NAME]
    mycol = mydb[MONGO_COL_NAME]
    if not mycol.find_one({"_id": 0}):
        mycol.insert_one(
            {"_id": 0, "author": "tgcf", "config": Config().model_dump(mode="json")}
        )
    return mycol


def update_db(cfg: Config):
    if stg.mycol is None:
        stg.mycol = setup_mongo(_mongo_client())
    stg.mycol.update_one(
        {"_id": 0}, {"$set": {"config": cfg.model_dump(mode="json")}}, upsert=True
    )


def read_db() -> Config:
    if stg.mycol is None:
        stg.mycol = setup_mongo(_mongo_client())
    obj = stg.mycol.find_one({"_id": 0})
    if not obj or "config" not in obj:
        return Config()
    return Config.model_validate(obj["config"])


# No default password: the web UI refuses to open until PASSWORD is set
# (see tgcf.web_ui.password). CLI live mode does not need it.
PASSWORD = _get_secret("PASSWORD")
ADMINS: List[int] = []

MONGO_CON_STR = _get_secret("MONGO_CON_STR")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "tgcf-config")
MONGO_COL_NAME = os.getenv("MONGO_COL_NAME", "tgcf-instance-0")

stg.CONFIG_TYPE = detect_config_type()
CONFIG = read_config()

from_to: Dict[int, List[int]] = {}
is_bot: Optional[bool] = None
logging.info("config.py got executed")


def apply_env_overrides(cfg: Config = None) -> Config:
    """Headless worker config from environment variables.

    Lets tgcf run as a background worker (Voroa/Render/Koyeb/alwaysdata)
    with no web UI and no config file: set TGCF_HEADLESS=1 plus any of
    TGCF_API_ID, TGCF_API_HASH, TGCF_BOT_TOKEN, TGCF_SESSION_STRING,
    TGCF_USER_TYPE (0=bot, 1=user), TGCF_FORWARDS (JSON list of
    {"source": ..., "dest": [...]}), TGCF_MEDIAINFO (1/0),
    TGCF_SHOW_FORWARDED_FROM (1/0). Mongo config (MONGO_CON_STR) still
    works and is overridden by these when set. Overrides are in-memory
    only and are never written back to storage.
    """
    cfg = cfg if cfg is not None else CONFIG
    if os.getenv("TGCF_API_ID"):
        try:
            cfg.login.API_ID = int(os.environ["TGCF_API_ID"])
        except ValueError:
            logging.error("TGCF_API_ID is not a number, ignoring")
    if os.getenv("TGCF_API_HASH"):
        cfg.login.API_HASH = os.environ["TGCF_API_HASH"]
    if os.getenv("TGCF_BOT_TOKEN"):
        cfg.login.BOT_TOKEN = os.environ["TGCF_BOT_TOKEN"]
        cfg.login.user_type = 0
    if os.getenv("TGCF_SESSION_STRING"):
        cfg.login.SESSION_STRING = os.environ["TGCF_SESSION_STRING"]
        cfg.login.user_type = 1
    if os.getenv("TGCF_USER_TYPE") in ("0", "1"):
        cfg.login.user_type = int(os.environ["TGCF_USER_TYPE"])
    if os.getenv("TGCF_FORWARDS"):
        try:
            cfg.forwards = [
                Forward.model_validate(item)
                for item in json.loads(os.environ["TGCF_FORWARDS"])
            ]
        except Exception as err:
            logging.error(f"TGCF_FORWARDS is not valid JSON forwards: {err}")
    if os.getenv("TGCF_MEDIAINFO") in ("0", "1"):
        cfg.plugins.mediainfo.check = os.environ["TGCF_MEDIAINFO"] == "1"
    if os.getenv("TGCF_SHOW_FORWARDED_FROM") in ("0", "1"):
        cfg.show_forwarded_from = os.environ["TGCF_SHOW_FORWARDED_FROM"] == "1"
    return cfg


def refresh_config() -> Config:
    """Reload config from storage into the shared CONFIG object (in place,
    so modules that imported CONFIG see the new values)."""
    fresh = read_config()
    if fresh.login.API_ID or os.getenv("TGCF_HEADLESS"):
        for field in Config.model_fields:
            setattr(CONFIG, field, getattr(fresh, field))
    if os.getenv("TGCF_HEADLESS"):
        apply_env_overrides(CONFIG)
    return CONFIG


def get_SESSION(section: Any = None, default: str = "tgcf_bot"):
    if section is None:
        section = CONFIG.login
    if section.SESSION_STRING and section.user_type == 1:
        logging.info("using session string")
        return StringSession(section.SESSION_STRING)
    if section.BOT_TOKEN and section.user_type == 0:
        logging.info("using bot account")
        return default
    raise RuntimeError(
        "Login information not set! Set API ID/hash and a bot token "
        "(bot account) or session string (user account) in the web UI."
    )
