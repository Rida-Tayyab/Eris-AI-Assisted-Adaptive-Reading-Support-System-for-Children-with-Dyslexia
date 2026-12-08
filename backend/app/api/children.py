"""Children API (ASM-13): add a child, list them, one child's details, and the learner profile
(ASM-11).

    POST /children                           {display_name, birth_date, grade, consent_audio}
    GET  /children                           every child (MVP: no login yet)
    GET  /children/{id}                      the child and has_assessment
    GET  /children/{id}/learner-profile      what the assessment found

There is no login yet, so every child belongs to one placeholder parent (LOCAL_PARENT_EMAIL),
made the first time a child is added. When login comes, a child belongs to the signed-in parent
and GET /children lists only theirs.

The checks on a new child are the app's own (mobile/src/children/form.ts), so the two never
disagree: a grade must be in the reading-speed benchmark table (stage4.wpm_benchmark_by_grade);
a birth date may be today but not later, nor more than child_setup.max_age_years ago.
"""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.assessment.placement import placed_profile
from app.assessment.profile_models import LearnerProfile
from app.config import get_config
from app.db.models import Child as ChildRow
from app.db.models import Parent
from app.db.session import get_db

router = APIRouter(prefix="/children", tags=["children"])
DB = Annotated[Session, Depends(get_db)]

# MVP, until login: the parent every child is added under.
LOCAL_PARENT_EMAIL = "local-parent@eris.invalid"
DISPLAY_NAME_MAX = 120  # children.display_name is String(120)


# --- The checks ----------------------------------------------------------------------------------


def grades() -> list[int]:
    """The grades a child may be in: those in the reading-speed benchmark table (Stage 4)."""
    return sorted(int(g) for g in get_config()["stage4"]["wpm_benchmark_by_grade"])


def earliest_birth_date(today: date) -> date:
    """The oldest birth date accepted: child_setup.max_age_years before today. As the app
    computes it (JavaScript's Date): Feb 29 in a year without one rolls on to Mar 1."""
    year = today.year - get_config()["child_setup"]["max_age_years"]
    try:
        return today.replace(year=year)
    except ValueError:  # Feb 29
        return date(year, 3, 1)


# --- Requests and replies ------------------------------------------------------------------------


class NewChild(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(description="The child's first name or nickname, shown in the app.")
    birth_date: date = Field(description="YYYY-MM-DD. Not in the future, and not more than "
                                         "child_setup.max_age_years ago.")
    grade: int = Field(description="School grade: one in the reading-speed benchmark table "
                                   "(stage4.wpm_benchmark_by_grade).")
    consent_audio: bool = Field(False, description="Whether audio may be kept for debugging "
                                                   "(also needs DEBUG_STORE_AUDIO). Off unless "
                                                   "given.")

    @field_validator("display_name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("display_name is empty")
        if len(value) > DISPLAY_NAME_MAX:
            raise ValueError(f"display_name is longer than {DISPLAY_NAME_MAX} characters")
        return value

    @field_validator("grade")
    @classmethod
    def _grade(cls, value: int) -> int:
        allowed = grades()
        if value not in allowed:
            raise ValueError(f"grade must be one of {allowed}")
        return value

    @field_validator("birth_date")
    @classmethod
    def _birth_date(cls, value: date) -> date:
        today = date.today()
        if value > today:
            raise ValueError("birth_date is in the future")
        if value < earliest_birth_date(today):
            years = get_config()["child_setup"]["max_age_years"]
            raise ValueError(f"birth_date is more than {years} years ago")
        return value


class Child(BaseModel):
    """A child, as listed and as returned when added."""
    id: int
    display_name: str
    birth_date: date
    grade: int
    consent_audio: bool


class ChildDetail(Child):
    has_assessment: bool = Field(
        description="True once an assessment has placed the child, so the learner profile "
                    "exists (GET /children/{id}/learner-profile). An assessment that placed "
                    "nobody (no speech heard) or is still open leaves it false."
    )


def _child(row: ChildRow) -> Child:
    return Child(id=row.id, display_name=row.display_name, birth_date=row.birth_date,
                 grade=row.grade, consent_audio=row.consent_audio)


def _not_found(code: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, {"code": code, "message": message})


def _get(db: Session, child_id: int) -> ChildRow:
    row = db.get(ChildRow, child_id)
    if row is None:
        raise _not_found("child_not_found", f"No child {child_id}.")
    return row


def _local_parent(db: Session) -> int:
    """The placeholder parent's id, made on first use. ON CONFLICT: two first adds at the same
    moment both get the one row (parents.email is unique)."""
    db.execute(insert(Parent).values(email=LOCAL_PARENT_EMAIL, auth_provider="none")
               .on_conflict_do_nothing(index_elements=["email"]))
    return db.scalars(select(Parent.id).where(Parent.email == LOCAL_PARENT_EMAIL)).one()


def _profile(db: Session, child_id: int) -> dict | None:
    """The stored learner profile if an assessment placed the child, else None. Both
    has_assessment and the learner-profile route use this, so they always agree."""
    row = placed_profile(db, child_id)
    return row.profile_json if row is not None and row.profile_json else None


_NOT_FOUND_DOC = {404: {"description": "detail.code is `child_not_found`."}}


# --- Routes --------------------------------------------------------------------------------------


@router.post("", status_code=status.HTTP_201_CREATED, response_model=Child)
def add_child(body: NewChild, db: DB) -> Child:
    """Add a child. Bad data is refused with 422 and nothing is stored: a grade outside the
    benchmark table, a birth date in the future or more than child_setup.max_age_years ago, an
    empty or too long name, or an unknown field."""
    row = ChildRow(parent_id=_local_parent(db), display_name=body.display_name,
                   birth_date=body.birth_date, grade=body.grade,
                   consent_audio=body.consent_audio)
    db.add(row)
    db.commit()
    return _child(row)


@router.get("", response_model=list[Child])
def list_children(db: DB) -> list[Child]:
    """Every child, oldest added first. MVP: there is no login yet, so this is everyone."""
    return [_child(row) for row in db.scalars(select(ChildRow).order_by(ChildRow.id))]


@router.get("/{child_id}", response_model=ChildDetail, responses=_NOT_FOUND_DOC)
def child_details(child_id: int, db: DB) -> ChildDetail:
    """The child, and whether an assessment has placed them (has_assessment). The rule is the
    one that lets a reading session start and serves the learner profile (ASM-10), so the app
    can trust it: true means the learner profile is there."""
    row = _get(db, child_id)
    return ChildDetail(**_child(row).model_dump(),
                       has_assessment=_profile(db, child_id) is not None)


@router.get(
    "/{child_id}/learner-profile",
    response_model=LearnerProfile,
    responses={
        404: {"description": "detail.code is `child_not_found`, or `assessment_required`: the "
                             "child has not been placed by an assessment yet (none finished, or "
                             "the ones that finished placed nobody: no speech heard)."},
    },
)
def learner_profile(child_id: int, db: DB) -> LearnerProfile:
    """The child's learner profile (Assessment Output Blueprint section 3): the reading level,
    instructional focus and reading environment the assessment found. It is written once, by
    the assessment that placed the child (ASM-10)."""
    _get(db, child_id)
    profile = _profile(db, child_id)
    if profile is None:
        raise _not_found("assessment_required", "This child has no finished assessment yet.")
    return LearnerProfile.model_validate(profile)
