"""Asks Claude to understand what to learn, write tasks and judge answers."""
import json
import random
from typing import Literal

import anthropic
from pydantic import BaseModel

from settings import KNOWN_LANGUAGE, LANGUAGE, LEVEL, MODEL

claude = anthropic.AsyncAnthropic(timeout=120)
failed = False

TEACHER = f"""You teach {LANGUAGE} to someone who speaks {KNOWN_LANGUAGE}, in a chat. Their level is {LEVEL}.
Write everything in {LANGUAGE} they understand at that level, unless {KNOWN_LANGUAGE} is asked for below.
Be brief and friendly, and write plain text without formatting.
"""

UNDERSTAND = f"""
You get a message about what they want to learn: a word, an expression, a grammar rule or anything else about {LANGUAGE}.
Usually that is one item. Return several only if they clearly are separate, such as a list of words.
If there is nothing to learn in it, return none.

name: what it is called, short. Write words and expressions in {LANGUAGE}, without mistakes and as in a dictionary,
even if the message is in {KNOWN_LANGUAGE}.
meaning: its translation in {KNOWN_LANGUAGE}, only a few words. For a grammar rule, what to do, in one short sentence in {KNOWN_LANGUAGE}.
example: a short sentence in {LANGUAGE}
example_translation: the same in {KNOWN_LANGUAGE}
note: one short sentence, only if they need to know more, such as when to use it or what was wrong in their message. Usually empty.
"""

TOPICS = [
    *[f"{topic} where {LANGUAGE} is spoken" for topic in ["culture", "habits", "history", "traditions", "food", "art and books", "politics"]],
    "politics in the world", "philosophy", "moral dilemmas", "psychology", "science", "space", "nature", "technology and AI",
    "money and work", "cities", "love and friendship", "strange laws", "inventions", "music and film",
]

WRITE_TASKS = f"""
Write one task for each item you get. They answer it by typing one or two sentences at most.

Each item has a topic. Make the task about something specific in it that is true, surprising or open to discussion,
such as a person, a habit, a dilemma or a famous saying. If the item and the topic don't go together, take another topic.
Never write textbook sentences, such as about a cat on a table or going to the shop.

Choose a kind of task that fits: give an opinion, react to a statement, answer a question, finish a thought,
say what a sentence means, translate a sentence worth reading, or correct a mistake in it.
Use different kinds in one practice, and another kind and topic than in last_task.

Keep it short: one or two short sentences together, without an introduction. Only one thing to do, and clear what it is.
Use {KNOWN_LANGUAGE} only for a sentence to translate into {LANGUAGE}.
They must not need to know anything about the topic. Don't give the answer away. Stay neutral in politics.

remembered_days says how well they know it. Below 3, let them recognise or complete it. The higher it is, the more they write themselves.

id: the id of the item
task: what they read
solution: a right answer, without anything else
reason: why, in one short sentence. Empty if it's obvious.
"""

JUDGE = f"""
Judge how well they remember the item they practise, from their answer to a task. The solution is only one of the right answers.

grade:
- forgot: they don't know it
- hard: they know it, but not completely
- good: they know it
- easy: they know it very well, and wrote more than a word themselves
Other mistakes, such as in spelling, don't change the grade. Neither do their opinion and facts about the topic.

right_answer: their answer, with as few changes as possible to make everything in it right, also the other mistakes.
If it's too far off, the solution. Empty if nothing is wrong.
feedback: why it's wrong, in one short sentence, without repeating the right answer. If nothing is wrong, two or three words.
"""


class Item(BaseModel):
    name: str
    meaning: str
    example: str
    example_translation: str
    note: str

    @property
    def explanation(self):
        return "\n\n".join(part for part in [self.meaning, f"{self.example}\n{self.example_translation}", self.note] if part)


class Items(BaseModel):
    items: list[Item]


class Task(BaseModel):
    id: int
    task: str
    solution: str
    reason: str


class Tasks(BaseModel):
    tasks: list[Task]


class Judgement(BaseModel):
    grade: Literal["forgot", "hard", "good", "easy"]
    right_answer: str
    feedback: str


async def ask(instructions, message, answer):
    global failed
    try:
        response = await claude.messages.parse(
            model=MODEL,
            max_tokens=16000,
            system=TEACHER + instructions,
            messages=[{"role": "user", "content": message}],
            output_format=answer,
        )
    except anthropic.APIError:
        failed = True
        raise
    failed = False
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"Claude stopped: {response.stop_reason}")
    return response.parsed_output


async def understand(message):
    return (await ask(UNDERSTAND, message, Items)).items


async def write_tasks(items):
    """Returns pairs of an item and its task."""
    message = json.dumps([
        {
            "id": item.id,
            "name": item.name,
            "explanation": item.explanation,
            "remembered_days": round(item.card["stability"] or 0),
            "last_task": item.last_task,
            "topic": random.choice(TOPICS),
        }
        for item in items
    ], ensure_ascii=False)
    tasks = {task.id: task for task in (await ask(WRITE_TASKS, message, Tasks)).tasks}
    return [(item, tasks[item.id]) for item in items if item.id in tasks]


async def judge(item, task, answer):
    message = {"practises": item.name, "explanation": item.explanation, "task": task.task, "solution": task.solution, "answer": answer}
    return await ask(JUDGE, json.dumps(message, ensure_ascii=False), Judgement)
