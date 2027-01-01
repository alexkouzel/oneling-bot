import logging
from contextlib import suppress
from dataclasses import dataclass
from html import escape

from httpx import AsyncHTTPTransport
from prometheus_client import Gauge, start_http_server
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.constants import ChatAction
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, Job, MessageHandler, filters
from telegram.request import HTTPXRequest

import memory
import teacher
from settings import LANGUAGE, TASKS, TELEGRAM_BOT_TOKEN, TELEGRAM_USERS

PAUSE = 60 * 60  # practice ends after an hour without an answer

ICONS = {"forgot": "❌", "hard": "🟡", "good": "✅", "easy": "✅"}


@dataclass
class Practice:
    tasks: list  # pairs of an item and its task
    number: int = 0
    right: int = 0
    message: Message = None  # the current task, or the result at the end
    clock: Job = None


def buttons(**names):
    return InlineKeyboardMarkup([[InlineKeyboardButton(name, callback_data=data) for data, name in names.items()]])


async def send(update, text, reply_markup=None):
    return await update.effective_chat.send_message(text, parse_mode="HTML", reply_markup=reply_markup)


async def edit(message, text, reply_markup=None):
    with suppress(BadRequest):  # the message was deleted, or a button was pressed twice
        await message.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)


async def start(update, context):
    await send(
        update,
        f"Hi! Send me anything you want to learn in {LANGUAGE}: a word, an expression or a grammar rule.\n\n"
        "No idea? /suggest gives you something new. When you have time, /practice.",
    )


async def learn_or_answer(update, context):
    if "practice" in context.user_data:
        await answer(update, context)
    else:
        await learn(update)


# Learning

def item_message(item):
    return f"<b>{escape(item.name)}</b>\n{escape(item.explanation)}", buttons(**{f"delete_{item.id}": "Delete"})


async def learn(update):
    await update.effective_chat.send_action(ChatAction.TYPING)
    items = await teacher.understand(update.message.text)
    await save(update, items)
    if not items:
        await send(update, "I found nothing to learn in this. Can you say it differently?")


async def suggest(update, context):
    if "practice" in context.user_data:
        await stop(update, context)
    await update.effective_chat.send_action(ChatAction.TYPING)
    await save(update, await teacher.suggest(memory.names(update.effective_user.id)))


async def save(update, items):
    for item in items:
        await send(update, *item_message(memory.save(update.effective_user.id, item.name, item.explanation)))


async def delete_or_undo(update, item_id, deleted):
    item = memory.set_deleted(update.effective_user.id, item_id, deleted)
    if item and deleted:
        text = f"<b>{escape(item.name)}</b> was deleted.\nYou won't practice it anymore."
        await edit(update.callback_query.message, text, buttons(**{f"undo_{item.id}": "Undo"}))
    elif item:
        await edit(update.callback_query.message, *item_message(item))


# Practicing

async def practise(update, context):
    practice = end_practice(context)
    if practice:
        await edit(practice.message, task_text(practice))
    items = memory.to_practise(update.effective_user.id, TASKS)
    if not items:
        await send(update, "Nothing to practice yet. Send me something you want to learn, or /suggest.")
        return
    waiting = await send(update, "One moment, I'm writing your tasks.")
    try:
        context.user_data["practice"] = Practice(await teacher.write_tasks(items))
    finally:
        with suppress(BadRequest):  # already deleted
            await waiting.delete()
    context.user_data["graded"] = {}
    await show_task(update, context)


def task_text(practice):
    _, task = practice.tasks[practice.number]
    number = f"<b>{practice.number + 1} of {len(practice.tasks)}</b>\n" if len(practice.tasks) > 1 else ""
    translation = f"\n<tg-spoiler>{escape(task.translation)}</tg-spoiler>" if task.translation else ""  # hidden until tapped
    return number + escape(task.task) + translation


async def show_task(update, context):
    practice = context.user_data["practice"]
    practice.message = await send(update, task_text(practice), buttons(unknown="I don't know", stop="Stop"))
    start_clock(update, context)


def start_clock(update, context):
    practice = context.user_data["practice"]
    if practice.clock:
        practice.clock.schedule_removal()
    practice.clock = context.job_queue.run_once(time_is_up, PAUSE, user_id=update.effective_user.id)


async def time_is_up(context):
    practice = context.user_data.pop("practice")
    await edit(practice.message, f"{task_text(practice)}\n\n<i>Practice ended.</i>")


