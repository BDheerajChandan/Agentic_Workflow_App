"""
app/routers/graph_router.py
Graph execution endpoints: /run (existing, preserved) and /run-stream (SSE, for
live node execution highlighting + run history persistence).
"""

import asyncio
import json
import queue
import threading
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.graph.builder import build_graph
from app.output_display import resolve_output_display
from app.pause import PauseRequested
from app.resume import paused_result, store_pause
from app.schemas.graph_schema import GraphRequest
from app.variables import VariableError
from app import db
from app.database import file_repository
from app.files.registry import FileError

router = APIRouter()

SAVE_FIRST = "Hold / long waits require a saved workflow."


class GraphRunRequest(GraphRequest):
    """Extends GraphRequest with optional flow_id for persistence."""
    flow_id: int | None = None
    files: list[dict[str, Any]] | None = None
    audio_assets: list[dict[str, Any]] | None = None
    image_assets: list[dict[str, Any]] | None = None


def _audio_state(assets) -> dict:
    items = [a for a in (assets or []) if isinstance(a, dict) and a.get("asset_id")]
    if not items:
        return {}
    return {"audio_assets": items, "audio_asset_id": items[0]["asset_id"]}


def _image_state(assets) -> dict:
    items = [a for a in (assets or []) if isinstance(a, dict) and a.get("asset_id")]
    if not items:
        return {}
    return {"image_assets": items, "image_asset_id": items[0]["asset_id"]}


async def _file_state(files) -> dict:
    if not files:
        return {}
    try:
        return {"files": await file_repository.resolve_public(files)}
    except FileError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _plain(payload: GraphRunRequest):
    return (
        [n.model_dump() for n in payload.nodes],
        [e.model_dump() for e in payload.edges],
    )


@router.post("/run")
async def run_graph(payload: GraphRunRequest):
    file_state = {
        **await _file_state(payload.files),
        **_audio_state(payload.audio_assets),
        **_image_state(payload.image_assets),
    }
    try:
        defs = await db.list_variables()
        graph = build_graph(
            payload.nodes, payload.edges,
            variable_defs=defs, flow_id=payload.flow_id,
        )

        result = await asyncio.to_thread(
            graph.invoke,
            {"input": payload.input, "data": {}, **file_state},
        )
    except VariableError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except PauseRequested as exc:
        if payload.flow_id is None:
            raise HTTPException(status_code=400, detail=SAVE_FIRST)
        nodes, edges = _plain(payload)
        pause_id = await store_pause(exc, payload.flow_id, nodes, edges, str(payload.input))
        return {"result": paused_result(exc, pause_id)}

    print("result :", result)

    if payload.flow_id is not None:
        try:
            await db.record_execution(
                flow_id=payload.flow_id,
                input_value=str(payload.input),
                result=_serialise(result),
            )
        except Exception as exc:
            print(f"⚠️  Failed to persist execution: {exc}")

    return {"result": result}


def _run_variables(final_result: dict | None, traces: list[dict]) -> dict:
    if final_result and isinstance(final_result.get("variables"), dict):
        return final_result["variables"]
    for t in reversed(traces):
        out = t.get("output")
        if isinstance(out, dict) and isinstance(out.get("variables"), dict):
            return out["variables"]
    return {}


@router.post("/run-stream")
async def run_graph_stream(payload: GraphRunRequest):
    file_state = {
        **await _file_state(payload.files),
        **_audio_state(payload.audio_assets),
        **_image_state(payload.image_assets),
    }
    events: "queue.Queue[dict]" = queue.Queue()
    loop = asyncio.get_event_loop()
    defs = await db.list_variables()
    started_at = datetime.now(timezone.utc)
    pause_box: dict = {}

    def event_callback(node_id: str, status: str, detail=None):
        events.put({"type": "node", "node_id": node_id, "status": status, "detail": detail})

    def worker():
        try:
            graph = build_graph(
                payload.nodes, payload.edges,
                event_callback=event_callback,
                variable_defs=defs, flow_id=payload.flow_id,
            )
            result = graph.invoke({"input": payload.input, "data": {}, **file_state})
            events.put({"type": "result", "result": _serialise(result)})
        except PauseRequested as exc:
            pause_box["exc"] = exc
        except Exception as exc:
            events.put({"type": "error", "message": str(exc)})
        finally:
            events.put({"type": "__end__"})

    threading.Thread(target=worker, daemon=True).start()

    async def event_generator():
        final_result: dict | None = None
        error_msg: str | None = None
        paused = False
        traces: list[dict] = []

        while True:
            evt = await loop.run_in_executor(None, events.get)
            if evt["type"] == "__end__":
                break
            if evt["type"] == "result":
                final_result = evt["result"]
                try:
                    evt = {
                        **evt,
                        "display": resolve_output_display(
                            payload.nodes, final_result, traces, defs
                        ),
                    }
                except Exception as exc:
                    print(f"⚠️  Failed to resolve output display: {exc}")
            elif evt["type"] == "error":
                error_msg = evt["message"]
            elif evt["type"] == "node" and evt.get("status") == "trace" and evt.get("detail"):
                traces.append(evt["detail"])
            yield f"data: {json.dumps(evt)}\n\n"

        pexc = pause_box.get("exc")
        if pexc is not None:
            if payload.flow_id is None:
                error_msg = SAVE_FIRST
                yield f"data: {json.dumps({'type': 'error', 'message': error_msg})}\n\n"
            else:
                try:
                    nodes, edges = _plain(payload)
                    pause_id = await store_pause(
                        pexc, payload.flow_id, nodes, edges, str(payload.input)
                    )
                    final_result = paused_result(pexc, pause_id)
                    paused = True
                    yield f"data: {json.dumps({'type': 'result', 'result': final_result})}\n\n"
                except Exception as exc:
                    error_msg = f"Failed to persist paused run: {exc}"
                    yield f"data: {json.dumps({'type': 'error', 'message': error_msg})}\n\n"

        ended_at = datetime.now(timezone.utc)

        if payload.flow_id is not None:
            if final_result is not None and not paused:
                try:
                    await db.record_execution(
                        flow_id=payload.flow_id,
                        input_value=str(payload.input),
                        result=final_result,
                    )
                except Exception as exc:
                    print(f"⚠️  Failed to persist execution: {exc}")

            try:
                failed = error_msg is not None or final_result is None
                status = "failed" if failed else ("paused" if paused else "passed")
                await db.record_run(
                    flow_id=payload.flow_id,
                    status=status,
                    started_at=started_at,
                    ended_at=ended_at,
                    input_value=str(payload.input),
                    result=final_result,
                    node_states=traces,
                    variables=_run_variables(final_result, traces),
                    error=error_msg,
                )
            except Exception as exc:
                print(f"⚠️  Failed to persist run history: {exc}")

    return StreamingResponse(event_generator(), media_type="text/event-stream")


def _serialise(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _serialise(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_serialise(i) for i in obj]
    if hasattr(obj, "page_content"):
        return {"page_content": obj.page_content, "metadata": obj.metadata}
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return str(obj)