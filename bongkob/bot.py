"""Bongkob Telegram bot.

Flows
    /hide    carrier (text / image / audio) -> secret -> cover -> password -> result
    /reveal  stego text or file -> password -> secret (auto-deleted after 60 s)
    /cancel  stop the current flow

Stealth rules (threat model: someone reading the shared chat)
    - results have no caption and a neutral filename (IMG_..., voice_memo_...)
    - users forward results with Telegram's "Hide sender's name"
    - messages holding a secret or password are deleted after use
    - nothing is written to disk or a database
"""

import asyncio
import io
import logging
import warnings
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Message, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)
from telegram.warnings import PTBUserWarning

# The carrier buttons are answered once per conversation, so per-chat tracking is
# what we want; silence the library's generic per_message reminder.
warnings.filterwarnings("ignore", message=".*per_message.*", category=PTBUserWarning)

from . import crypto, stego_audio, stego_image, stego_text
from .bits import CapacityError
from .config import Config

log = logging.getLogger("bongkob")

MAX_FILE_SIZE = 20 * 1024 * 1024     # Telegram Bot API download limit
REVEAL_TTL_SECONDS = 60

CHOOSE_CARRIER, GET_SECRET, GET_COVER, GET_PASSWORD, GET_STEGO, GET_REVEAL_PASSWORD = range(6)

SEND_AS_FILE = (
    "Send images and audio as a <b>File</b> (attach → File), not as a photo or voice message. "
    "Telegram compresses those and destroys hidden data."
)
FORWARD_TIP = (
    "To send it without a trace: long-press → <b>Forward</b> → choose the chat → "
    "tap the preview → <b>Hide sender's name</b>. Share the password outside Telegram."
)


# ---------------------------------------------------------------- helpers

