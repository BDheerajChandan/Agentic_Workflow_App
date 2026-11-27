"""
app/nodes/ollama.py
Ollama node — runs fully on locally downloaded Ollama models.

task = "generate"           -> chat model answers (optionally using docs/context from upstream)
task = "retrieve"           -> embedding model + source -> top-k docs (alternate to RAG Retrieve)
task = "retrieve_generate"  -> retrieve, then generate (Retrieve + Generate in one node)
"""

import hashlib

from langchain_core.documents import Document

from app.files.text import plain_text
from app.ollama_client import build_embeddings, chat, get_chat_stream, normalize_engine
from app.streaming import GenerationCancelled  # noqa: F401  (propagates from the token callback)

DEFAULT_RAG_SYSTEM_PROMPT = (
    "Answer ONLY from provided context. "
    "If casual greeting, respond human-like."
)
DEFAULT_SYSTEM_PROMPT = "You are a helpful assistant."


def _retrieve(question, cfg):
    from langchain_chroma import Chroma
    from app.rag.retriever import (
        CHROMA_DIR, _collection_name, chunk_documents,
        load_local_documents, load_nonlocal_documents,
    )

    embedding_model = str(cfg.get("embedding_model", "")).strip()
    if not embedding_model:
        raise ValueError(
            "Ollama node: no embedding model selected. "
            "Click 'Fetch local models' and choose an embedding model."
        )
    source = str(cfg.get("source", "")).strip()
    if not source:
        raise ValueError(
            "Ollama node has no source configured. "
            "Set a source (local path or URL) in the node's Settings panel."
        )

    locality = str(cfg.get("source_locality", "nonlocal")).strip().lower()
    source_type = str(cfg.get("source_type", "")).strip() or None
    chunk_size = int(cfg.get("chunk_size") or 500)
    chunk_overlap = int(cfg.get("chunk_overlap") or 100)
    k = int(cfg.get("k") or 5)

    raw_docs = (
        load_local_documents(source) if locality == "local"
        else load_nonlocal_documents(source, source_type)
    )
    chunks = chunk_documents(raw_docs, chunk_size=chunk_size, chunk_overlap=chunk_overlap)

    vs = Chroma(
        persist_directory=str(CHROMA_DIR),
        collection_name=_collection_name(source, "ollama", embedding_model),
        embedding_function=build_embeddings(normalize_engine(cfg.get("ollama_engine")), embedding_model),
    )
    ids = [
        hashlib.sha1(f"{source}|{i}|{c.page_content}".encode("utf-8")).hexdigest()
        for i, c in enumerate(chunks)
    ]
    vs.add_documents(chunks, ids=ids)

    results = vs.similarity_search_with_score(question, k=k)
    docs = [d for d, _ in results]
    scores = [round((1 / (1 + s)) * 100, 2) for _, s in results]
    return docs, scores


def _generate(state, question, docs, cfg):
    engine = normalize_engine(cfg.get("ollama_engine"))
    model = str(cfg.get("chat_model", "")).strip()
    if not model:
        raise ValueError(
            "Ollama node: no chat model selected. "
            "Click 'Fetch local models' and choose a model."
        )
    temperature = cfg.get("temperature")
    try:
        temperature = float(temperature) if temperature not in (None, "") else 0.3
    except (TypeError, ValueError):
        temperature = 0.3

    override = state.get("variable_context")
    context = (
        str(override) if override is not None
        else "\n\n".join(d.page_content for d in docs)
    )

    system_prompt = str(cfg.get("system_prompt", "")).strip() or (
        DEFAULT_RAG_SYSTEM_PROMPT if context.strip() else DEFAULT_SYSTEM_PROMPT
    )
    user_prompt = str(cfg.get("user_prompt", "")).strip()

    user_has_context = "{context}" in user_prompt
    if user_prompt:
        human = user_prompt.replace("{context}", context)
        if "{question}" in human:
            human = human.replace("{question}", str(question))
        else:
            human = f"{human}\n\nQuestion: {question}"
    else:
        human = f"Question: {question}"

    system = system_prompt
    if context.strip() and not user_has_context:
        system = f"{system_prompt}\n\nContext:\n{context}"

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": human},
    ]

    print("\n" + "=" * 60)
    print("🦙 OLLAMA GENERATION STARTED")
    print("=" * 60)
    print(f"❓ Question : {question}")
    print(f"🔌 Engine   : {engine}")
    print(f"🧩 Model    : {model}")
    print(f"📄 Docs     : {len(docs)}")

    stream = cfg.get("__stream")
    if callable(stream):
        node_id = cfg.get("__node_id")
        parts = []
        gen = get_chat_stream(engine)(model, messages, temperature)
        try:
            for delta in gen:
                parts.append(delta)
                stream(node_id, delta)
        finally:
            gen.close()
        answer = "".join(parts)
        if not answer.strip():
            raise ValueError("Ollama: the model returned an empty response.")
    else:
        answer = chat(model, messages, temperature, engine=engine)

    print("\n💡 GENERATED ANSWER:\n")
    print(answer)
    print("\n" + "=" * 60 + "\n")
    return answer


def ollama_node(state, config):
    cfg = config or {}
    task = str(cfg.get("task", "generate")).strip().lower()
    if task not in ("generate", "retrieve", "retrieve_generate"):
        task = "generate"

    question = plain_text(
        state.get("current_value") or state.get("question") or state.get("input")
    )

    docs = state.get("docs", []) or []
    scores = state.get("scores", []) or []

    if task in ("retrieve", "retrieve_generate"):
        docs, scores = _retrieve(question, cfg)

    avg_confidence = round(sum(scores) / len(scores), 2) if scores else 0
    base_data = {**state.get("data", {})}

    if task == "retrieve":
        return {
            **state,
            "current_value": question,
            "question": question,
            "docs": docs,
            "scores": scores,
            "data": {
                **base_data,
                "retrieved_docs": len(docs),
                "confidence_scores": scores,
                "average_confidence": avg_confidence,
            },
        }

    answer = _generate(state, question, docs, cfg)

    return {
        **state,
        "current_value": answer,
        "answer": answer,
        "question": question,
        "docs": docs,
        "scores": scores,
        "final_output": {
            "answer": answer,
            "confidence": avg_confidence,
            "documents_used": len(docs),
        },
        "data": {
            **base_data,
            "answer": answer,
            "confidence": avg_confidence,
            "average_confidence": avg_confidence,
            "documents_used": len(docs),
        },
    }
