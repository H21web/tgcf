"""This module implements the command line interface for tgcf."""

import asyncio
import logging
import logging.handlers
import os
import signal
from enum import Enum
from typing import Optional

import typer
from dotenv import load_dotenv
from rich import console, traceback
from rich.logging import RichHandler

from tgcf import __version__

load_dotenv(".env")

app = typer.Typer(add_completion=False)
con = console.Console()


class Mode(str, Enum):
    """tgcf works in two modes."""

    PAST = "past"
    LIVE = "live"


def verbosity_callback(value: bool):
    """Set logging level. When TGCF_LOG_FILE is set (web UI subprocess),
    log to a rotating file so logs cannot grow without bound."""
    traceback.install()
    level = logging.INFO if value else logging.WARNING
    handlers = []
    log_file = os.getenv("TGCF_LOG_FILE")
    if log_file:
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_file, maxBytes=5 * 1024 * 1024, backupCount=2, encoding="utf8"
            )
        )
    else:
        handlers.append(RichHandler(rich_tracebacks=True, markup=True))
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
        force=True,
    )
    con.print(f"tgcf {__version__}")
    logging.info("Verbosity turned on! This is suitable for debugging")


def version_callback(value: bool):
    """Show current version and exit."""
    if value:
        con.print(__version__)
        raise typer.Exit()


@app.command()
def main(
    mode: Mode = typer.Argument(
        ..., help="Choose the mode in which you want to run tgcf.", envvar="TGCF_MODE"
    ),
    verbose: Optional[bool] = typer.Option(
        None,
        "--loud",
        "-l",
        callback=verbosity_callback,
        envvar="LOUD",
        help="Increase output verbosity.",
    ),
    version: Optional[bool] = typer.Option(
        None,
        "--version",
        "-v",
        callback=version_callback,
        help="Show version and exit.",
    ),
):
    """The ultimate tool to automate custom telegram message forwarding.

    Source Code: https://github.com/aahnik/tgcf

    To run web interface run `tgcf-web` command.
    """
    os.environ.setdefault("TGCF_HEADLESS", "1")
    if mode == Mode.PAST:
        from tgcf.past import forward_job

        _run(forward_job())
    else:
        from tgcf.live import start_sync

        _run(start_sync())


def _run(coro) -> None:
    """Run with graceful SIGTERM/SIGINT handling for worker hosts
    (Render/Voroa/Koyeb send SIGTERM on deploy/stop)."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    task = loop.create_task(coro)

    def _stop():
        logging.info("Stop signal received, shutting down gracefully")
        task.cancel()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _stop)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_: _stop())
    try:
        loop.run_until_complete(task)
    except (asyncio.CancelledError, KeyboardInterrupt):
        logging.info("Stopped")
    finally:
        pending = asyncio.all_tasks(loop)
        for pending_task in pending:
            pending_task.cancel()
        if pending:
            loop.run_until_complete(
                asyncio.gather(*pending, return_exceptions=True)
            )
        loop.close()