def end_practice(context):
    practice = context.user_data.pop("practice", None)
    if practice:
        practice.clock.schedule_removal()
    return practice


async def answer(update, context):
    start_clock(update, context)
    practice = context.user_data["practice"]
    await update.effective_chat.send_action(ChatAction.TYPING)
    item, task = practice.tasks[practice.number]
    judgement = await teacher.judge(item, task, update.message.text)
    await show_result(update, context, judgement.grade, judgement.right_answer, f"{judgement.feedback}\n{judgement.reaction}".strip())


async def show_result(update, context, grade, right_answer, feedback):
    practice = context.user_data["practice"]
    item, task = practice.tasks[practice.number]
    memory.grade(update.effective_user.id, item, grade, task.task)
    await edit(practice.message, task_text(practice))

    right = grade in ("good", "easy")
    practice.right += right
    can_object = not right and update.message  # not after I don't know
    if can_object:
        context.user_data["graded"][item.id] = practice, item, task
    lines = [f"<b>{escape(right_answer)}</b>" if right_answer else "", escape(feedback)]
    text = f"{ICONS[grade]} " + "\n".join(line for line in lines if line)
    await send(update, text, buttons(**{f"right_{item.id}": "I was right"}) if can_object else None)

    practice.number += 1
    if practice.number < len(practice.tasks):
        await show_task(update, context)
    else:
        end_practice(context)
        practice.message = await send(update, result(practice))


def result(practice):
    right = f"Done: {practice.right} of {practice.number} right.\n" if practice.number else ""
    return f"{right}Send me something new, or /practice again later."


async def stop(update, context):
    practice = end_practice(context)
    await edit(practice.message, task_text(practice))
    practice.message = await send(update, result(practice))


async def was_right(update, context, item_id):
    if item_id in context.user_data.get("graded", {}):
        practice, item, task = context.user_data["graded"].pop(item_id)
        memory.grade(update.effective_user.id, item, "good", task.task)
        await edit(update.callback_query.message, "✅ You were right.")
        practice.right += 1
        if practice is not context.user_data.get("practice"):  # the result is already there
            await edit(practice.message, result(practice))


async def press(update, context):
    with suppress(BadRequest):  # too late to answer it, but not to do it
        await update.callback_query.answer()
    action, _, item_id = update.callback_query.data.partition("_")
    if action in ("delete", "undo"):
        await delete_or_undo(update, int(item_id), action == "delete")
    elif action == "right":
        await was_right(update, context, int(item_id))
    else:
        await press_task(update, context, action)


async def press_task(update, context, action):
    practice = context.user_data.get("practice")
    if not practice or practice.message.id != update.callback_query.message.message_id:
        return  # an old task, or pressed twice
    if action == "unknown":
        _, task = practice.tasks[practice.number]
        await show_result(update, context, "forgot", task.solution, task.reason)
    else:
        await stop(update, context)


async def report(update, context):
    level = logging.WARNING if teacher.failed else logging.ERROR  # I get a message for each error, and for "problem" below
    logging.log(level, "It didn't work", exc_info=context.error)
    if update:
        await send(update, "Sorry, that didn't work. Please try again in a minute.")


async def add_menu(app):
    await app.bot.set_my_commands([("practice", "Practice what you learn"), ("suggest", "Get something new to learn")])


def create():
    users = filters.User(TELEGRAM_USERS)  # the bot ignores everyone else
    request = HTTPXRequest(httpx_kwargs={"transport": AsyncHTTPTransport(retries=3)})  # if it can't connect
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).request(request).post_init(add_menu).build()
    app.add_handler(CommandHandler("start", start, users))
    app.add_handler(CommandHandler("practice", practise, users & filters.UpdateType.MESSAGE))
    app.add_handler(CommandHandler("suggest", suggest, users & filters.UpdateType.MESSAGE))
    app.add_handler(MessageHandler(users & filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, learn_or_answer))
    app.add_handler(CallbackQueryHandler(press))
    app.add_error_handler(report)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    memory.set_up()

    # Written to me if it stays broken, see github.com/alexkouzel/homelab
    problem = Gauge("problem", "1 if it's broken", ["what"])
    problem.labels("Can't read what you learn").set_function(memory.broken)
    problem.labels("Claude doesn't answer").set_function(lambda: teacher.failed)
    start_http_server(9000)

    create().run_polling()
