import logging
import time
from contextlib import suppress
from dataclasses import dataclass
from html import escape

from httpx import AsyncHTTPTransport
from prometheus_client import Gauge, start_http_server
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.constants import ChatAction
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters
from telegram.request import HTTPXRequest

import memory
import teacher
from settings import LANGUAGE, TASKS, TELEGRAM_BOT_TOKEN, TELEGRAM_USERS

PAUSE = 60 * 60  # after an hour without an answer, a message is something new to learn

ICONS = {"forgot": "❌", "hard": "🟡", "good": "✅", "easy": "✅"}


@dataclass
class Practice:
    tasks: list  # pairs of an item and its task
    number: int = 0
    message: Message = None  # the current task
    asked: float = 0


def buttons(**names):
    return InlineKeyboardMarkup([[InlineKeyboardButton(name, callback_data=data) for data, name in names.items()]])


def result_buttons(item, right=True):
    names = {f"forget_{item.id}": "Forget it"}
    return buttons(**names if right else {f"right_{item.id}": "I was right"} | names)


async def send(update, text, reply_markup=None):
    return await update.effective_chat.send_message(text, parse_mode="HTML", reply_markup=reply_markup)


async def start(update, context):
    await send(
        update,
        f"Hi! Send me anything you want to learn in {LANGUAGE}: a word, an expression or a grammar rule.\n\n"
        "When you have time, /practice.",
    )


async def learn_or_answer(update, context):
    practice = context.user_data.get("practice")
    if practice and time.time() - practice.asked < PAUSE:
        await answer(update, practice, context)
    else:
        await learn(update)


async def learn(update):
    await update.effective_chat.send_action(ChatAction.TYPING)
    items = await teacher.understand(update.message.text)
    for item in items:
        saved = memory.save(update.effective_user.id, item.name, item.explanation)
        await send(update, f"<b>{escape(saved.name)}</b>\n{escape(saved.explanation)}", result_buttons(saved))
    if not items:
        await send(update, "I found nothing to learn in this. Can you say it differently?")


async def practise(update, context):
    await end_practice(context)
    items = memory.to_practise(update.effective_user.id, TASKS)
    if not items:
        await send(update, "Nothing to practise yet. Send me something you want to learn.")
        return
    await send(update, "One moment, I'm writing your tasks.")
    context.user_data["practice"] = Practice(await teacher.write_tasks(items))
    context.user_data["graded"] = {}
    await show_task(update, context)


async def show_task(update, context):
    practice = context.user_data["practice"]
    if practice.number == len(practice.tasks):
        del context.user_data["practice"]
        await send(update, "That's all for now. Well done!")
        return
    _, task = practice.tasks[practice.number]
    text = f"<b>{practice.number + 1}/{len(practice.tasks)}</b>\n{escape(task.task)}"
    practice.message = await send(update, text, buttons(unknown="I don't know", stop="Stop here"))
    practice.asked = time.time()


async def answer(update, practice, context):
    await update.effective_chat.send_action(ChatAction.TYPING)
    item, task = practice.tasks[practice.number]
    judgement = await teacher.judge(item, task, update.message.text)
    await show_result(update, context, judgement.grade, judgement.feedback)


async def show_result(update, context, grade, feedback):
    practice = context.user_data["practice"]
    item, task = practice.tasks[practice.number]
    memory.grade(update.effective_user.id, item, grade, task.task)
    context.user_data["graded"][item.id] = item, task
    await remove_buttons(practice)
    # I was right makes no sense after I don't know
    right = grade in ("good", "easy") or not update.message
    await send(update, f"{ICONS[grade]} {escape(feedback)}", result_buttons(item, right))
    practice.number += 1
    await show_task(update, context)


async def end_practice(context):
    practice = context.user_data.pop("practice", None)
    if practice:
        await remove_buttons(practice)


async def press(update, context):
    with suppress(BadRequest):  # too late to answer it, but not to do it
        await update.callback_query.answer()
    action, _, item_id = update.callback_query.data.partition("_")
    if action == "forget":
        memory.forget(update.effective_user.id, int(item_id))
        await edit(update, context, "Forgotten.")
    elif action == "right":
        await was_right(update, context, int(item_id))
    else:
        await press_task(update, context, action)


async def was_right(update, context, item_id):
    if item_id in context.user_data.get("graded", {}):
        item, task = context.user_data["graded"].pop(item_id)
        memory.grade(update.effective_user.id, item, "good", task.task)
        await edit(update, context, "✅ You were right.", result_buttons(item))


async def press_task(update, context, action):
    practice = context.user_data.get("practice")
    if not practice or practice.message.id != update.callback_query.message.message_id:
        return  # an old task, or pressed twice
    if action == "unknown":
        _, task = practice.tasks[practice.number]
        await show_result(update, context, "forgot", task.solution)
    else:
        await end_practice(context)
        await send(update, "Stopped. The rest comes back next time.")


async def edit(update, context, text, reply_markup=None):
    message = update.callback_query.message
    with suppress(BadRequest):  # pressed twice
        await context.bot.edit_message_text(text, message.chat.id, message.message_id, reply_markup=reply_markup)


async def remove_buttons(practice):
    with suppress(BadRequest):  # the message was deleted
        await practice.message.edit_reply_markup(None)


async def report(update, context):
    logging.error("It didn't work", exc_info=context.error)
    if update:
        await send(update, "Sorry, that didn't work. Please try again in a minute.")


async def add_menu(app):
    await app.bot.set_my_commands([("practice", "Practise what you learn")])


def create():
    users = filters.User(TELEGRAM_USERS)  # the bot ignores everyone else
    request = HTTPXRequest(httpx_kwargs={"transport": AsyncHTTPTransport(retries=3)})  # if it can't connect
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).request(request).post_init(add_menu).build()
    app.add_handler(CommandHandler("start", start, users))
    app.add_handler(CommandHandler("practice", practise, users & filters.UpdateType.MESSAGE))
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
