"""What each user learns, and when to practise it. The only file that uses the database."""
from dataclasses import dataclass

import psycopg
from fsrs import Card, Rating, Scheduler
from psycopg.rows import class_row

from settings import LANGUAGE

GRADES = {"forgot": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}


@dataclass
class Item:
    id: int
    name: str
    explanation: str
    last_task: str
    card: Card  # where it is on the forgetting curve

    def __post_init__(self):
        self.card = Card.from_dict(self.card)


def database():
    return psycopg.connect("host=localhost user=postgres password=postgres", row_factory=class_row(Item))


def set_up():
    with database() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS items (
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
            "INSERT INTO items (user_id, language, name, explanation, card) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            [user, LANGUAGE, name, explanation, Card().to_json()],
        )
        return db.execute(
            "SELECT id, name, explanation, last_task, card FROM items WHERE user_id = %s AND language = %s AND name = %s",
            [user, LANGUAGE, name],
        ).fetchone()


def to_practise(user, count):
    with database() as db:
        items = db.execute(
            "SELECT id, name, explanation, last_task, card FROM items WHERE user_id = %s AND language = %s", [user, LANGUAGE]
        ).fetchall()
    return sorted(items, key=lambda item: item.card.due)[:count]


def grade(user, item, grade, task):
    """Always starts from the card in item, so grading it again replaces the first grade."""
    card, _ = Scheduler().review_card(item.card, GRADES[grade])
    with database() as db:
        db.execute("UPDATE items SET card = %s, last_task = %s WHERE id = %s AND user_id = %s", [card.to_json(), task, item.id, user])


def forget(user, item_id):
    with database() as db:
        db.execute("DELETE FROM items WHERE id = %s AND user_id = %s", [item_id, user])


def broken():
    try:
        with database() as db:
            db.execute("SELECT id FROM items LIMIT 1")
    except psycopg.Error:
        return True
    return False
