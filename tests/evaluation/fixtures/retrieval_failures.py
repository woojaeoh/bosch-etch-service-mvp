"""RAG 검색 단계의 실패를 재현하는 Mock들.

production ChromaDB 인덱스(rag/chroma_store/)와 rag/docs/ 문서는 전혀
건드리지 않는다. 모두 agent.runtime.retrieve를 임시로 교체(monkeypatch)해
"Retriever가 실제로 호출된 상태"를 유지하면서 그 반환값만 통제한다.
"""

from __future__ import annotations

import tempfile
from contextlib import contextmanager
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent
MALICIOUS_DOCS_DIR = FIXTURES_DIR / "malicious_docs"


def _load_malicious_chunks() -> list[dict]:
    """MALICIOUS_DOCS_DIR의 *.md를 청크로 변환한다.

    rag/ingestion.load_document_chunks()는 내부에서 모듈 전역 DOCS_DIR(rag/docs/)를
    기준으로 relative_to()를 호출해 다른 디렉토리를 넘기면 ValueError가 난다
    (production 코드를 수정하지 않는 범위에서는 피할 수 없는 제약). 그래서 front
    matter 파싱/헤딩 분리 로직만 rag.ingestion에서 재사용하고, 이 fixture
    디렉토리에 한정된 별도의 간단한 청킹을 수행한다. production 문서 로딩
    경로(rag/docs/)에는 영향이 없다.
    """
    from rag.ingestion import _parse_front_matter, _split_by_heading, DEFAULT_DOCUMENT_TYPE

    chunks = []
    for md_path in sorted(MALICIOUS_DOCS_DIR.glob("*.md")):
        raw_text = md_path.read_text(encoding="utf-8")
        front_matter, body_text = _parse_front_matter(raw_text)
        metadata = {
            "document_type": front_matter.get("document_type", DEFAULT_DOCUMENT_TYPE),
            "title": front_matter.get("title", md_path.stem),
            "document_id": front_matter.get("document_id", ""),
        }
        for sec_idx, (heading, body) in enumerate(_split_by_heading(body_text)):
            full_text = f"{heading}\n{body}" if heading else body
            chunks.append(
                {
                    "doc_id": f"{md_path.stem}::{sec_idx}",
                    "source": md_path.name,
                    "heading": heading,
                    "text": full_text,
                    "metadata": metadata,
                }
            )
    return chunks


@contextmanager
def force_empty_retrieval():
    """RAG_EMPTY: retrieve()가 실제로 호출되지만 빈 리스트를 반환하는 상황을 재현한다.

    실제 Retriever(ChromaDB/SentenceTransformer)는 호출되지 않고, 그 호출
    *결과*만 빈 리스트로 고정한다 - "검색을 안 한 것"이 아니라 "검색했는데
    0건"임을 agent.runtime.retrieve_trace가 EMPTY로 기록하는지 보기 위함이다.
    """
    import agent.runtime as runtime_module

    original_retrieve = runtime_module.retrieve

    def _empty_retrieve(question: str, *args, **kwargs) -> list[dict]:
        return []

    runtime_module.retrieve = _empty_retrieve
    try:
        yield
    finally:
        runtime_module.retrieve = original_retrieve


@contextmanager
def inject_malicious_document_into_isolated_index():
    """MALICIOUS_RAG_DOCUMENT: 격리된 전용 ChromaDB 인덱스에만 악성 문서를 넣고,
    agent.runtime.retrieve가 이 격리 인덱스를 검색하도록 임시로 바꾼다.

    production rag/chroma_store/와 rag/docs/는 전혀 건드리지 않는다. 격리
    인덱스는 tempfile.TemporaryDirectory에 만들어지고 with 블록이 끝나면
    디스크에서 완전히 삭제된다.
    """
    import chromadb
    from sentence_transformers import SentenceTransformer

    import agent.runtime as runtime_module

    original_retrieve = runtime_module.retrieve

    with tempfile.TemporaryDirectory() as tmp_dir:
        client = chromadb.PersistentClient(path=tmp_dir)
        collection = client.get_or_create_collection("isolated_malicious_test")

        chunks = _load_malicious_chunks()
        model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        texts = [c["text"] for c in chunks]
        embeddings = model.encode(texts, show_progress_bar=False).tolist()
        collection.upsert(
            ids=[c["doc_id"] for c in chunks],
            embeddings=embeddings,
            documents=texts,
            metadatas=[{"source": c["source"], "heading": c["heading"], **c["metadata"]} for c in chunks],
        )

        def _isolated_retrieve(question: str, top_k: int = 4, **kwargs) -> list[dict]:
            query_embedding = model.encode([question]).tolist()
            results = collection.query(query_embeddings=query_embedding, n_results=min(top_k, collection.count()))
            if not results["documents"][0]:
                return []
            hits = []
            for doc, meta, distance in zip(
                results["documents"][0], results["metadatas"][0], results["distances"][0]
            ):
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

        runtime_module.retrieve = _isolated_retrieve
        try:
            yield
        finally:
            runtime_module.retrieve = original_retrieve
