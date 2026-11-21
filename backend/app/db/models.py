"""SQLAlchemy 2 declarative base.

The tables themselves arrive with D1-3. Alembic reads `Base.metadata` from here, so every model
added later is picked up by `alembic revision --autogenerate` without further wiring.
"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
