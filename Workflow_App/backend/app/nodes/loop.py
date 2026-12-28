import json

from app.expressions import ExpressionError, build_context, interpolate
from app.pause import PauseRequested

MAX_ITEMS = 1000
MODES = ("replace", "merge", "update")


def _parse(value):
    if isinstance(value, str) and value.strip()[:1] in ("[", "{"):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def _items(value):
    value = _parse(value)
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, dict):
        return [{"key": k, "value": v} for k, v in value.items()]
    raise ValueError(f"Loop: input must be an array or object, got {type(value).__name__}.")


def _combine(item, result, mode):
    if mode == "replace":
        return result
    if isinstance(item, dict):
        result = _parse(result)
    if mode == "merge":
        if isinstance(item, dict):
            return {**item, **(result if isinstance(result, dict) else {"result": result})}
        if isinstance(item, list) and isinstance(result, list):
            return item + result
        return {"item": item, "result": result}
    # update: overwrite existing values only
    if result is None:
        return item
    if isinstance(item, dict):
        if not isinstance(result, dict):
            raise ValueError("Loop: 'update' mode needs the item flow to return an object.")
        return {k: result.get(k, v) for k, v in item.items()}
    return result


def loop_node(state, config):
    cfg = config or {}
    mode = cfg.get("mode") or "replace"
    if mode not in MODES:
        raise ValueError(f"Loop: unknown mode '{mode}'.")

    raw = cfg.get("input")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        value = state.get("current_value") if "current_value" in state else state.get("input")
    else:
        try:
            value = interpolate(raw, build_context(state, cfg))
        except ExpressionError as exc:
            raise ValueError(f"Loop: {exc}")

    items = _items(value)
    if len(items) > MAX_ITEMS:
        raise ValueError(f"Loop: at most {MAX_ITEMS} items are supported.")

    data = state.get("data") or {}
    body = cfg.get("__body")
    keys = [k for k in (cfg.get("__node_id"), "loop", cfg.get("aka")) if k]
    results = []

    for index, item in enumerate(items):
        if body is None:
            results.append(item)
            continue
        current = {"item": item, "index": index}
        outs = {**(data.get("__outs") or {}), **{k: current for k in keys}}
        try:
            final = body({
                **state,
                "input": item,
                "current_value": item,
                "data": {**data, "__outs": outs},
            })
        except PauseRequested:
            raise ValueError("Loop: pause / long wait nodes are not supported inside a loop.")
        except Exception as exc:
            raise ValueError(f"Loop item {index + 1}: {exc}")
        results.append(_combine(item, final.get("current_value"), mode))

    return {
        "current_value": results,
        "data": {**data, "loop": {"count": len(items), "mode": mode}},
    }