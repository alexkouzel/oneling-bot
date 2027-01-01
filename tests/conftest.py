import asyncio
import json
import os
import sys
from datetime import datetime, timezone

import pytest

os.environ.update(TELEGRAM_BOT_TOKEN="1:test", TELEGRAM_USERS="1,2", ANTHROPIC_API_KEY="test", TASKS="3")
sys.path.insert(0, os.environ.get("APP", "/app"))

import anthropic
import bot
import memory
import teacher
from telegram import Update, User
from telegram.request import HTTPXRequest


@pytest.fixture(autouse=True)
def database():
    memory.set_up()
    yield
    memory.Base.metadata.drop_all(memory.engine)


class Claude:
    """Answers like Claude would. What the user sends is judged by its first word, such as "good"."""

    def __init__(self):
        self.down = False
        self.asked = []
        self.busy = self.most_busy = 0

    async def parse(self, system, messages, output_format, **_):
        if self.down:
            raise anthropic.APIConnectionError(request=None)
        message = messages[0]["content"]
        self.asked.append(message)
        self.busy += 1
        self.most_busy = max(self.busy, self.most_busy)
        await asyncio.sleep(0)  # lets other requests start
        self.busy -= 1
        if output_format is teacher.Items:
            names = [name for name in message.split(", ") if name != "hello"]
            if teacher.SUGGEST in system:
                names = ["gezellig", "omdat", "fiets"]
            answer = teacher.Items(items=[
                teacher.Item(name=name, meanings=[teacher.Meaning(meaning=f"<{name}>", example="Ja.", example_translation="Yes.")], note="")
                for name in names
            ])
        elif output_format is teacher.Task:
            name = json.loads(message)["name"]
            answer = teacher.Task(
                ideas=[], task=f"task for {name}", translation="<English>" if name == "gezellig" else "", solution=f"solution for {name}", reason="",
            )
        else:
            grade = json.loads(message)["answer"].split()[0]
            good = grade == "good"
            answer = teacher.Judgement(
                grade=grade, right_answer="" if good else "answer", feedback="feedback", reaction="reaction" if good else "",
            )
        return type("Response", (), {"stop_reason": "end_turn", "parsed_output": answer})


@pytest.fixture
def claude(monkeypatch):
    claude = Claude()
    monkeypatch.setattr(teacher, "claude", type("Client", (), {"messages": claude}))
    return claude


class Chat:
    """One user in Telegram, who sees the messages of the bot and presses their buttons."""

    def __init__(self, app, telegram, user):
        self.app, self.telegram, self.user = app, telegram, user

    @property
    def messages(self):
        return [message for message in self.telegram.messages.values() if message["chat"]["id"] == self.user]

    @property
    def texts(self):
        return [message["text"] for message in self.messages]

    def buttons(self, message):
        rows = (message.get("reply_markup") or {}).get("inline_keyboard", [])
        return {button["text"]: button["callback_data"] for row in rows for button in row}

    async def update(self, **what):
        await self.app.process_update(Update.de_json({"update_id": 1, **what}, self.app.bot))

    def message(self, text):
        entities = [{"type": "bot_command", "offset": 0, "length": len(text)}] if text.startswith("/") else []
        return {**self.telegram.message(self.user, text), "from": self.person, "entities": entities}

    @property
    def person(self):
        return {"id": self.user, "is_bot": False, "first_name": "Test"}

    async def write(self, text):
        await self.update(message=self.message(text))

    async def correct(self, text):
        await self.update(edited_message=self.message(text))

    async def press(self, button, message=None):
        message = message or next(message for message in reversed(self.messages) if button in self.buttons(message))
        data = self.buttons(message)[button]
        await self.update(callback_query={"id": "1", "from": self.person, "chat_instance": "1", "message": message, "data": data})


class Telegram:
    def __init__(self):
        self.messages = {}
        self.last_id = 0

    def message(self, chat, text):
        self.last_id += 1
        date = int(datetime.now(timezone.utc).timestamp())
        return {"message_id": self.last_id, "date": date, "chat": {"id": chat, "type": "private"}, "text": text}

    async def request(self, url, method, request_data=None, **__):
        action = url.rsplit("/", 1)[1]
        given = request_data.parameters if request_data else {}
        result = True
        if action == "sendMessage":
            result = self.message(given["chat_id"], given["text"])
            self.messages[result["message_id"]] = result
        elif action == "deleteMessage":
            self.messages.pop(given["message_id"], None)
        elif action.startswith("editMessage"):
            if given["message_id"] not in self.messages:
                return 400, json.dumps({"ok": False, "error_code": 400, "description": "Bad Request: message to edit not found"}).encode()
            result = self.messages[given["message_id"]]
            result.pop("reply_markup", None)
            result["text"] = given.get("text", result["text"])
        if given.get("reply_markup"):
            result["reply_markup"] = given["reply_markup"]
        return 200, json.dumps({"ok": True, "result": result}).encode()


@pytest.fixture
def chat(monkeypatch):
    """Starts a chat with the bot, such as chat(user=2)."""
    telegram = Telegram()
    monkeypatch.setattr(HTTPXRequest, "do_request", telegram.request)
    app = bot.create()
    app._initialized = True
    app.bot._bot_user = User(1, "Oneling", True, username="oneling")
    return lambda user=1: Chat(app, telegram, user)
