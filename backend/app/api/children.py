"""Children API. For now only the learner profile (ASM-11); the child routes themselves
(list, add, details) come with ASM-13 and belong in this router too."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.assessment.placement import placed_profile
from app.assessment.profile_models import LearnerProfile
from app.db.models import Child
from app.db.session import get_db

router = APIRouter(prefix="/children", tags=["children"])
DB = Annotated[Session, Depends(get_db)]


def _not_found(code: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, {"code": code, "message": message})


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
    if db.get(Child, child_id) is None:
        raise _not_found("child_not_found", f"No child {child_id}.")
    row = placed_profile(db, child_id)
    if row is None or not row.profile_json:
        raise _not_found("assessment_required", "This child has no finished assessment yet.")
    return LearnerProfile.model_validate(row.profile_json)
