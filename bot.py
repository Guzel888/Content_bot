import asyncio
import base64
import os
import subprocess
import tempfile
from pathlib import Path

import requests
from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from prompts import BRAND_PROFILE, FORMAT_LABELS, FORMAT_PROMPTS


load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
KIMI_MODEL = os.getenv("KIMI_MODEL", "moonshotai/kimi-k2.5").strip()
FALLBACK_TEXT_MODEL = os.getenv("FALLBACK_TEXT_MODEL", "openrouter/owl-alpha").strip()
OPENROUTER_AUDIO_MODEL = os.getenv(
    "OPENROUTER_AUDIO_MODEL",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
).strip()
OPENROUTER_STT_MODEL = os.getenv("OPENROUTER_STT_MODEL", "openai/whisper-large-v3").strip()
ENABLE_OPENROUTER_STT_FALLBACK = os.getenv("ENABLE_OPENROUTER_STT_FALLBACK", "false").strip().lower() in {
    "1",
    "true",
    "yes",
}

ALLOWED_USER_IDS = {
    int(user_id.strip())
    for user_id in os.getenv("ALLOWED_TELEGRAM_USER_IDS", "").split(",")
    if user_id.strip().isdigit()
}

DEFAULT_FORMAT = "telegram"


def ensure_config() -> None:
    missing = []
    if not TELEGRAM_BOT_TOKEN:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not OPENROUTER_API_KEY:
        missing.append("OPENROUTER_API_KEY")
    if missing:
        raise RuntimeError(f"Missing required env vars: {', '.join(missing)}")


def is_allowed(update: Update) -> bool:
    if not ALLOWED_USER_IDS:
        return True
    user = update.effective_user
    return bool(user and user.id in ALLOWED_USER_IDS)


async def guard(update: Update) -> bool:
    if is_allowed(update):
        return True
    if update.effective_message:
        await update.effective_message.reply_text("У этого бота закрытый доступ.")
    return False


def format_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton("Threads", callback_data="format:threads"),
            InlineKeyboardButton("Telegram", callback_data="format:telegram"),
        ],
        [
            InlineKeyboardButton("Instagram", callback_data="format:instagram"),
            InlineKeyboardButton("Карусель", callback_data="format:carousel"),
        ],
        [
            InlineKeyboardButton("Reels", callback_data="format:reels"),
            InlineKeyboardButton("Переделать", callback_data="format:rewrite"),
        ],
        [
            InlineKeyboardButton("Хуки", callback_data="format:hooks"),
            InlineKeyboardButton("Байты", callback_data="format:bait"),
        ],
        [
            InlineKeyboardButton("Идеи", callback_data="format:ideas"),
            InlineKeyboardButton("План", callback_data="format:contentplan"),
        ],
    ]
    return InlineKeyboardMarkup(rows)


def get_selected_format(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("format", DEFAULT_FORMAT)


def set_selected_format(context: ContextTypes.DEFAULT_TYPE, content_format: str) -> None:
    context.user_data["format"] = content_format


def build_messages(content_format: str, user_text: str) -> list[dict[str, str]]:
    format_prompt = FORMAT_PROMPTS.get(content_format, FORMAT_PROMPTS[DEFAULT_FORMAT])
    return [
        {
            "role": "system",
            "content": f"{BRAND_PROFILE}\n\n{format_prompt}".strip(),
        },
        {
            "role": "user",
            "content": user_text.strip(),
        },
    ]


def ask_openrouter_chat(model: str, content_format: str, user_text: str) -> str:
    response = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://local-content-bot",
            "X-Title": "Telegram Content Assistant",
        },
        json={
            "model": model,
            "messages": build_messages(content_format, user_text),
            "temperature": 0.75,
            "max_tokens": 3500,
        },
        timeout=90,
    )
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"].strip()


def ask_kimi(content_format: str, user_text: str) -> str:
    try:
        return ask_openrouter_chat(KIMI_MODEL, content_format, user_text)
    except requests.HTTPError as exc:
        response = exc.response
        if response is not None and response.status_code == 402 and FALLBACK_TEXT_MODEL:
            fallback_result = ask_openrouter_chat(FALLBACK_TEXT_MODEL, content_format, user_text)
            return (
                f"Основная модель {KIMI_MODEL} сейчас недоступна из-за оплаты OpenRouter, "
                f"поэтому я использовала запасную модель {FALLBACK_TEXT_MODEL}.\n\n"
                f"{fallback_result}"
            )
        raise


def convert_audio_to_wav(input_path: Path) -> Path:
    output_path = input_path.with_suffix(".wav")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            str(output_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    return output_path


def transcribe_audio_with_openrouter_chat(path: Path, audio_format: str) -> str:
    audio_base64 = base64.b64encode(path.read_bytes()).decode("ascii")
    response = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://local-content-bot",
            "X-Title": "Telegram Content Assistant",
        },
        json={
            "model": OPENROUTER_AUDIO_MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Расшифруй это голосовое сообщение на русском языке. "
                                "Верни только точный текст расшифровки, без комментариев и Markdown."
                            ),
                        },
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": audio_base64,
                                "format": audio_format,
                            },
                        },
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": 2000,
        },
        timeout=120,
    )
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"].strip()


