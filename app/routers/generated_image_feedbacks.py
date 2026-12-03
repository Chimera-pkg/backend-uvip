from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import GeneratedImageFeedbacks, PerceptionPrediction, User
from app.routers.auth import get_current_user
from app.schemas.generated_image_feedback import (
    FeedbackToggleRequest,
    FeedbackSummaryResponse,
)

router = APIRouter(
    prefix="/generated-image-feedbacks",
    tags=["Generated Image Feedbacks"],
)


def get_feedback_summary(
    db: Session,
    prediction_id: UUID,
    user_id: UUID,
) -> FeedbackSummaryResponse:
    """Helper untuk mengambil total like/dislike + status reaction milik current_user."""
    counts = (
        db.query(
            GeneratedImageFeedbacks.reaction,
            func.count(GeneratedImageFeedbacks.id),
        )
        .filter(GeneratedImageFeedbacks.prediction_id == prediction_id)
        .group_by(GeneratedImageFeedbacks.reaction)
        .all()
    )
    count_map = {reaction: total for reaction, total in counts}

    user_feedback = (
        db.query(GeneratedImageFeedbacks.reaction)
        .filter(
            GeneratedImageFeedbacks.prediction_id == prediction_id,
            GeneratedImageFeedbacks.user_id == user_id,
        )
        .first()
    )

    return FeedbackSummaryResponse(
        prediction_id=prediction_id,
        user_reaction=user_feedback[0] if user_feedback else None,
        likes_count=count_map.get("like", 0),
        dislikes_count=count_map.get("dislike", 0),
    )


@router.post(
    "/{prediction_id}",
    response_model=FeedbackSummaryResponse,
    summary="Toggle like / dislike hasil gambar generate (klik ulang untuk undo)",
)
def toggle_generated_image_feedback(
    prediction_id: UUID,
    payload: FeedbackToggleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 1. Pastikan data perception_prediction ada
    prediction = (
        db.query(PerceptionPrediction)
        .filter(PerceptionPrediction.id == prediction_id)
        .first()
    )
    if not prediction:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Data perception prediction tidak ditemukan.",
        )

    # 2. Cek apakah user sudah pernah memberi feedback pada prediction ini
    existing = (
        db.query(GeneratedImageFeedbacks)
        .filter(
            GeneratedImageFeedbacks.prediction_id == prediction_id,
            GeneratedImageFeedbacks.user_id == current_user.id,
        )
        .first()
    )

    new_reaction = payload.reaction  # "like" atau "dislike"

    if existing:
        if existing.reaction == new_reaction:
            # Klik tombol yang sama -> UNDO (hapus vote)
            db.delete(existing)
        else:
            # Pindah dari like ke dislike atau sebaliknya -> UPDATE
            existing.reaction = new_reaction
    else:
        # Belum pernah vote -> INSERT baru
        feedback = GeneratedImageFeedbacks(
            prediction_id=prediction_id,
            user_id=current_user.id,
            reaction=new_reaction,
        )
        db.add(feedback)

    db.commit()

    return get_feedback_summary(db, prediction_id, current_user.id)


@router.get(
    "/{prediction_id}",
    response_model=FeedbackSummaryResponse,
    summary="Ambil ringkasan like/dislike untuk satu prediction",
)
def get_generated_image_feedback(
    prediction_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_feedback_summary(db, prediction_id, current_user.id)