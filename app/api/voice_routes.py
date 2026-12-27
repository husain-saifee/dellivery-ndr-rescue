from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api import (
    emit_sse,
    get_tms_client,
    serialize_conversation,
    serialize_voice_call,
)
from app.db.models import VoiceCall
from app.db.session import get_db
from app.tms.client import TMSClient, TMSError
from app.voice.fallback import handle_voice_dtmf

router = APIRouter(prefix="/api/voice", tags=["voice"])


class DtmfRequest(BaseModel):
    digit: str


@router.post("/{call_id}/dtmf")
async def submit_voice_dtmf(
    call_id: int,
    body: DtmfRequest,
    request: Request,
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
) -> dict[str, Any]:
    vc = db.get(VoiceCall, call_id)
    if vc is None:
        raise HTTPException(status_code=404, detail="Voice call not found")

    try:
        res = await handle_voice_dtmf(db, vc, body.digit, tms_client=tms_client)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TMSError as exc:
        raise HTTPException(status_code=502, detail=f"TMS write failed: {type(exc).__name__}") from exc

    conv = res["conversation"]
    if conv is not None:
        emit_sse(
            request,
            "timeline_event",
            {"conversation_id": conv.id, "awb": conv.awb, "event_type": "VOICE_DTMF_RECEIVED"},
        )
        emit_sse(
            request,
            "conversation_updated",
            {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state},
        )
        emit_sse(request, "metrics_updated", {"source": conv.source})

    return {
        "ok": True,
        "digit": res["digit"],
        "outcome": res["outcome"],
        "voice_call": serialize_voice_call(res["voice_call"]),
        "conversation": serialize_conversation(conv, include_shipment=True) if conv else {},
    }
