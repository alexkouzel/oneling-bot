"""What each user learns, and when to practise it. The only file that uses the database."""
from fsrs import Card, Rating, Scheduler
from sqlalchemy import BigInteger, UniqueConstraint, create_engine, delete, select, update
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


def set_up():
    Base.metadata.create_all(engine)


def save(user, name, explanation):
    """An item that is already saved stays as it is."""
    with database.begin() as db:
        item = db.scalar(select(Item).filter_by(user_id=user, language=LANGUAGE, name=name))
        if not item:
            item = Item(user_id=user, language=LANGUAGE, name=name, explanation=explanation, card=Card().to_dict())
            db.add(item)
    return item


def to_practise(user, count):
    with database() as db:
        items = select(Item).filter_by(user_id=user, language=LANGUAGE)
        return db.scalars(items.order_by(Item.card["due"].astext).limit(count)).all()


def grade(user, item, grade, task):
    """Always starts from the card in item, so grading it again replaces the first grade."""
    card, _ = Scheduler().review_card(Card.from_dict(item.card), GRADES[grade])
    with database.begin() as db:
        db.execute(update(Item).filter_by(id=item.id, user_id=user).values(card=card.to_dict(), last_task=task))


def forget(user, item_id):
    with database.begin() as db:
        db.execute(delete(Item).filter_by(id=item_id, user_id=user))


def broken():
    try:
        with database() as db:
            db.scalar(select(Item.id).limit(1))
    except SQLAlchemyError:
        return True
    return False
