from typing import Any, Dict, Optional
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from code_review.agent import execute_code_in_sandbox, review_code

router = APIRouter()


class CodeReviewRequest(BaseModel):
    code: str
    language: Optional[str] = "python"


class CodeExecRequest(BaseModel):
    code: str
    language: str = "python"
    stdin: str = ""


@router.post("/api/code-review", status_code=status.HTTP_200_OK)
async def api_code_review(payload: CodeReviewRequest) -> Dict[str, Any]:
    if not payload.code.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Source code must not be empty.",
        )
    return review_code(payload.code, payload.language)


@router.post("/api/code-execution", status_code=status.HTTP_200_OK)
async def api_code_execution(payload: CodeExecRequest) -> Dict[str, Any]:
    if not payload.code.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Source code must not be empty.",
        )
    return execute_code_in_sandbox(payload.code, payload.language, payload.stdin)
