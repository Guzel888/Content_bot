# Telegram Content Bot

Личный Telegram-бот для генерации контента через Kimi/OpenRouter.

## Что умеет

- принимать текст, черновик или пример поста;
- переключать формат: Threads, Telegram, Instagram, карусель, Reels, адаптация примера;
- отправлять запрос в `moonshotai/kimi-k2.5`;
- возвращать готовый текст в Telegram;
- принимать voice-сообщения через Gemini Flash на OpenRouter, с fallback на OpenRouter Speech-to-Text.

## Запуск

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python bot.py
```

После запуска открой Telegram-бота и отправь `/start`.

## Защита доступа

1. Напиши боту `/whoami`.
2. Скопируй свой Telegram user ID.
3. Вставь его в `.env`:

```env
ALLOWED_TELEGRAM_USER_IDS=123456789
```

Если пользователей несколько, перечисли через запятую.

## Голосовые сообщения

Для расшифровки voice-сообщений используется OpenRouter audio input:

```env
OPENROUTER_AUDIO_MODEL=nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free
OPENROUTER_STT_MODEL=openai/whisper-large-v3
ENABLE_OPENROUTER_STT_FALLBACK=false
```

Telegram voice конвертируется в WAV через `ffmpeg`, чтобы Gemini audio input принимал файл стабильнее.

Если включить `ENABLE_OPENROUTER_STT_FALLBACK=true`, бот сможет использовать OpenRouter Speech-to-Text. Этот endpoint может вернуть `402 Payment Required`, если на OpenRouter нет подходящего баланса/оплаты.

## Запуск в облаке

Если не хочешь ставить Python на компьютер, бот можно запустить на Railway, Render или VPS. Для облака нужны переменные окружения:

```env
TELEGRAM_BOT_TOKEN=...
OPENROUTER_API_KEY=...
KIMI_MODEL=moonshotai/kimi-k2.5
FALLBACK_TEXT_MODEL=openrouter/owl-alpha
OPENROUTER_AUDIO_MODEL=nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free
OPENROUTER_STT_MODEL=openai/whisper-large-v3
ENABLE_OPENROUTER_STT_FALLBACK=false
ALLOWED_TELEGRAM_USER_IDS=
```

Команда запуска:

```bash
python bot.py
```

## Команды

- `/threads`
- `/telegram`
- `/instagram` или `/insta`
- `/carousel`
- `/reels`
- `/rewrite`
- `/status`

## Важно по ключам

Ключи из `.env` не попадают в git благодаря `.gitignore`. Если ключи были отправлены в чат, лучше перевыпустить их перед боевым использованием.
