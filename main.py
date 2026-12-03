"""
This is a super basic Telegram bot that runs on Groq. Previously, it runs on llama-3.1-8b-instant but it got deprecated
(now you know how long this bot's sitting in my device! :D), so here comes OpenAI, as Groq recommends!

To run (as a Powershell user here's your Powershell manual):
1. Run `uvicorn main:app --reload` in one terminal.
2. Run `ngrok http 8000` in a second terminal.
3. And if you haven't registered a webhook yet, open a third terminal and go 
`curl.exe -X POST "https://api.telegram.org/botYOUR_BOT_TOKEN/setWebhook" -d "url=YOUR_NGROK_URL/webhook"`.
Don't forget to replace YOUR_BOT_TOKEN from @BotFather and YOUR_NGROK_URL from the second terminal!

Features: It supports group and private chats - only those you've configured! It's a great security
precaution and I encourage you to use that, too. And of course, it supports formatting - both in chat and the logs in terminal!
"""

import html
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request

load_dotenv(Path(__file__).parent / ".env")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

ALLOWED_CHAT_IDS = {
    chat_id.strip()
    for chat_id in os.getenv("ALLOWED_CHAT_IDS", "").split(",")
    if chat_id.strip()
}

ALLOWED_USER_IDS = {
    user_id.strip()
    for user_id in os.getenv("ALLOWED_USER_IDS", "").split(",")
    if user_id.strip()
}

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("Missing TELEGRAM_BOT_TOKEN")

if not GROQ_API_KEY:
    raise RuntimeError("Missing GROQ_API_KEY")

TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

bot_username = None
bot_id = None


def pretty(data) -> str:
    """Returns readable, indented JSON for console logging."""
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Checks that the bot is working and remembers its name and ID."""
    global bot_username, bot_id

    async with httpx.AsyncClient() as client:
        response = await client.get(f"{TELEGRAM_API}/getMe")
        data = response.json()

    print("\nGETME RESPONSE:")
    print(pretty(data), "\n")

    if not data.get("ok"):
        raise RuntimeError(f"Telegram init failed: {data}")

    bot_username = data["result"]["username"]
    bot_id = data["result"]["id"]

    print(f"Bot ready: @{bot_username} (ID: {bot_id})\n")

    yield

    print("\nShutting down bot...\n")


app = FastAPI(lifespan=lifespan)


async def ask_ai(prompt: str) -> str:
    """Sends a message to the AI via API and returns its reply."""
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": "openai/gpt-oss-20b",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a very helpful bot yet you talk too much - like a golden retriever!. "
                            "Be self-conscious yet pretend to be a human! "
                            "Use Telegram-compatible HTML formatting only when it sounds natural to do so. "
                            "Use real HTML tags for formatting, such as <b>example</b>. "
                            "Only escape literal <, >, and & characters that are part of the user-visible text, using &lt;, &gt;, and &amp;. "
                            "Never escape the HTML formatting tags themselves. "
                            "Keep replies concise. Use British English."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.7,
            },
        )

    data = response.json()

    print("\nGROQ RESPONSE:")
    print(pretty(data), "\n")

    if not response.is_success or "error" in data:
        error_message = data.get("error", {}).get("message", "Unknown AI error")
        return f"Help me! AI error: {error_message}"

    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        print("Could not read the AI response:")
        print(pretty(data))
        return "Help me! I couldn't read my own response!"


async def send_telegram_message(chat_id: int, text: str) -> None:
    """Sends a message to a Telegram chat."""
    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"{TELEGRAM_API}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text[:4096],
                "parse_mode": "HTML",
            },
        )

        data = response.json()

        print("TELEGRAM SEND RESPONSE:")
        print(pretty(data), "\n")

        if data.get("ok"):
            return

        print(f"Formatted message failed: {data.get('description')}")

        fallback_response = await client.post(
            f"{TELEGRAM_API}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": html.escape(text)[:4096],
            },
        )

        print("TELEGRAM FALLBACK RESPONSE:")
        print(pretty(fallback_response.json()))


@app.post("/webhook")
async def telegram_webhook(request: Request):
    """
    Listens for Telegram messages and replies when someone replies to / mentions the bot
    in an .env-verified group. It also responds when someone .env-verified PMs the bot.
    """
    try:
        update = await request.json()
    except Exception as error:
        print("\nCould not read Telegram update:", error)
        return {"ok": True}

    print("\nTELEGRAM UPDATE:")
    print(pretty(update))

    message = update.get("message") or update.get("edited_message")

    if not message:
        print("\nNo message in this Telegram update")
        return {"ok": True}

    chat = message.get("chat", {})
    chat_id = chat.get("id")
    chat_type = chat.get("type")
    sender_id = message.get("from", {}).get("id")
    text = message.get("text") or message.get("caption", "")

    print("\nCHAT TYPE:", chat_type)
    print("CHAT ID:", chat_id)
    print("SENDER ID:", sender_id)
    print("TEXT:", text)

    if not chat_id or not text:
        print("No chat ID or text; not replying\n")
        return {"ok": True}

    chat_is_allowed = False

    if chat_type == "private":
        chat_is_allowed = str(sender_id) in ALLOWED_USER_IDS


        if chat_is_allowed:
            print("Replying: allowed private-chat user")
        else:
            print("\nIgnoring: private chat from unauthorized user\n")

    elif chat_type in {"group", "supergroup", "channel"}:
        chat_is_allowed = str(chat_id) in ALLOWED_CHAT_IDS

        if chat_is_allowed:
            print("\nReplying: allowed chat")
        else:
            print("\nIgnoring: unauthorized chat\n")

    else:
        print("\nIgnoring: unsupported chat type\n")

    if not chat_is_allowed:
        return {"ok": True}

    should_reply = False

    reply = message.get("reply_to_message")
    if reply and reply.get("from", {}).get("id") == bot_id:
        should_reply = True
        print("Replying: user replied to the bot")

    if bot_username and f"@{bot_username}" in text:
        should_reply = True
        print("Replying: bot was mentioned")

    print("SHOULD REPLY:", should_reply, "\n")

    if not should_reply:
        return {"ok": True}

    prompt = text.replace(f"@{bot_username}", "").strip()

    if not prompt:
        await send_telegram_message(chat_id, "Hi, I'm gpt-oss-20b! Let's talk something!")
        return {"ok": True}

    try:
        ai_response = await ask_ai(prompt)
    except Exception as error:
        print("AI request failed:", error)
        ai_response = "Sorry, I couldn't process that right now! The rate limits are saying hi again..."

    await send_telegram_message(chat_id, ai_response)

    return {"ok": True}
