from __future__ import annotations

from pathlib import Path

import chromadb
import streamlit as st
from sentence_transformers import SentenceTransformer

from rag.ingestion import load_document_chunks

RAG_DIR = Path(__file__).resolve().parent
CHROMA_DIR = RAG_DIR / "chroma_store"
COLLECTION_NAME = "bosch_knowledge"
EMBEDDING_MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"

TOP_K_DEFAULT = 4
MAX_RELEVANT_DISTANCE = 22.0

_ACRONYM_EXPANSIONS = {
    "lolo": "Leave-One-Lot-Out",
    "oes": "Optical Emission Spectroscopy OES",
    "shap": "SHAP feature importance contribution",
    "qc": "QC quality control",
}


def _expand_query(question: str) -> str:
    """도메인 약어를 풀어써서 임베딩 검색이 원문 표현과 더 잘 매칭되도록 한다."""
    q_lower = question.lower()
    expansions = [full for acr, full in _ACRONYM_EXPANSIONS.items() if acr in q_lower]
    if not expansions:
        return question
    return question + " (" + ", ".join(expansions) + ")"


@st.cache_resource
def _load_embedding_model() -> SentenceTransformer:
    return SentenceTransformer(EMBEDDING_MODEL_NAME)


@st.cache_resource
def _get_collection():
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    model = _load_embedding_model()

    try:
        collection = client.get_collection(COLLECTION_NAME)
        if collection.count() > 0:
            return collection
    except Exception:
        pass

    collection = client.get_or_create_collection(COLLECTION_NAME)
    _build_index(collection, model)
    return collection


def _build_index(collection, model: SentenceTransformer) -> None:
    chunks = load_document_chunks()
    if not chunks:
        return

    texts = [c.text for c in chunks]
    embeddings = model.encode(texts, show_progress_bar=False).tolist()

    collection.upsert(
        ids=[c.doc_id for c in chunks],
        embeddings=embeddings,
        documents=texts,
        metadatas=[
            {"source": c.source, "heading": c.heading, **c.metadata} for c in chunks
        ],
    )


def rebuild_index() -> int:
    """rag/docs/의 문서를 다시 읽어 인덱스를 재구축한다. 반환값은 청크 개수."""
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    model = _load_embedding_model()
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass
    collection = client.get_or_create_collection(COLLECTION_NAME)
    chunks = load_document_chunks()
    if chunks:
        _build_index(collection, model)
    return len(chunks)


def retrieve(
    question: str,
    top_k: int = TOP_K_DEFAULT,
    max_distance: float = MAX_RELEVANT_DISTANCE,
    document_types: list[str] | None = None,
) -> list[dict]:
    """질문과 의미적으로 유사한 문서 청크 top_k개를 반환한다.

    document_types를 지정하면 해당 document_type(들)에 속한 문서에서만 검색한다
    (예: troubleshooting 사례만, 또는 technical_document/process_standard/
    equipment_manual/defect_report만). 지정하지 않으면 전체 컬렉션에서 검색한다.

    반환: [{text, source, heading, distance, document_type, title, document_id}, ...]
    (distance 작을수록 유사). max_distance보다 먼 결과는 "문서에 관련 내용 없음"으로
    보고 제외한다 (근거 없는 청크를 억지로 붙여 답변을 만들지 않기 위함).
    """
    collection = _get_collection()
    if collection.count() == 0:
        return []

    model = _load_embedding_model()
    query_embedding = model.encode([_expand_query(question)]).tolist()

    where = {"document_type": {"$in": document_types}} if document_types else None

    results = collection.query(
        query_embeddings=query_embedding,
        n_results=min(top_k, collection.count()),
        where=where,
    )

    if not results["documents"][0]:
        return []

    hits = []
    for doc, meta, distance in zip(
        results["documents"][0], results["metadatas"][0], results["distances"][0]
    ):
        if distance > max_distance:
            continue
        hits.append(
            {
                "text": doc,
                "source": meta.get("source", ""),
                "heading": meta.get("heading", ""),
                "distance": distance,
                "document_type": meta.get("document_type", ""),
                "title": meta.get("title", ""),
                "document_id": meta.get("document_id", ""),
            }
        )
    return hits
