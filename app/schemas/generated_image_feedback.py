from typing import Optional, Literal
from uuid import UUID
from pydantic import BaseModel
#from app.enums import Reaction  # sesuaikan path import enums.py kamu


class FeedbackToggleRequest(BaseModel):
    reaction: Literal["like", "dislike"]


class FeedbackSummaryResponse(BaseModel):
    prediction_id: UUID
    user_reaction: Optional[Literal["like", "dislike"]] = None
    likes_count: int = 0
    dislikes_count: int = 0