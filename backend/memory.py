"""What each user learns, and when to practise it. The only file that uses the database."""
from fsrs import Card, Rating, Scheduler
from sqlalchemy import BigInteger, UniqueConstraint, create_engine, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from settings import LANGUAGE

GRADES = {"forgot": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}

engine = create_engine("postgresql+psycopg://postgres:postgres@localhost", pool_pre_ping=True)
database = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("user_id", "language", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    language: Mapped[str]
    name: Mapped[str]
    explanation: Mapped[str]
    last_task: Mapped[str] = mapped_column(default="")
    card: Mapped[dict] = mapped_column(JSONB)  # where it is on the forgetting curve
    deleted: Mapped[bool] = mapped_column(server_default="false")  # kept, so it can be undone


def set_up():
    Base.metadata.create_all(engine)
    with engine.begin() as db:  # create_all doesn't change tables that exist
        db.execute(text("ALTER TABLE items ADD COLUMN IF NOT EXISTS deleted BOOLEAN NOT NULL DEFAULT false"))


def save(user, name, explanation):
    """If it's already saved, it keeps its progress."""
    with database.begin() as db:
        item = db.scalar(select(Item).filter_by(user_id=user, language=LANGUAGE, name=name))
        if not item:
            item = Item(user_id=user, language=LANGUAGE, name=name, card=Card().to_dict())
            db.add(item)
        item.explanation = explanation
        item.deleted = False
    return item


def names(user):
    """Also of what was deleted."""
    with database() as db:
        return db.scalars(select(Item.name).filter_by(user_id=user, language=LANGUAGE)).all()


def to_practise(user, count):
    with database() as db:
        items = select(Item).filter_by(user_id=user, language=LANGUAGE, deleted=False)
        return db.scalars(items.order_by(Item.card["due"].astext).limit(count)).all()


def grade(user, item, grade, task):
    """Always starts from the card in item, so grading it again replaces the first grade."""
    card, _ = Scheduler().review_card(Card.from_dict(item.card), GRADES[grade])
    with database.begin() as db:
        db.execute(update(Item).filter_by(id=item.id, user_id=user).values(card=card.to_dict(), last_task=task))


def set_deleted(user, item_id, deleted):
    """Returns the item, or nothing if it's someone else's."""
    with database.begin() as db:
        return db.scalar(update(Item).filter_by(id=item_id, user_id=user).values(deleted=deleted).returning(Item))


def broken():
    try:
        with database() as db:
            db.scalar(select(Item.id).limit(1))
    except SQLAlchemyError:
        return True
    return False
