from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.crawlers.normalized import NormalizedNotice
from app.db import get_db
from app.models import User
from app.security import admin_user
from app.services.review_records import list_review_records
from app.services.review_workflow import (
    ReviewNotFoundError,
    ReviewStateError,
    approve_review,
    correct_review,
    get_review_detail,
    reject_review,
)


class ReviewActionInput(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class ReviewCorrectionInput(ReviewActionInput):
    notice: NormalizedNotice


router = APIRouter(
    prefix="/admin/reviews",
    tags=["admin-reviews"],
    dependencies=[Depends(admin_user)],
)


@router.get("")
def list_reviews(
    status: Literal["pending", "approved", "rejected", "superseded", "all"] = Query(default="pending"),
    db: Session = Depends(get_db),
):
    return list_review_records(db, status=None if status == "all" else status)


@router.get("/{review_id}")
def review_detail(review_id: int, db: Session = Depends(get_db)):
    detail = get_review_detail(db, review_id)
    if detail is None:
        raise HTTPException(404, "待审记录不存在")
    return detail


@router.post("/{review_id}/approve")
def approve(
    review_id: int,
    payload: ReviewActionInput,
    user: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    try:
        result = approve_review(db, review_id, actor_id=user.id, reason=payload.reason)
    except ReviewNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ReviewStateError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return result


@router.post("/{review_id}/reject")
def reject(
    review_id: int,
    payload: ReviewActionInput,
    user: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    try:
        result = reject_review(db, review_id, actor_id=user.id, reason=payload.reason)
    except ReviewNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ReviewStateError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return result


@router.post("/{review_id}/correct")
def correct(
    review_id: int,
    payload: ReviewCorrectionInput,
    user: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    try:
        result = correct_review(
            db,
            review_id,
            actor_id=user.id,
            reason=payload.reason,
            notice=payload.notice,
        )
    except ReviewNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ReviewStateError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return result
