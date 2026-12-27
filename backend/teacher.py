"""Asks Claude to understand what to learn, write tasks and judge answers."""
import json
from typing import Literal

import anthropic
from pydantic import BaseModel

from settings import KNOWN_LANGUAGE, LANGUAGE, MODEL

claude = anthropic.AsyncAnthropic(timeout=120)
failed = False

TEACHER = f"""You teach {LANGUAGE} to someone who speaks {KNOWN_LANGUAGE}, in a chat.
Explain in {KNOWN_LANGUAGE}. Be brief and friendly, and write plain text without formatting.
"""

UNDERSTAND = f"""
You get a message about what they want to learn: a word, an expression, a grammar rule or anything else about {LANGUAGE}.
Usually that is one thing. Return several only if they clearly are separate, such as a list of words.
If there is nothing to learn in it, return none.

name: what it is called, short. Write words and expressions in {LANGUAGE}, without mistakes and as in a dictionary,
even if the message is in {KNOWN_LANGUAGE}.
explanation: what to remember about it, in one or two sentences, and an example in {LANGUAGE} with its translation.
If the message had a mistake, also say what was wrong.
"""

WRITE_TASKS = f"""
Write one task for each thing you get. They answer it by typing one or two sentences at most.

Choose a kind of task that fits the thing:
- a word: translate it in a sentence, translate a sentence into {LANGUAGE}, write a sentence with it
- an expression: say what it means, fill in what is missing, use it in a situation
- a grammar rule: join two sentences, correct a mistake, translate a sentence that needs the rule

remembered_days says how well they know it. Below 3, let them recognise or complete it. The higher it is, the more they write themselves.
Take another kind of task and other sentences than in last_task.
A task has only one thing to do, contains everything needed to answer it, and doesn't give the answer away.

id: the id of the thing
task: what they read
solution: a right answer, and why in a few words if it isn't obvious
"""

JUDGE = f"""
Judge how well they remember the thing they practise, from their answer to a task. The solution is only one of the right answers.

grade:
- forgot: they don't know it
- hard: they know it, but not completely
- good: they know it
- easy: they know it very well, and wrote more than a word themselves
Other mistakes, such as in spelling, don't change the grade.

feedback: one to three sentences. If something is wrong, say what is right and why. Also correct the other mistakes.
If all is right, a few words are enough.
"""


class Thing(BaseModel):
    name: str
    explanation: str


class Things(BaseModel):
    things: list[Thing]


class Task(BaseModel):
    id: int
    task: str
    solution: str


class Tasks(BaseModel):
    tasks: list[Task]


class Judgement(BaseModel):
    grade: Literal["forgot", "hard", "good", "easy"]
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
    return (await ask(UNDERSTAND, message, Things)).things


async def write_tasks(things):
    """Returns pairs of a thing and its task."""
    message = json.dumps([
        {
            "id": thing.id,
            "name": thing.name,
            "explanation": thing.explanation,
            "remembered_days": round(thing.card.stability or 0),
            "last_task": thing.last_task,
        }
        for thing in things
    ], ensure_ascii=False)
    tasks = {task.id: task for task in (await ask(WRITE_TASKS, message, Tasks)).tasks}
    return [(thing, tasks[thing.id]) for thing in things if thing.id in tasks]


async def judge(thing, task, answer):
    message = {"practises": thing.name, "explanation": thing.explanation, "task": task.task, "solution": task.solution, "answer": answer}
    return await ask(JUDGE, json.dumps(message, ensure_ascii=False), Judgement)
