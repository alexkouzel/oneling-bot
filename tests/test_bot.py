import asyncio
import json
from functools import wraps

import httpcore

import bot
import memory
import teacher


def runs(test):
    @wraps(test)
    def run(*args, **kwargs):
        asyncio.run(test(*args, **kwargs))
    return run


def names(user=1):
    return [item.name for item in memory.to_practise(user, 100)]


@runs
async def test_what_i_send_is_saved(chat, claude):
    me = chat()
    await me.write("gezellig, omdat")
    assert names() == ["gezellig", "omdat"]
    assert me.texts == ["<b>gezellig</b>\nabout &lt;gezellig&gt;", "<b>omdat</b>\nabout &lt;omdat&gt;"]


@runs
async def test_sending_it_again_keeps_the_progress(chat, claude):
    me = chat()
    await me.write("gezellig")
    memory.grade(1, memory.to_practise(1, 1)[0], "easy", "")
    before = memory.to_practise(1, 1)[0].card
    await me.write("gezellig")
    assert [item.card for item in memory.to_practise(1, 100)] == [before]


@runs
async def test_nothing_to_learn_is_not_saved(chat, claude):
    me = chat()
    await me.write("hello")
    assert names() == []
    assert "nothing to learn" in me.texts[-1]


@runs
async def test_forget(chat, claude):
    me = chat()
    await me.write("gezellig, omdat")
    await me.press("Forget it", me.messages[0])
    assert names() == ["omdat"]
    assert me.texts[0] == "Forgotten."


@runs
async def test_strangers_are_ignored(chat, claude):
    stranger = chat(user=3)
    for text in "/start", "/practice", "gezellig":
        await stranger.write(text)
    assert stranger.messages == [] and claude.asked == []


@runs
async def test_users_only_touch_their_own_items(chat, claude):
    me, friend = chat(), chat(user=2)
    await me.write("gezellig")
    await friend.press("Forget it", me.messages[0])
    await friend.write("/practice")
    assert names() == ["gezellig"]
    assert "Nothing to practise" in friend.texts[-1]


@runs
async def test_practice(chat, claude):
    me = chat()
    await me.write("a, b, c, d")
    await me.write("/practice")
    assert me.texts[-1] == "<b>1/3</b>\ntask for a"
    await me.write("good answer")
    assert me.texts[-2:] == ["✅ feedback", "<b>2/3</b>\ntask for b"]
    await me.press("I don't know")
    assert me.texts[-2:] == ["❌ solution for b", "<b>3/3</b>\ntask for c"]
    await me.write("hard answer")
    assert me.texts[-1] == "That's all for now. Well done!"
    assert names() == ["d", "b", "c", "a"]  # the new one first, then what I knew least
    await me.write("e")
    assert "e" in names()


@runs
async def test_i_was_right_replaces_the_grade(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    await me.write("forgot answer")
    wrong = memory.to_practise(1, 2)[1].card
    await me.write("good answer")
    await me.press("I was right")
    a, b = sorted(memory.to_practise(1, 2), key=lambda item: item.name)
    assert a.card["stability"] == b.card["stability"] > wrong["stability"]


@runs
async def test_i_was_right_only_after_a_wrong_answer(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    await me.write("good answer")
    await me.press("I don't know")
    assert not any("I was right" in me.buttons(message) for message in me.messages)


@runs
async def test_stop(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    await me.write("good answer")
    await me.press("Stop here")
    await me.write("c")
    assert names() == ["b", "c", "a"]


@runs
async def test_old_buttons_do_nothing(chat, claude):
    me = chat()
    await me.write("a, b, c")
    await me.write("/practice")
    first = json.loads(json.dumps(me.messages[-1]))
    await me.press("I don't know", first)
    await me.press("I don't know", first)
    assert me.texts[-1] == "<b>2/3</b>\ntask for b"
    assert "I don't know" not in me.buttons(me.telegram.messages[first["message_id"]])


@runs
async def test_after_an_hour_a_message_is_something_new(chat, claude, monkeypatch):
    me = chat()
    await me.write("a")
    await me.write("/practice")
    monkeypatch.setattr(bot, "PAUSE", 0)
    await me.write("b")
    assert "b" in names()


@runs
async def test_corrected_messages_are_ignored(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    await me.write("good answer")
    await me.correct("forgot answer")
    assert me.texts[-1] == "<b>2/2</b>\ntask for b"


@runs
async def test_practice_goes_on_if_a_task_was_deleted(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    me.telegram.messages.clear()
    await me.write("good answer")
    assert me.texts[-1] == "<b>2/2</b>\ntask for b"


@runs
async def test_an_answer_can_be_sent_again_if_claude_fails(chat, claude):
    me = chat()
    await me.write("a")
    await me.write("/practice")
    claude.down = True
    await me.write("good answer")
    assert "try again" in me.texts[-1] and teacher.failed
    claude.down = False
    await me.write("good answer")
    assert "Well done" in me.texts[-1] and not teacher.failed


@runs
async def test_the_next_task_knows_the_last_one(chat, claude):
    me = chat()
    await me.write("a")
    for _ in range(2):
        await me.write("/practice")
        await me.write("good answer")
    first, second = [json.loads(message)[0] for message in claude.asked if message.startswith("[")]
    assert (first["last_task"], first["remembered_days"]) == ("", 0)
    assert second["last_task"] == "task for a" and second["remembered_days"] > 0


@runs
async def test_tries_again_if_telegram_is_unreachable(monkeypatch):
    tries = []

    async def connect(*_, **__):
        tries.append(1)
        if len(tries) < 3:
            raise httpcore.ConnectError()
        return httpcore.AsyncMockStream([b'HTTP/1.1 200 OK\r\nContent-Length: 25\r\n\r\n{"ok":true,"result":true}'])

    monkeypatch.setattr("httpcore._backends.auto.AutoBackend.connect_tcp", connect)
    async with bot.create().bot.request as request:
        assert await request.post("https://api.telegram.org/test") is True
    assert len(tries) == 3
