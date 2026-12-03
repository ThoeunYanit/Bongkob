"""Settings read from environment variables (or a local .env file).

BOT_TOKEN       token from @BotFather (required)
MODE            "polling" (default, laptop/server) or "webhook" (Render free web service)
WEBHOOK_URL     public base URL, e.g. https://bongkob.onrender.com   (webhook mode)
WEBHOOK_SECRET  random string; used as the URL path and Telegram's secret token (webhook mode)
PORT            port to listen on (Render sets this automatically)
"""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    bot_token: str
    mode: str = "polling"
    webhook_url: str = ""
    webhook_secret: str = ""
    port: int = 8443


def load_config() -> Config:
    load_dotenv()
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN is not set. Copy .env.example to .env and add your token.")

    config = Config(
        bot_token=token,
        mode=os.environ.get("MODE", "polling").strip().lower(),
        webhook_url=os.environ.get("WEBHOOK_URL", "").strip().rstrip("/"),
        webhook_secret=os.environ.get("WEBHOOK_SECRET", "").strip(),
        port=int(os.environ.get("PORT", "8443")),
    )
    if config.mode == "webhook" and not (config.webhook_url and config.webhook_secret):
        raise SystemExit("Webhook mode needs WEBHOOK_URL and WEBHOOK_SECRET.")
    return config
