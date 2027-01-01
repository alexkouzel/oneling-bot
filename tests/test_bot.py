import asyncio
import json
from functools import wraps

import httpcore
from sqlalchemy import text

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
    assert me.texts == [f"<b>{name}</b>\n&lt;{name}&gt;\n\nJa.\nYes." for name in ["gezellig", "omdat"]]


def test_several_meanings():
    meanings = [
        teacher.Meaning(meaning="couch", example="Ik zit op de bank.", example_translation="I'm on the couch."),
        teacher.Meaning(meaning="bank", example="De bank is dicht.", example_translation="The bank is closed."),
    ]
    assert teacher.Item(name="de bank", meanings=meanings, note="Let op.").explanation == (
        "1. couch\nIk zit op de bank.\nI'm on the couch.\n\n2. bank\nDe bank is dicht.\nThe bank is closed.\n\nLet op."
    )


@runs
async def test_suggest(chat, claude):
    me = chat()
    await me.write("gezellig, omdat")
    await me.press("Delete", me.messages[0])
    await me.write("/suggest")
    assert json.loads(claude.asked[-1]) == ["gezellig", "omdat"]
    assert names() == ["omdat", "fiets"]  # what I deleted doesn't come back
    assert "Delete" in me.buttons(me.messages[-1])


@runs
async def test_suggest_ends_practice(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    await me.write("good answer")
    await me.write("/suggest")
    assert any(text.startswith("Done: 1 of 1") for text in me.texts)
    await me.write("c")
    assert "c" in names()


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
async def test_delete_and_undo(chat, claude):
    me = chat()
    await me.write("gezellig, omdat")
    memory.grade(1, memory.to_practise(1, 1)[0], "easy", "")
    before = me.texts[0], sorted(str(item.card) for item in memory.to_practise(1, 2))
    await me.press("Delete", me.messages[0])
    assert names() == ["omdat"]
    assert me.texts[0].startswith("<b>gezellig</b> was deleted.")
    await me.press("Undo")
    assert (me.texts[0], sorted(str(item.card) for item in memory.to_practise(1, 2))) == before
    await me.press("Delete", me.messages[0])
    assert names() == ["omdat"]


@runs
async def test_sending_something_deleted_brings_it_back(chat, claude):
    me = chat()
    await me.write("gezellig")
    await me.press("Delete")
    await me.write("gezellig")
    assert names() == ["gezellig"] and "Delete" in me.buttons(me.messages[-1])


@runs
async def test_a_database_from_before_undo(chat, claude):
    me = chat()
    await me.write("gezellig")
    with memory.engine.begin() as db:
        db.execute(text("ALTER TABLE items DROP COLUMN deleted"))
    memory.set_up()
    memory.set_up()
    assert names() == ["gezellig"]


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
    message = dict(me.messages[0])
    for button in "Delete", "Undo":
        await friend.press(button, {**message, "reply_markup": {"inline_keyboard": [[{"text": button, "callback_data": f"{button.lower()}_1"}]]}})
        assert me.messages[0] == message
    await friend.write("/practice")
    assert names() == ["gezellig"]
    assert "Nothing to practice" in friend.texts[-1]


@runs
async def test_practice(chat, claude):
    me = chat()
    await me.write("a, b, c, d")
    await me.write("/practice")
    assert not any("One moment" in text for text in me.texts)
    assert me.texts[-1] == "<b>1 of 3</b>\ntask for a"
    await me.write("good answer")
    assert me.texts[-2:] == ["✅ feedback\nreaction", "<b>2 of 3</b>\ntask for b"]
    await me.press("I don't know")
    assert me.texts[-2:] == ["❌ <b>solution for b</b>", "<b>3 of 3</b>\ntask for c"]
    await me.write("hard answer")
    assert me.texts[-2] == "🟡 <b>answer</b>\nfeedback"
    assert me.texts[-1].startswith("Done: 1 of 3 right.")
    await me.press("I was right")
    assert me.texts[-1].startswith("Done: 2 of 3 right.")
    assert names()[:2] == ["d", "b"]  # the new one first, then what I knew least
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
    await me.press("Stop")
    assert me.texts[-1].startswith("Done: 1 of 1 right.")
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
    assert me.texts[-1] == "<b>2 of 3</b>\ntask for b"
    assert "I don't know" not in me.buttons(me.telegram.messages[first["message_id"]])


@runs
async def test_practice_ends_after_an_hour(chat, claude, monkeypatch):
    monkeypatch.setattr(bot, "PAUSE", 1)
    me = chat()
    await me.app.job_queue.start()
    await me.write("a, b")
    await me.write("/practice")
    await asyncio.sleep(0.6)
    await me.write("good answer")
    await asyncio.sleep(0.6)
    assert me.texts[-1] == "<b>2 of 2</b>\ntask for b"  # the hour starts again with each answer
    await asyncio.sleep(0.6)
    assert me.texts[-1].endswith("<i>Practice ended.</i>") and not me.buttons(me.messages[-1])
    await me.write("c")
    assert "c" in names()


@runs
async def test_one_task_has_no_number(chat, claude):
    me = chat()
    await me.write("a")
    await me.write("/practice")
    assert me.texts[-1] == "task for a"
    await me.press("Stop")
    assert me.texts[-1].startswith("Send me something new")


@runs
async def test_translation_of_a_task_is_hidden(chat, claude):
    me = chat()
    await me.write("gezellig")
    await me.write("/practice")
    assert me.texts[-1] == "task for gezellig\n<tg-spoiler>&lt;English&gt;</tg-spoiler>"


@runs
async def test_no_delete_while_practicing(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    await me.write("hard answer")
    assert me.buttons(me.messages[-2]).keys() == {"I was right"}


@runs
async def test_corrected_messages_are_ignored(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    await me.write("good answer")
    await me.correct("forgot answer")
    assert me.texts[-1] == "<b>2 of 2</b>\ntask for b"


@runs
async def test_practice_goes_on_if_a_task_was_deleted(chat, claude):
    me = chat()
    await me.write("a, b")
    await me.write("/practice")
    me.telegram.messages.clear()
    await me.write("good answer")
    assert me.texts[-1] == "<b>2 of 2</b>\ntask for b"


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
    assert "Done: 1 of 1" in me.texts[-1] and not teacher.failed


@runs
async def test_tasks_are_written_at_the_same_time(chat, claude):
    me = chat()
    await me.write("a, b, c")
    await me.write("/practice")
    assert claude.most_busy == 3


@runs
async def test_practice_does_not_start_if_claude_fails(chat, claude):
    me = chat()
    await me.write("a, b")
    claude.down = True
    await me.write("/practice")
    assert "try again" in me.texts[-1] and not any("One moment" in text for text in me.texts)
    claude.down = False
    await me.write("c")
    assert "c" in names()


@runs
async def test_the_next_task_knows_the_last_one(chat, claude):
    me = chat()
    await me.write("a")
    for _ in range(2):
        await me.write("/practice")
        await me.write("good answer")
    first, second = [json.loads(message) for message in claude.asked if "last_task" in message]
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
