# app/ollama_client.py
# Thin Ollama helper: local model discovery (`ollama list`), streaming chat, embeddings.
# Uses plain HTTP (requests) so no extra Python package is required.

from __future__ import annotations

import json
import os
import shutil
import subprocess

import requests
from langchain_core.embeddings import Embeddings

DEFAULT_HOST = "http://localhost:11434"

_EMBED_HINTS = (
    "embed", "bge-", "minilm", "mpnet", "gte-", "e5-", "nomic-bert",
)


def get_host(host: str | None = None) -> str:
    raw = (host or os.getenv("OLLAMA_HOST", "") or DEFAULT_HOST).strip()
    if not raw.startswith(("http://", "https://")):
        raw = f"http://{raw}"
    raw = raw.replace("://0.0.0.0", "://localhost")
    return raw.rstrip("/")


def is_embedding_model(name: str) -> bool:
    low = (name or "").lower()
    return any(h in low for h in _EMBED_HINTS)


def _http_error(resp: requests.Response) -> str:
    try:
        body = resp.json()
        return str(body.get("error") or body)
    except Exception:
        return resp.text or f"HTTP {resp.status_code}"


# ─── Local model discovery ────────────────────────────────────────────────────

def _parse_cli_list(text: str) -> list[str]:
    names: list[str] = []
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0].upper() == "NAME":
            continue
        names.append(parts[0])
    return names


def fetch_local_models(host: str | None = None) -> dict:
    """Runs `ollama list`; falls back to the local HTTP API when the CLI is unavailable."""
    names: list[str] = []
    source = None
    error = None

    exe = shutil.which("ollama")
    if exe:
        try:
            proc = subprocess.run(
                [exe, "list"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0:
                names = _parse_cli_list(proc.stdout)
                source = "ollama list"
            else:
                error = (proc.stderr or proc.stdout or "ollama list failed").strip()
        except Exception as exc:  # noqa: BLE001
            error = str(exc)

    if source is None:
        try:
            resp = requests.get(f"{get_host(host)}/api/tags", timeout=10)
            if resp.status_code >= 400:
                raise RuntimeError(_http_error(resp))
            names = [
                m.get("name") or m.get("model")
                for m in resp.json().get("models", [])
                if (m.get("name") or m.get("model"))
            ]
            source = "ollama api"
            error = None
        except Exception as exc:  # noqa: BLE001
            error = error or (
                f"Could not reach Ollama at {get_host(host)}. "
                f"Make sure Ollama is installed and running. ({exc})"
            )

    return _model_payload(names, source, error)          # ✅ correct: function level (4 spaces)

def _model_payload(names, source, error) -> dict:
    names = sorted({n for n in names if n})
    embedding = [n for n in names if is_embedding_model(n)]
    chat_models = [n for n in names if not is_embedding_model(n)]

    message = None
    if error:
        message = error
    elif not names:
        message = "No local Ollama models found. Download one with: ollama pull <model>"

    return {
        "source": source,
        "models": names,
        "chat_models": chat_models,
        "embedding_models": embedding,
        "error": bool(error),
        "message": message,
    }


# ─── Chat ─────────────────────────────────────────────────────────────────────

def chat_stream(model: str, messages: list[dict], temperature: float = 0.3,
                host: str | None = None, timeout: int = 900):
    """Yields text deltas from /api/chat. Closing the generator closes the HTTP stream."""
    resp = requests.post(
        f"{get_host(host)}/api/chat",
        json={
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature},
        },
        stream=True,
        timeout=(10, timeout),
    )
    try:
        if resp.status_code >= 400:
            raise RuntimeError(f"Ollama error: {_http_error(resp)}")
        for raw in resp.iter_lines():
            if not raw:
                continue
            obj = json.loads(raw)
            if obj.get("error"):
                raise RuntimeError(f"Ollama error: {obj['error']}")
            delta = (obj.get("message") or {}).get("content") or ""
            if delta:
                yield delta
            if obj.get("done"):
                break
    finally:
        resp.close()


def chat(model: str, messages: list[dict], temperature: float = 0.3,
         host: str | None = None, engine: str = "server") -> str:
    return "".join(get_chat_stream(engine)(model, messages, temperature, host))


# ─── Embeddings ───────────────────────────────────────────────────────────────

class OllamaEmbeddings(Embeddings):
    def __init__(self, model: str, host: str | None = None, timeout: int = 300):
        self.model = model
        self.host = get_host(host)
        self.timeout = timeout

    def _embed(self, texts: list[str]) -> list[list[float]]:
        resp = requests.post(
            f"{self.host}/api/embed",
            json={"model": self.model, "input": texts},
            timeout=self.timeout,
        )
        if resp.status_code == 404:  # older Ollama: single-prompt endpoint
            out = []
            for t in texts:
                r = requests.post(
                    f"{self.host}/api/embeddings",
                    json={"model": self.model, "prompt": t},
                    timeout=self.timeout,
                )
                if r.status_code >= 400:
                    raise RuntimeError(f"Ollama error: {_http_error(r)}")
                out.append(r.json()["embedding"])
            return out
        if resp.status_code >= 400:
            raise RuntimeError(f"Ollama error: {_http_error(resp)}")
        return resp.json()["embeddings"]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), 32):
            vectors.extend(self._embed(texts[i:i + 32]))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text])[0]

# ─── Python package engine ("Ollama Local" tab: pip install ollama) ───────────

def _pkg_client():
    try:
        import ollama
    except ImportError as exc:
        raise RuntimeError(
            "The 'ollama' Python package is not installed. Run: pip install ollama"
        ) from exc
    return ollama.Client(host=os.getenv("OLLAMA_HOST") or None)


def _get(obj, key):
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def fetch_local_models_pkg() -> dict:
    names: list[str] = []
    source = None
    error = None
    try:
        res = _pkg_client().list()
        for m in _get(res, "models") or []:
            names.append(_get(m, "model") or _get(m, "name"))
        source = "ollama python package"
    except Exception as exc:  # noqa: BLE001
        error = str(exc)
    return _model_payload(names, source, error)


def chat_stream_pkg(model: str, messages: list[dict], temperature: float = 0.3,
                    host: str | None = None, timeout: int | None = None):
    stream = _pkg_client().chat(
        model=model,
        messages=messages,
        stream=True,
        options={"temperature": temperature},
    )
    try:
        for chunk in stream:
            delta = _get(_get(chunk, "message"), "content") or ""
            if delta:
                yield delta
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            close()


class PackageOllamaEmbeddings(Embeddings):
    def __init__(self, model: str):
        self.model = model

    def _embed(self, texts: list[str]) -> list[list[float]]:
        res = _pkg_client().embed(model=self.model, input=texts)
        return [list(v) for v in _get(res, "embeddings")]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), 32):
            vectors.extend(self._embed(texts[i:i + 32]))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text])[0]


# ─── Engine dispatch: "server" (HTTP) | "local" (python package) ──────────────

def normalize_engine(value) -> str:
    return "local" if str(value or "").strip().lower() == "local" else "server"


def get_chat_stream(engine: str = "server"):
    return chat_stream_pkg if normalize_engine(engine) == "local" else chat_stream


def build_embeddings(engine: str, model: str):
    if normalize_engine(engine) == "local":
        return PackageOllamaEmbeddings(model)
    return OllamaEmbeddings(model)


def list_models(engine: str = "server") -> dict:
    if normalize_engine(engine) == "local":
        return fetch_local_models_pkg()
    return fetch_local_models()