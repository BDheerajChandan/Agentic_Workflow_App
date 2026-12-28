# app/graph/builder.py

import json
import time

from langgraph.graph import StateGraph, START, END

from app.graph.state import GraphState
from app.nodes.io_schema import find_input, find_output, get_node_io, primary_value
from app.nodes.registry import NODE_REGISTRY
from app.pause import PauseRequested
from app.variables import VariableError, VariableRuntime, parse_variable_config, resolve_path

BRANCH_TYPES = {"if_else", "switch"}


def _router(node_id, routes):
    def route(state):
        branch = ((state.get("data") or {}).get("__route") or {}).get(node_id)
        targets = routes.get(branch) if branch else None
        return list(dict.fromkeys(targets)) if targets else END
    return route


def _safe(obj):
    if isinstance(obj, dict):
        return {k: _safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_safe(i) for i in obj]
    if hasattr(obj, "page_content"):
        return {"page_content": obj.page_content, "metadata": obj.metadata}
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return str(obj)


def _loop_owners(nodes, edges):
    """Map each node inside a loop body to its innermost loop id."""
    adj = {}
    for e in edges:
        adj.setdefault(e.source, []).append(e)
    bodies = {}
    for loop in (n.id for n in nodes if n.type == "loop"):
        seen = set()
        stack = [e.target for e in adj.get(loop, []) if e.sourceHandle == "item"]
        while stack:
            cur = stack.pop()
            if cur != loop and cur not in seen:
                seen.add(cur)
                stack.extend(e.target for e in adj.get(cur, []))
        for e in edges:
            if e.target in seen and e.source not in seen and not (
                e.source == loop and e.sourceHandle == "item"
            ):
                raise Exception(
                    "Loop: nodes on the 'Each Item' path cannot also be connected "
                    "from outside the loop body or from 'Done'."
                )
        bodies[loop] = seen
    owners = {}
    for loop, body in sorted(bodies.items(), key=lambda kv: -len(kv[1])):
        owners.update({nid: loop for nid in body})
    return owners


