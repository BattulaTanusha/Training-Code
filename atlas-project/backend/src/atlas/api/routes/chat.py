"""Authenticated chat streaming endpoint for the Atlas playground."""

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from atlas.api.auth import CurrentUser, get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


class ChatStreamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=2000)


def sse(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/stream")
async def chat_stream(
    body: ChatStreamRequest,
    request: Request,
    fail: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    # This is a deterministic streaming demo. Replace answer construction with
    # your LLM streaming generator when you connect the real chat model.
    answer = (
        f"Atlas received your question: {body.message}. "
        "I will review the available support context and help you identify "
        "the next troubleshooting steps."
    )

    async def events():
        sent = 0
        try:
            logger.info("Chat stream started for user %s", user.username)
            yield sse("status", {"stage": "writing"})
            for index, word in enumerate(answer.split(), start=1):
                if await request.is_disconnected():
                    logger.info("Chat stream disconnected after %s tokens", sent)
                    return
                if fail and index == 21:
                    yield sse(
                        "error",
                        {
                            "kind": "simulated_failure",
                            "message": "The demo stream failed after word 20.",
                        },
                    )
                    return
                yield sse("token", {"text": f"{word} "})
                sent += 1
                await asyncio.sleep(0.05)
            yield sse("done", {"output_tokens": sent})
        except asyncio.CancelledError:
            logger.info("Chat stream cancelled for user %s after %s tokens", user.username, sent)
            raise

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
