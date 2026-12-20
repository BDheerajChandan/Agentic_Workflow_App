# graph\state.py

from typing import TypedDict, Any, Dict, Optional, List
from langchain_core.documents import Document


class GraphState(TypedDict, total=False):

    input: Any

    # universal flowing value
    current_value: Any

    data: Dict[str, Any]

    final_output: Any

    files: Any

    # audio assets uploaded via the Start node (PostgreSQL-backed)
    audio_assets: Any
    audio_asset_id: Any

    # image assets uploaded via the Start node / Playground (PostgreSQL-backed)
    image_assets: Any
    image_asset_id: Any
    
    # execution-scoped runtime variables (name -> value)
    variables: Dict[str, Any]

    # RAG
    question: str
    docs: List[Document]
    scores: List[float]
    answer: str