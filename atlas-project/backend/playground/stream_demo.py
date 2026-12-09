"""Day 8 Try it 5: a small SSE server for the frontend playground.

Run with:
    Set-Location backend
    uv run uvicorn playground.stream_demo:app --reload --port 8001
"""

import asyncio
import json
import logging

from fastapi import FastAPI, Query, Request
from fastapi.responses import StreamingResponse

logger = logging.getLogger(__name__)
app = FastAPI(title="Atlas SSE demo", version="1.0.0")

ANSWER = (
    "Atlas reviewed the ticket and found VPN disconnects after the latest network "
    "update. Check the device connection, restart the VPN client, install the "
    "approved update, and reconnect. If the problem continues, collect logs and "
    "assign the ticket to network support."
)


def sse(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.post("/stream")
async def stream_answer(
    request: Request,
    fail: bool = Query(default=False),
) -> StreamingResponse:
    async def events():
        words = ANSWER.split()
        sent = 0
        try:
            yield sse("status", {"stage": "writing"})
            for index, word in enumerate(words, start=1):
                if await request.is_disconnected():
                    logger.info("Stream client disconnected after %s words", sent)
                    return
                if fail and index == 21:
                    yield sse(
                        "error",
                        {"kind": "simulated_failure", "message": "The demo stream failed after word 20."},
                    )
                    return
                yield sse("token", {"text": f"{word} "})
                sent += 1
                await asyncio.sleep(0.05)
            yield sse("done", {"output_tokens": sent})
        except asyncio.CancelledError:
            logger.info("Stream cancelled by client after %s words", sent)
            raise

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
