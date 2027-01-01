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
"""

SUGGEST = f"""
Suggest five things to learn that are useful at their level and that native speakers often use:
three words, an expression and a grammar rule, in any order. Not the most obvious ones, and different from each other.
You get the names of what they already have. Suggest nothing that is the same or almost the same.
"""

ITEMS = f"""
name: what it is called, short. Write words and expressions in {LANGUAGE}, without mistakes and as in a dictionary,
even if the message is in {KNOWN_LANGUAGE}.
meanings: usually one. Only if it has clearly different meanings or uses that are all common, one for each, at most three.
Leave out uncommon ones, and don't split one meaning into similar translations.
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

ANGLES = [  # with a topic, they lead to less obvious ideas
    "a plan that went wrong", "a quarrel", "someone who refused", "once normal, now unthinkable", "a rule with a strange effect",
    "what people would rather forget", "a coincidence with big consequences", "what outsiders never understand", "an unpopular opinion",
    "who pays the price", "a small detail with a big story", "what experts disagree about",
]

WRITE_TASKS = f"""
Write one task for each item you get. They answer it by typing one or two sentences at most.

Each item has a topic and an angle. First write down three different ideas that combine them: a specific event, person, rule or dilemma.
Use the one that fewest people know and that makes them curious. Change the topic or angle if the item doesn't fit.
Only use facts you are sure about. No cliches that everyone has heard, no sayings, and no textbook sentences.

Choose a kind of task that fits: give an opinion, answer a question, finish a thought, say what a sentence means,
translate a sentence worth reading, correct a mistake in it, or say if a statement is true and why they think so.
Such a statement is sometimes false, but always believable.
Use different kinds in one practice, and another kind and topic than in last_task.

To answer, they have to understand or use the item. If it has several meanings, use one, and another than in last_task.
Keep it short: one or two short sentences together, without an introduction. Only one thing to do, and clear what it is.
Use {KNOWN_LANGUAGE} only for a sentence to translate into {LANGUAGE}.
They must not need to know anything about the topic. Don't give the answer away. Stay neutral in politics.

remembered_days says how well they know it. Below 3, let them recognise or complete it. The higher it is, the more they write themselves.

id: the id of the item
ideas: the three ideas, a few words each
task: what they read
translation: the task in {KNOWN_LANGUAGE}, but with the item still in {LANGUAGE}, so it doesn't give away what it means.
Empty if it would give the answer away, or if the task is mostly in {KNOWN_LANGUAGE}.
solution: a right answer, without anything else
reason: why, in one short sentence. For a statement, what is really true. Empty if it's obvious.
"""

JUDGE = f"""
Judge how well they remember the item they practise, from their answer to a task. The solution is only one of the right answers.

grade:
- forgot: they don't know it
- hard: they know it, but not completely
- good: they know it
- easy: they know it very well, and wrote more than a word themselves
Other mistakes, such as in spelling, don't change the grade. Neither do their opinion and facts about the topic.

right_answer: their answer, with as few changes as possible to make the {LANGUAGE} right, also the other mistakes. Keep their opinion.
If it's too far off, the solution. Empty if nothing is wrong.
feedback: why it's wrong, in one short sentence, without repeating the right answer. If nothing is wrong, two or three words.
reaction: answer what they said, in one short sentence, like in a good conversation: what is really true, another view or a surprising detail.
Don't ask for an answer. Empty if they said nothing of their own, such as in a translation.
"""


class Meaning(BaseModel):
    meaning: str
    example: str
    example_translation: str


class Item(BaseModel):
    name: str
    meanings: list[Meaning]
    note: str

    @property
    def explanation(self):
        if len(self.meanings) == 1:
            only = self.meanings[0]
            parts = [only.meaning, f"{only.example}\n{only.example_translation}"]
        else:
            parts = [f"{number}. {one.meaning}\n{one.example}\n{one.example_translation}" for number, one in enumerate(self.meanings, 1)]
        return "\n\n".join(part for part in [*parts, self.note] if part)


class Items(BaseModel):
    items: list[Item]


class Task(BaseModel):
    id: int
    ideas: list[str]
    task: str
    translation: str
    solution: str
    reason: str


class Tasks(BaseModel):
    tasks: list[Task]


class Judgement(BaseModel):
    grade: Literal["forgot", "hard", "good", "easy"]
    right_answer: str
    feedback: str
    reaction: str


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
    return (await ask(UNDERSTAND + ITEMS, message, Items)).items


async def suggest(names):
    items = (await ask(SUGGEST + ITEMS, json.dumps(names, ensure_ascii=False), Items)).items
    return [item for item in items if item.name not in names]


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
            "angle": random.choice(ANGLES),
        }
        for item in items
    ], ensure_ascii=False)
    tasks = {task.id: task for task in (await ask(WRITE_TASKS, message, Tasks)).tasks}
    return [(item, tasks[item.id]) for item in items if item.id in tasks]


async def judge(item, task, answer):
    message = {
        "practises": item.name,
        "explanation": item.explanation,
        "task": task.task,
        "solution": task.solution,
        "reason": task.reason,
        "answer": answer,
    }
    return await ask(JUDGE, json.dumps(message, ensure_ascii=False), Judgement)