def build_graph(
    nodes,
    edges,
    event_callback=None,
    variable_defs=None,
    flow_id=None,
    entry_node_id=None,
    initial_variables=None,
    node_overrides=None,
    token_callback=None,
):

    if not nodes:
        raise Exception("No nodes provided")

    # Runtime variable context: one per build_graph call == one per execution.
    runtime = VariableRuntime(variable_defs or [], flow_id)
    runtime.validate_nodes(nodes)
    if initial_variables:
        runtime.load_values(initial_variables)

    overrides = dict(node_overrides or {})
    owners = _loop_owners(nodes, edges)
    node_configs = {}
    functions = {}

    for node in nodes:

        node_fn = NODE_REGISTRY.get(node.type)
        if not node_fn:
            raise Exception(f"Unknown node type: {node.type}")

        node_configs[node.id] = node

        def create_wrapped_function(fn, config, node_id, node_type, var_cfg):

            def wrapped(state):
                started = time.time()
                if event_callback:
                    event_callback(node_id, "running")
                run_state = state
                result = None
                error = None
                paused = False
                try:
                    transient_keys = set()

                    # ── Input Value Mapping: Variable → Node Input (configured order) ──
                    if var_cfg and var_cfg["input"]:
                        updates = {}
                        for im in var_cfg["input"]:
                            target = find_input(node_type, im["target"], config)
                            if not target:
                                raise VariableError(
                                    f"Input '{im['target']}' does not exist on node type '{node_type}'."
                                )
                            updates[target["state_key"]] = runtime.read(
                                im["variable_id"], im.get("path")
                            )
                            if target.get("transient"):
                                transient_keys.add(target["state_key"])
                        run_state = {**state, **updates}

                    result = fn(
                        run_state,
                        {
                            **(config or {}),
                            **overrides.get(node_id, {}),
                            "__flow_id": flow_id,
                            "__node_id": node_id,
                            "__variables": runtime.snapshot(),
                            "__stream": None if node_id in owners else token_callback,
                        },
                    )

                    strip = {k for k in transient_keys if k not in state}
                    if strip:
                        result = {k: v for k, v in result.items() if k not in strip}

                    # ── Record node output for {{Node.field}} resolution ──
                    if isinstance(result, dict):
                        _cfg = config or {}
                        _prev = state.get("data") or {}
                        _data = dict(result.get("data") or {})
                        for _k in ("__nodes", "__types", "__names", "__outs", "__route"):
                            if _k not in _data and _k in _prev:
                                _data[_k] = _prev[_k]
                        _val = primary_value(node_type, result)
                        _outs = {}
                        for _o in get_node_io(node_type, config)["outputs"]:
                            try:
                                _outs[_o["key"]] = _o["resolve"](result)
                            except Exception:
                                _outs[_o["key"]] = None
                        for _k, _key in (
                            ("__nodes", node_id),
                            ("__types", node_type),
                            ("__names", _cfg.get("aka")),
                        ):
                            if _key:
                                _data[_k] = {**(_data.get(_k) or {}), _key: _val}
                        for _key in (node_id, node_type, _cfg.get("aka")):
                            if _key:
                                _data["__outs"] = {**(_data.get("__outs") or {}), _key: _outs}
                        result = {**result, "data": _data}

                    # ── Output Value Mapping: Node Output / Static → Variable (configured order) ──
                    if var_cfg and var_cfg["output"]:
                        for om in var_cfg["output"]:
                            if om["source"] == "static":
                                value = om["static_value"]
                            else:
                                source = find_output(node_type, om["output"], config)
                                if not source:
                                    raise VariableError(
                                        f"Output '{om['output']}' does not exist on node type '{node_type}'."
                                    )
                                value = source["resolve"](result)
                                if value is None:
                                    raise VariableError(
                                        f"Output '{source['label']}' produced no value to store."
                                    )
                                value = resolve_path(value, om.get("path"), source["label"])
                            runtime.assign(om["variable_id"], value)

                    snapshot = runtime.snapshot()
                    if snapshot:
                        result = {**result, "variables": snapshot}
                except PauseRequested as exc:
                    exc.state = run_state
                    exc.variables = runtime.export_values()
                    paused = True
                    raise
                except Exception as exc:
                    error = str(exc)
                    raise
                finally:
                    if event_callback:
                        event_callback(node_id, "trace", {
                            "node_id": node_id,
                            "node_type": node_type,
                            "aka": (config or {}).get("aka") or None,
                            "status": "paused" if paused else ("failed" if error else "passed"),
                            "input": _safe(run_state),
                            "output": _safe(result),
                            "value": _safe(primary_value(node_type, result)),
                            "error": error,
                            "duration_ms": int((time.time() - started) * 1000),
                        })
                        event_callback(node_id, "done")
                return result

            return wrapped

        functions[node.id] = create_wrapped_function(
                node_fn,
                node.data,
                node.id,
                node.type,
                parse_variable_config(node.data, node.type),
        )

    branch_ids = {n.id for n in nodes if n.type in BRANCH_TYPES}
    if_else_ids = {n.id for n in nodes if n.type == "if_else"}
    loop_ids = {n.id for n in nodes if n.type == "loop"}

    def compile_scope(scope, entries):
        members = [n for n in nodes if owners.get(n.id) == scope]
        ids = {n.id for n in members}
        graph = StateGraph(GraphState)
        for n in members:
            graph.add_node(n.id, functions[n.id])
        for nid in entries:
            graph.add_edge(START, nid)

        branch_routes: dict = {}
        for edge in edges:
            if edge.source not in ids or edge.target not in ids:
                continue  # crosses a loop boundary
            if edge.source in loop_ids and edge.sourceHandle == "item":
                continue
            if edge.source in branch_ids:
                handle = getattr(edge, "sourceHandle", None) or "default"
                if edge.source in if_else_ids and handle not in ("true", "false"):
                    continue  # legacy If-Else Default edge: never traversed, never converted
                branch_routes.setdefault(edge.source, {}).setdefault(handle, []).append(edge.target)
            else:
                graph.add_edge(edge.source, edge.target)

        for nid, routes in branch_routes.items():
            graph.add_conditional_edges(nid, _router(nid, routes))

        output_found = False
        for n in members:
            if n.type == "output":
                graph.add_edge(n.id, END)
                output_found = True

        if scope is None and not output_found and members[-1].id not in branch_ids:
            graph.add_edge(members[-1].id, END)

        return graph.compile()

    for loop_id in loop_ids:
        item_targets = list(dict.fromkeys(
            e.target for e in edges
            if e.source == loop_id and e.sourceHandle == "item" and e.target != loop_id
        ))
        if item_targets:
            body = compile_scope(loop_id, item_targets)
            overrides[loop_id] = {
                **overrides.get(loop_id, {}),
                "__body": lambda s, g=body: g.invoke(s, {"recursion_limit": 100}),
            }

    if entry_node_id:
        if entry_node_id not in node_configs:
            raise Exception(f"Resume entry node '{entry_node_id}' not found.")
        entry = entry_node_id
    else:
        # edges returning from a body to its loop don't count as incoming
        targets = {e.target for e in edges if owners.get(e.source) != e.target}
        entry_nodes = [n.id for n in nodes if n.id not in targets and n.id not in owners]

        if not entry_nodes:
            start_nodes = [n.id for n in nodes if n.type == "start"]
            if start_nodes:
                entry = start_nodes[0]
            else:
                raise Exception(
                    "No valid entry node found. Please connect graph properly."
                )
        else:
            entry = entry_nodes[0]

    return compile_scope(None, [entry])