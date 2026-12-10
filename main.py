"""Start the Bongkob bot.

    python main.py            # normal
    python main.py --verbose  # also show library connection logs
"""

import argparse
import logging

from telegram.error import InvalidToken, RetryAfter
from telegram.ext import Application

from bongkob import __version__, crypto
from bongkob.bot import build_application
from bongkob.config import load_config

log = logging.getLogger("bongkob")


def setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # httpx logs full request URLs, which contain the bot token: keep it quiet.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.INFO if verbose else logging.WARNING)


async def on_startup(app: Application) -> None:
    """Runs once Telegram has accepted the token (getMe succeeded)."""
    me = app.bot
    log.info("=" * 52)
    log.info("Bongkob v%s is online", __version__)
    log.info("Bot      : @%s (%s, id %s)", me.username, me.first_name, me.id)
    log.info("Link     : https://t.me/%s", me.username)
    log.info("Mode     : %s", app.bot_data["mode"])
    log.info("Crypto   : AES-256-GCM, PBKDF2-SHA256 x %s", f"{crypto.KDF_ITERATIONS:,}")
    log.info("Carriers : text, PNG image, WAV audio")
    log.info("Storage  : none (secrets stay in memory only)")
    log.info("Press Ctrl+C to stop.")
    log.info("=" * 52)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Bongkob Telegram bot.")
    parser.add_argument("-v", "--verbose", action="store_true", help="show connection logs")
    args = parser.parse_args()

    setup_logging(args.verbose)
    config = load_config()

    log.info("Starting Bongkob v%s in %s mode, connecting to Telegram...", __version__, config.mode)
    app = build_application(config)
    app.bot_data["mode"] = config.mode
    app.post_init = on_startup

    try:
        if config.mode == "webhook":
            app.run_webhook(
                listen="0.0.0.0",
                port=config.port,
                url_path=config.webhook_secret,
                secret_token=config.webhook_secret,
                webhook_url=f"{config.webhook_url}/{config.webhook_secret}",
                bootstrap_retries=5,
            )
        else:
            app.run_polling(bootstrap_retries=5)
    except RetryAfter as exc:
        log.error("Telegram is rate-limiting this bot token (%s).", exc)
        log.error("Another copy of the bot may be running with the same token, or the token has leaked.")
        log.error("Stop every other copy, wait a few minutes, or get a new token with /revoke in @BotFather.")
        raise SystemExit(1)
    except InvalidToken:
        log.error("Telegram rejected BOT_TOKEN. Copy it again from @BotFather into .env.")
        raise SystemExit(1)
    except Exception as exc:  # noqa: BLE001
        log.error("Could not start: %s", exc)
        log.error("Check your internet connection (try another network or a hotspot), then try again.")
        raise SystemExit(1)
    log.info("Bongkob stopped.")


if __name__ == "__main__":
    main()