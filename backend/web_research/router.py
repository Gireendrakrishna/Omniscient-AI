from typing import Any, Dict
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from web_research.agent import run_web_research

router = APIRouter()


class ResearchRequest(BaseModel):
    query: str


@router.post("/api/research", status_code=status.HTTP_200_OK)
async def api_research(payload: ResearchRequest) -> Dict[str, Any]:
    if not payload.query.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Search query must not be empty.",
        )
    return run_web_research(payload.query)