def neutral_name(kind: str) -> str:
    """A filename that looks like an ordinary phone file."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"IMG_{stamp}.png" if kind == "image" else f"voice_memo_{stamp}.wav"


async def delete_quietly(message: Message | None) -> None:
    if message is None:
        return
    try:
        await message.delete()
    except Exception:  # noqa: BLE001 - message may be too old or already gone
        log.debug("could not delete message %s", message.message_id)


async def delete_later(messages: list[Message], seconds: int) -> None:
    await asyncio.sleep(seconds)
    for message in messages:
        await delete_quietly(message)


async def download(message: Message) -> tuple[bytes, str] | None:
    """Download a document or audio file. Returns (data, filename) or None."""
    attachment = message.document or message.audio
    if attachment is None:
        return None
    if attachment.file_size and attachment.file_size > MAX_FILE_SIZE:
        await message.reply_text("That file is over 20 MB, the limit for Telegram bots.")
        return None
    tg_file = await attachment.get_file()
    data = await tg_file.download_as_bytearray()
    return bytes(data), attachment.file_name or "file"


# ---------------------------------------------------------------- basic commands

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_html(
        "<b>Bongkob</b> — hide encrypted secrets in plain sight.\n\n"
        "/hide — encrypt a message or file and hide it in text, an image or audio\n"
        "/reveal — extract and decrypt a hidden secret\n"
        "/cancel — stop the current step\n\n"
        "AES-256-GCM encryption with a key from your password (PBKDF2, 600,000 rounds). "
        "Nothing is stored; messages with secrets or passwords are deleted."
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END


# ---------------------------------------------------------------- /hide

async def hide_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    buttons = InlineKeyboardMarkup([[
        InlineKeyboardButton("Text", callback_data="text"),
        InlineKeyboardButton("Image", callback_data="image"),
        InlineKeyboardButton("Audio", callback_data="audio"),
    ]])
    await update.message.reply_text("Where do you want to hide your secret?", reply_markup=buttons)
    return CHOOSE_CARRIER


async def hide_choose_carrier(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    context.user_data["carrier"] = query.data
    await query.edit_message_text(
        f"Hiding in: <b>{query.data}</b>.\n\nSend the <b>secret</b>: type a message, or send a file.",
        parse_mode=ParseMode.HTML,
    )
    return GET_SECRET


async def hide_get_secret(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.message
    if message.text:
        context.user_data["secret"] = crypto.Secret.from_text(message.text)
    else:
        downloaded = await download(message)
        if downloaded is None:
            await message.reply_text("Send a text message or a file.")
            return GET_SECRET
        data, name = downloaded
        context.user_data["secret"] = crypto.Secret.from_file(data, name)
    await delete_quietly(message)

    needed = crypto.payload_size(context.user_data["secret"])
    if context.user_data["carrier"] == "text" and needed > stego_text.capacity(""):
        context.user_data.clear()
        await message.chat.send_message(
            f"That secret is too big to hide in a text message ({needed} bytes encrypted; "
            f"a Telegram message holds at most {stego_text.capacity('')}). "
            "It was removed. Start again with /hide and choose <b>Image</b> or <b>Audio</b>.",
            parse_mode=ParseMode.HTML,
        )
        return ConversationHandler.END

    prompts = {
        "text": "Now send the <b>cover text</b>: an ordinary sentence to hide the secret in.",
        "image": "Now send the <b>cover image</b> (photo or file). The result will be a PNG.",
        "audio": "Now send the <b>cover audio</b> as a <b>.wav</b> file.",
    }
    await message.chat.send_message(
        "Secret received and removed from the chat.\n\n" + prompts[context.user_data["carrier"]],
        parse_mode=ParseMode.HTML,
    )
    return GET_COVER


async def hide_get_cover(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.message
    carrier = context.user_data["carrier"]

    if carrier == "text":
        if not message.text:
            await message.reply_text("Send the cover as a text message.")
            return GET_COVER
        needed = crypto.payload_size(context.user_data["secret"])
        if needed > stego_text.capacity(message.text):
            await message.reply_text(
                "That cover is too long: together with the hidden data it would exceed "
                "Telegram's 4096-character message limit. Send a shorter sentence."
            )
            return GET_COVER
        context.user_data["cover"] = message.text

    elif carrier == "image":
        if message.photo:  # a compressed photo is fine as a cover
            tg_file = await message.photo[-1].get_file()
            context.user_data["cover"] = bytes(await tg_file.download_as_bytearray())
        else:
            downloaded = await download(message)
            if downloaded is None:
                await message.reply_text("Send an image.")
                return GET_COVER
            context.user_data["cover"] = downloaded[0]

    else:
        downloaded = await download(message)
        if downloaded is None or not downloaded[1].lower().endswith(".wav"):
            await message.reply_html("Send a <b>.wav</b> file. " + SEND_AS_FILE)
            return GET_COVER
        context.user_data["cover"] = downloaded[0]

    await message.reply_text(
        f"Send a password (at least {crypto.MIN_PASSWORD_LENGTH} characters, letters and numbers). "
        "The receiver needs the same one."
    )
    return GET_PASSWORD


async def hide_get_password(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.message
    password = message.text
    chat = message.chat
    await delete_quietly(message)

    problem = crypto.check_password(password)
    if problem:
        await chat.send_message(f"Password too weak. {problem} Send another one.")
        return GET_PASSWORD

    data = context.user_data
    status = await chat.send_message("Encrypting and hiding…")
    try:
        payload = await asyncio.to_thread(crypto.encrypt, data["secret"], password)

        if data["carrier"] == "text":
            result = stego_text.hide(data["cover"], payload)
            await status.edit_text("Done. Forward the next message — it looks like normal text.")
            await chat.send_message(result)
        elif data["carrier"] == "image":
            png = await asyncio.to_thread(stego_image.hide, data["cover"], payload)
            await status.edit_text("Done.")
            await chat.send_document(InputFile(io.BytesIO(png), filename=neutral_name("image")))
        else:
            wav = await asyncio.to_thread(stego_audio.hide, data["cover"], payload)
            await status.edit_text("Done.")
            await chat.send_document(InputFile(io.BytesIO(wav), filename=neutral_name("audio")))

        await chat.send_message(FORWARD_TIP, parse_mode=ParseMode.HTML)
    except CapacityError as exc:
        await status.edit_text(f"The cover is too small. {exc} Start again with /hide and a bigger cover.")
    except Exception:  # noqa: BLE001
        log.exception("hide failed")
        await status.edit_text("Something went wrong. Start again with /hide.")
    finally:
        data.clear()
    return ConversationHandler.END


# ---------------------------------------------------------------- /reveal

async def reveal_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_html("Send or forward the text, PNG or WAV to reveal.\n" + SEND_AS_FILE)
    return GET_STEGO


async def reveal_get_stego(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.message
    if message.photo or message.voice:
        await message.reply_html("That was compressed by Telegram, so the hidden data is gone. " + SEND_AS_FILE)
        return GET_STEGO

    try:
        if message.text:
            payload = stego_text.extract(message.text)
        else:
            downloaded = await download(message)
            if downloaded is None:
                return GET_STEGO
            data, name = downloaded
            extract = stego_audio.extract if name.lower().endswith(".wav") else stego_image.extract
            payload = await asyncio.to_thread(extract, data)
        if not payload.startswith(crypto.MAGIC):
            raise ValueError("no Bongkob header")
    except Exception:  # noqa: BLE001 - any parsing failure means nothing hidden
        await message.reply_text("No hidden Bongkob data found. Send another one, or /cancel.")
        return GET_STEGO

    context.user_data["payload"] = payload
    await message.reply_text("Hidden data found. Send the password.")
    return GET_REVEAL_PASSWORD


async def reveal_get_password(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.message
    password = message.text
    chat = message.chat
    await delete_quietly(message)

    try:
        secret = await asyncio.to_thread(crypto.decrypt, context.user_data["payload"], password)
    except crypto.DecryptionError:
        await chat.send_message("Wrong password, or the data was modified. Try again, or /cancel.")
        return GET_REVEAL_PASSWORD

    if secret.kind == crypto.KIND_TEXT:
        shown = await chat.send_message(f"Secret message:\n\n{secret.text}")
    else:
        shown = await chat.send_document(InputFile(io.BytesIO(secret.data), filename=secret.name))
    notice = await chat.send_message(f"This will be deleted in {REVEAL_TTL_SECONDS} seconds.")
    context.application.create_task(delete_later([shown, notice], REVEAL_TTL_SECONDS))

    context.user_data.clear()
    return ConversationHandler.END


# ---------------------------------------------------------------- wiring

def build_application(config: Config) -> Application:
    app = (
        Application.builder()
        .token(config.bot_token)
        .concurrent_updates(True)
        .connect_timeout(30)          # generous timeouts for slow networks and large files
        .read_timeout(30)
        .write_timeout(30)
        .get_updates_read_timeout(30)
        .build()
    )

    text = filters.TEXT & ~filters.COMMAND
    files = filters.Document.ALL | filters.AUDIO
    anything = text | files | filters.PHOTO | filters.VOICE

    conversation = ConversationHandler(
        entry_points=[CommandHandler("hide", hide_start), CommandHandler("reveal", reveal_start)],
        states={
            CHOOSE_CARRIER: [CallbackQueryHandler(hide_choose_carrier, pattern="^(text|image|audio)$")],
            GET_SECRET: [MessageHandler(text | files, hide_get_secret)],
            GET_COVER: [MessageHandler(anything, hide_get_cover)],
            GET_PASSWORD: [MessageHandler(text, hide_get_password)],
            GET_STEGO: [MessageHandler(anything, reveal_get_stego)],
            GET_REVEAL_PASSWORD: [MessageHandler(text, reveal_get_password)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(conversation)
    return app