from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent.orchestrator import process_customer_message, send_reminder_or_escalate, start_conversation
from app.api import emit_sse, ensure_utc, get_tms_client
from app.config import get_settings
from app.db.models import Conversation, utcnow
from app.db.session import get_db
from app.tms.client import TMSClient, TMSNotFoundError
from app.tms.poller import lookup_shipment_for_eval


def _require_eval_hooks() -> None:
    if not get_settings().enable_eval_hooks:
        raise HTTPException(status_code=404, detail="Eval hooks are disabled")


router = APIRouter(
    prefix="/api/eval",
    tags=["eval"],
    dependencies=[Depends(_require_eval_hooks)],
)


class StartEvalConversationRequest(BaseModel):
    awb: str
    tms_api_key: str


class EvalMessageRequest(BaseModel):
    text: str


class EvalMessageItem(BaseModel):
    text: str


class StartEvalConversationResponse(BaseModel):
    conversation_id: str
    messages: list[EvalMessageItem]


class EvalMessagesResponse(BaseModel):
    messages: list[EvalMessageItem]


@router.post("/conversations", response_model=StartEvalConversationResponse)
async def create_eval_conversation(
    body: StartEvalConversationRequest,
    request: Request,
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
) -> StartEvalConversationResponse:
    try:
        shipment = await lookup_shipment_for_eval(
            db, tms_client, body.tms_api_key, body.awb
        )
    except TMSNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"AWB {body.awb} not found in TMS") from exc

    conv, msgs = await start_conversation(
        db,
        shipment,
        tms_api_key=body.tms_api_key,
        source="eval",
    )
    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state},
    )
    emit_sse(request, "metrics_updated", {"source": "eval"})
    return StartEvalConversationResponse(
        conversation_id=conv.id,
        messages=[EvalMessageItem(text=m) for m in msgs],
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=EvalMessagesResponse,
)
async def post_eval_message(
    conversation_id: str,
    body: EvalMessageRequest,
    request: Request,
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
) -> EvalMessagesResponse:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    result = await process_customer_message(
        db,
        conv,
        body.text,
        tms_client=tms_client,
    )
    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state},
    )
    emit_sse(request, "metrics_updated", {"source": "eval"})
    return EvalMessagesResponse(
        messages=[EvalMessageItem(text=m) for m in result.messages]
    )


class EvalTickRequest(BaseModel):
    advance_seconds: int = Field(default=0, ge=0)
    force_escalate: bool = False


@router.post("/conversations/{conversation_id}/tick")
async def tick_eval_conversation(
    conversation_id: str,
    request: Request,
    body: EvalTickRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    req = body or EvalTickRequest()
    if req.advance_seconds > 0 and conv.last_message_at is not None:
        base_dt = ensure_utc(conv.last_message_at) or utcnow()
        conv.last_message_at = base_dt - timedelta(seconds=req.advance_seconds)
        db.commit()
        db.refresh(conv)

    res = await send_reminder_or_escalate(db, conv, force_escalate=req.force_escalate)
    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state},
    )
    emit_sse(request, "metrics_updated", {"source": "eval"})
    return res