def transcribe_audio_with_openrouter_stt(path: Path) -> str:
    audio_base64 = base64.b64encode(path.read_bytes()).decode("ascii")
    response = requests.post(
        "https://openrouter.ai/api/v1/audio/transcriptions",
        headers={
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://local-content-bot",
            "X-Title": "Telegram Content Assistant",
        },
        json={
            "model": OPENROUTER_STT_MODEL,
            "language": "ru",
            "input_audio": {
                "data": audio_base64,
                "format": "ogg",
            },
            "temperature": 0,
        },
        timeout=120,
    )
    response.raise_for_status()
    data = response.json()
    text = data.get("text", "").strip()
    if not text:
        raise RuntimeError(f"OpenRouter не вернул расшифровку: {data}")
    return text


def transcribe_audio(path: Path) -> str:
    primary_error = None
    try:
        wav_path = convert_audio_to_wav(path)
        text = transcribe_audio_with_openrouter_chat(wav_path, "wav")
        if text:
            return text
    except Exception as exc:
        primary_error = exc

    if ENABLE_OPENROUTER_STT_FALLBACK:
        return transcribe_audio_with_openrouter_stt(path)

    raise RuntimeError(
        "Не получилось расшифровать голос через Gemini audio. "
        "Fallback OpenRouter STT выключен, потому что он может требовать оплату. "
        f"Подробность: {primary_error}"
    )


async def send_long_message(update: Update, text: str) -> None:
    message = update.effective_message
    if not message:
        return
    chunks = [text[i : i + 3900] for i in range(0, len(text), 3900)]
    for chunk in chunks:
        await message.reply_text(chunk)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    set_selected_format(context, DEFAULT_FORMAT)
    await update.message.reply_text(
        "Готова. Выбери формат, затем пришли текст, идею, черновик или пример для адаптации.",
        reply_markup=format_keyboard(),
    )


async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    await update.message.reply_text(f"Твой Telegram user ID: {update.effective_user.id}")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    content_format = get_selected_format(context)
    await update.message.reply_text(
        f"Формат: {FORMAT_LABELS[content_format]}\n"
        f"Модель: {KIMI_MODEL}\n"
        f"Запасная текстовая модель: {FALLBACK_TEXT_MODEL}\n"
        f"Голосовые: OpenRouter audio ({OPENROUTER_AUDIO_MODEL}), "
        f"fallback STT: {'включен' if ENABLE_OPENROUTER_STT_FALLBACK else 'выключен'}",
        reply_markup=format_keyboard(),
    )


async def select_format(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    query = update.callback_query
    await query.answer()
    content_format = query.data.split(":", 1)[1]
    set_selected_format(context, content_format)
    await query.edit_message_text(
        f"Формат выбран: {FORMAT_LABELS[content_format]}.\nТеперь пришли материал.",
        reply_markup=format_keyboard(),
    )


async def command_format(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    command = update.message.text.split()[0].lstrip("/")
    aliases = {"insta": "instagram"}
    content_format = aliases.get(command, command)
    set_selected_format(context, content_format)
    await update.message.reply_text(
        f"Формат выбран: {FORMAT_LABELS[content_format]}. Пришли материал.",
        reply_markup=format_keyboard(),
    )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    content_format = get_selected_format(context)
    user_text = update.message.text or update.message.caption or ""
    if not user_text.strip():
        await update.message.reply_text("Пришли текстом задачу, черновик или пример.")
        return

    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        result = await asyncio.to_thread(ask_kimi, content_format, user_text)
    except Exception as exc:
        await update.message.reply_text(f"Не получилось получить ответ от модели: {exc}")
        return
    await send_long_message(update, result)


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    await update.message.chat.send_action(ChatAction.TYPING)

    try:
        voice_file = await update.message.voice.get_file()
        with tempfile.TemporaryDirectory() as tmpdir:
            audio_path = Path(tmpdir) / "voice.ogg"
            await voice_file.download_to_drive(audio_path)
            transcript = await asyncio.to_thread(transcribe_audio, audio_path)
        await update.message.reply_text(f"Расшифровка:\n{transcript}")
        content_format = get_selected_format(context)
        result = await asyncio.to_thread(ask_kimi, content_format, transcript)
    except Exception as exc:
        await update.message.reply_text(str(exc))
        return

    await send_long_message(update, result)


async def handle_photo_or_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    caption = update.message.caption or ""
    if caption.strip():
        await handle_text(update, context)
        return
    await update.message.reply_text(
        "Я вижу файл/картинку, но в этой версии анализирую только текст. "
        "Добавь подпись с задачей или пришли текст примера отдельным сообщением."
    )


def main() -> None:
    ensure_config()
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("whoami", whoami))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(
        CommandHandler(
            [
                "threads",
                "telegram",
                "instagram",
                "insta",
                "carousel",
                "reels",
                "rewrite",
                "hooks",
                "bait",
                "ideas",
                "contentplan",
            ],
            command_format,
        )
    )
    app.add_handler(CallbackQueryHandler(select_format, pattern=r"^format:"))
    app.add_handler(MessageHandler(filters.VOICE, handle_voice))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.ALL, handle_photo_or_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
