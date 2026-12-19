import json
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database.session import get_db
from app.models.entities import AssistantMessage, User
from app.schemas.schemas import (
    AssistantAskRequest,
    AssistantAskResponse,
    AssistantMessageResponse,
    AssistantStatusResponse,
)
from app.services.assistant_service import answer_security_question, get_assistant_status
from app.services.audit_service import log_audit

router = APIRouter(prefix="/api/assistant", tags=["AI Security Assistant"])


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@router.get("/status", response_model=AssistantStatusResponse)
def assistant_status(_: User = Depends(get_current_user)):
    return AssistantStatusResponse(**get_assistant_status())


@router.get("/history", response_model=List[AssistantMessageResponse])
def get_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(AssistantMessage)
        .filter(AssistantMessage.user_id == current_user.id)
        .order_by(AssistantMessage.created_at.asc())
        .limit(100)
        .all()
    )
    items: List[AssistantMessageResponse] = []
    for row in rows:
        facts = None
        if row.facts_json:
            try:
                facts = json.loads(row.facts_json)
            except Exception:
                facts = None
        items.append(
            AssistantMessageResponse(
                id=row.id,
                role=row.role,
                content=row.content,
                provider=row.provider,
                model_name=row.model_name,
                facts=facts,
                created_at=row.created_at,
            )
        )
    return items


@router.post("/ask", response_model=AssistantAskResponse)
def ask_assistant(
    payload: AssistantAskRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    question = payload.question.strip()
    user_msg = AssistantMessage(
        user_id=current_user.id,
        role="user",
        content=question,
        created_at=utcnow(),
    )
    db.add(user_msg)
    db.commit()

    result = answer_security_question(db, question)

    assistant_msg = AssistantMessage(
        user_id=current_user.id,
        role="assistant",
        content=result["answer"],
        facts_json=json.dumps(result["facts"], default=str),
        provider=result["provider"],
        model_name=result["model_name"],
        created_at=utcnow(),
    )
    db.add(assistant_msg)
    db.commit()
    db.refresh(assistant_msg)

    log_audit(
        db,
        "assistant.ask",
        "assistant",
        user=current_user,
        resource_id=assistant_msg.id,
        request=request,
        details={
            "provider": result["provider"],
            "llm_available": result["llm_available"],
        },
    )

    return AssistantAskResponse(
        answer=result["answer"],
        llm_available=result["llm_available"],
        provider=result["provider"],
        model_name=result["model_name"],
        status_message=result["status_message"],
        facts=result["facts"],
        message_id=assistant_msg.id,
    )


@router.delete("/history")
def clear_history(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    deleted = (
        db.query(AssistantMessage)
        .filter(AssistantMessage.user_id == current_user.id)
        .delete(synchronize_session=False)
    )
    db.commit()
    log_audit(
        db,
        "assistant.clear_history",
        "assistant",
        user=current_user,
        request=request,
        details={"deleted_messages": int(deleted or 0)},
    )
    return {"deleted_count": int(deleted or 0), "message": "Assistant conversation cleared."}
