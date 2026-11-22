"""Idempotent loader for the content bank:  python -m app.seed   (run from the backend folder).

Reads the files in the content folder, checks them (see validate.py), then upserts every
row on its `seed_key`. Running it twice therefore creates no duplicates: rows that already exist
are refreshed in place and keep their ids, so recorded responses stay linked to them.

Rules that keep recorded history safe:

- The seed files own the content AND the `active` flag. A manual change to either in the
  database is overwritten by the next run. To switch an item or passage off, set "active": false
  in the JSON file, so the change is reviewed and versioned like any other.
- Rows whose seed_key is no longer in the seed files are retired (active = false), never
  deleted. Adding the key back switches the row on again.
- An item that children have already answered is frozen: if its stage, task, level, prompt or
  expected answer would change, the run stops and writes nothing. Give the new version a new
  seed_key and drop the old one from the seed (it is retired and keeps its history).
- Passages and questions have no response table pointing at them yet, so they are not frozen.
  Questions have no `active` flag, so they are refreshed but never retired.
"""
from typing import Any

from sqlalchemy import Engine, Table, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.config import get_config
from app.db.models import ComprehensionQuestion, Item, ItemResponse, Passage
from app.db.session import get_engine
from app.seed.validate import load_seed_data, validate_seed

ITEM_COLUMNS = ("stage_no", "task_code", "pool", "level", "active", "prompt_json", "expected_json")
PASSAGE_COLUMNS = ("level", "title", "text", "word_count", "active")
QUESTION_COLUMNS = ("type", "question", "options_json", "correct_option")

# What an item means to the child and to scoring. Changing any of these on an answered item
# would change what past responses mean. (`pool` and `active` do not, so they may change.)
MEANING_COLUMNS = ("stage_no", "task_code", "level", "prompt_json", "expected_json")

# Postgres error codes that mean "the schema is behind the code".
UNDEFINED_TABLE = "42P01"
UNDEFINED_COLUMN = "42703"


class ContentInUseError(Exception):
    """Raised when the seed would change an item that children have already answered."""

    def __init__(self, keys: list[str]):
        self.keys = keys
        super().__init__(f"answered items would change: {', '.join(keys)}")


def _upsert(conn, table: Table, rows: list[dict[str, Any]], update_cols: tuple[str, ...]) -> dict:
    """Insert rows, or refresh them when their seed_key already exists."""
    stmt = insert(table).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=["seed_key"], set_={col: stmt.excluded[col] for col in update_cols}
    ).returning(literal_column("(xmax = 0)").label("inserted"))
    flags = [row.inserted for row in conn.execute(stmt)]
    return {"added": sum(flags), "already_there": len(flags) - sum(flags)}


def _retire_missing(conn, table: Table, keys: list[str]) -> int:
    """Switch off active rows whose seed_key is not in the seed. Returns how many."""
    result = conn.execute(
        update(table)
        .where(table.c.active.is_(True), table.c.seed_key.not_in(keys))
        .values(active=False)
    )
    return result.rowcount


def _answered_items_that_would_change(conn, item_rows: list[dict[str, Any]]) -> list[str]:
    """Seed keys of answered items whose meaning differs from what the database holds."""
    wanted = {row["seed_key"]: row for row in item_rows}
    answered = set(conn.execute(select(ItemResponse.item_id).distinct()).scalars())
    changed = []
    for stored in conn.execute(select(Item.__table__)).mappings():
        new = wanted.get(stored["seed_key"])
        if new is None or stored["id"] not in answered:
            continue
        if any(stored[col] != new[col] for col in MEANING_COLUMNS):
            changed.append(stored["seed_key"])
    return sorted(changed)


def load_seed(engine: Engine, items: list[dict], passages: list[dict]) -> dict[str, dict]:
    """Write the content bank in one transaction. Returns counts per table."""
    if not items or not passages:
        raise ValueError("Refusing to load an empty seed: it would retire all content.")
    item_rows = [{"seed_key": i["seed_key"], **{c: i[c] for c in ITEM_COLUMNS}} for i in items]
    passage_rows = [
        {"seed_key": p["seed_key"], **{c: p[c] for c in PASSAGE_COLUMNS}} for p in passages
    ]
    with engine.begin() as conn:
        frozen = _answered_items_that_would_change(conn, item_rows)
        if frozen:
            raise ContentInUseError(frozen)  # the transaction rolls back; nothing is written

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
        # Retire last, so a key that was removed earlier and is back in the seed stays active.
        counts["items"]["retired"] = _retire_missing(
            conn, Item.__table__, [r["seed_key"] for r in item_rows]
        )
        counts["passages"]["retired"] = _retire_missing(
            conn, Passage.__table__, [r["seed_key"] for r in passage_rows]
        )
    return counts


def _message(exc: Exception) -> str:
    """First line of the original database error."""
    text = str(getattr(exc, "orig", exc)).strip()
    return text.splitlines()[0] if text else type(exc).__name__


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
    except ContentInUseError as exc:
        print("Nothing was written. These items already have recorded answers and their")
        print("content changed, which would change what those answers mean:")
        for key in exc.keys:
            print(f" - {key}")
        print("Give the new version a new seed_key and remove the old one from the seed;")
        print("the old item is then retired and keeps its history.")
        return 1
    except OperationalError as exc:
        # A refused connection, a wrong password and a timeout all land here: show the real one.
        print(f"Database error: {_message(exc)}")
        print("Check that the database is running (docker compose up -d db) and DATABASE_URL.")
        return 1
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) in (UNDEFINED_TABLE, UNDEFINED_COLUMN):
            print(f"The tables are missing or out of date ({_message(exc)}).")
            print("Run: alembic upgrade head")
            return 1
        raise  # a real bug: keep the full error instead of hiding it behind a hint
    for table, c in counts.items():
        line = (f"{table:<10} {c['added']:>3} added, "
                f"{c['already_there']:>3} already there (refreshed)")
        if "retired" in c:
            line += f", {c['retired']:>3} retired"
        print(line)
    return 0
