"""Idempotent loader for the content bank:  python -m app.seed   (run from the backend folder).

Reads the files in the content folder, checks them (see validate.py), then upserts every
row on its `seed_key`. Running it twice therefore creates no duplicates: rows that already exist
are refreshed in place and keep their ids, so recorded responses stay linked to them.
Rows that are no longer in the seed files are left alone.
"""
from typing import Any

from sqlalchemy import Engine, Table, literal_column, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.config import get_config
from app.db.models import ComprehensionQuestion, Item, Passage
from app.db.session import get_engine
from app.seed.validate import load_seed_data, validate_seed

ITEM_COLUMNS = ("stage_no", "task_code", "pool", "level", "active", "prompt_json", "expected_json")
PASSAGE_COLUMNS = ("level", "title", "text", "word_count", "active")
QUESTION_COLUMNS = ("type", "question", "options_json", "correct_option")


def _upsert(conn, table: Table, rows: list[dict[str, Any]], update: tuple[str, ...]) -> dict:
    """Insert rows, or refresh them when their seed_key already exists."""
    stmt = insert(table).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=["seed_key"], set_={col: stmt.excluded[col] for col in update}
    ).returning(literal_column("(xmax = 0)").label("inserted"))
    flags = [row.inserted for row in conn.execute(stmt)]
    return {"added": sum(flags), "already_there": len(flags) - sum(flags)}


def load_seed(engine: Engine, items: list[dict], passages: list[dict]) -> dict[str, dict]:
    """Write the content bank in one transaction. Returns counts per table."""
    item_rows = [{"seed_key": i["seed_key"], **{c: i[c] for c in ITEM_COLUMNS}} for i in items]
    passage_rows = [
        {"seed_key": p["seed_key"], **{c: p[c] for c in PASSAGE_COLUMNS}} for p in passages
    ]
    with engine.begin() as conn:
        counts = {
            "items": _upsert(conn, Item.__table__, item_rows, ITEM_COLUMNS),
            "passages": _upsert(conn, Passage.__table__, passage_rows, PASSAGE_COLUMNS),
        }
        passage_ids = dict(conn.execute(select(Passage.seed_key, Passage.id)).all())
        question_rows = [
            {
                "seed_key": q["seed_key"],
                "passage_id": passage_ids[p["seed_key"]],
                "type": q["type"],
                "question": q["question"],
                "options_json": q["options"],
                "correct_option": q["correct_option"],
            }
            for p in passages
            for q in p["questions"]
        ]
        counts["questions"] = _upsert(
            conn, ComprehensionQuestion.__table__, question_rows,
            ("passage_id", *QUESTION_COLUMNS),
        )
    return counts


def main() -> int:
    items, passages = load_seed_data()
    problems = validate_seed(items, passages, get_config())
    if problems:
        print("The seed content is not valid, nothing was written:")
        for problem in problems:
            print(f" - {problem}")
        return 1
    try:
        counts = load_seed(get_engine(), items, passages)
    except OperationalError:
        print("Cannot reach the database. Is it running (docker compose up -d db)?")
        return 1
    except ProgrammingError:
        print("The tables are missing or out of date. Run: alembic upgrade head")
        return 1
    for table, c in counts.items():
        print(f"{table:<10} {c['added']:>3} added, {c['already_there']:>3} already there "
              f"(refreshed)")
    return 0
