"""What each user learns, and when to practise it. The only file that uses the database."""
from dataclasses import dataclass

import psycopg
from fsrs import Card, Rating, Scheduler
from psycopg.rows import class_row

from settings import LANGUAGE

GRADES = {"forgot": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}


@dataclass
class Thing:
    id: int
    name: str
    explanation: str
    last_task: str
    card: Card  # where it is on the forgetting curve

    def __post_init__(self):
        self.card = Card.from_dict(self.card)


def database():
    return psycopg.connect("host=localhost user=postgres password=postgres", row_factory=class_row(Thing))


def set_up():
    with database() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS things (
                id serial PRIMARY KEY,
                user_id bigint NOT NULL,
                language text NOT NULL,
                name text NOT NULL,
                explanation text NOT NULL,
                last_task text NOT NULL DEFAULT '',
                card jsonb NOT NULL,
                UNIQUE (user_id, language, name)
            )""")


def save(user, name, explanation):
    """Something that is already saved stays as it is."""
    with database() as db:
        db.execute(
            "INSERT INTO things (user_id, language, name, explanation, card) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            [user, LANGUAGE, name, explanation, Card().to_json()],
        )
        return db.execute(
            "SELECT id, name, explanation, last_task, card FROM things WHERE user_id = %s AND language = %s AND name = %s",
            [user, LANGUAGE, name],
        ).fetchone()


def to_practise(user, count):
    with database() as db:
        things = db.execute(
            "SELECT id, name, explanation, last_task, card FROM things WHERE user_id = %s AND language = %s", [user, LANGUAGE]
        ).fetchall()
    return sorted(things, key=lambda thing: thing.card.due)[:count]


def grade(user, thing, grade, task):
    """Always starts from the card in thing, so grading it again replaces the first grade."""
    card, _ = Scheduler().review_card(thing.card, GRADES[grade])
    with database() as db:
        db.execute("UPDATE things SET card = %s, last_task = %s WHERE id = %s AND user_id = %s", [card.to_json(), task, thing.id, user])


def forget(user, thing_id):
    with database() as db:
        db.execute("DELETE FROM things WHERE id = %s AND user_id = %s", [thing_id, user])


def broken():
    try:
        with database() as db:
            db.execute("SELECT id FROM things LIMIT 1")
    except psycopg.Error:
        return True
    return False
