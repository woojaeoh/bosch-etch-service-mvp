from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

RAG_DIR = Path(__file__).resolve().parent
DOCS_DIR = RAG_DIR / "docs"

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$", re.MULTILINE)
_FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?\n)---\s*\n?", re.DOTALL)

DEFAULT_DOCUMENT_TYPE = "technical_document"


@dataclass
class DocChunk:
    doc_id: str
    source: str
    heading: str
    text: str
    metadata: dict = field(default_factory=dict)


def _parse_front_matter(text: str) -> tuple[dict, str]:
    """문서 맨 앞 YAML front matter(--- ... ---)를 파싱하고 (metadata, 본문)을 반환한다.

    front matter가 없으면 빈 dict + 원문 그대로를 반환한다(기존 문서와 호환).
    """
    match = _FRONT_MATTER_RE.match(text)
    if not match:
        return {}, text
    try:
        metadata = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        return {}, text
    if not isinstance(metadata, dict):
        return {}, text
    body = text[match.end():]
    return metadata, body


def _split_by_heading(markdown_text: str) -> list[tuple[str, str]]:
    """마크다운을 '#'~'###' 헤딩 기준으로 (heading, body) 쌍으로 나눈다."""
    matches = list(_HEADING_RE.finditer(markdown_text))
    if not matches:
        return [("", markdown_text.strip())]

    sections = []
    for i, m in enumerate(matches):
        heading = m.group(2).strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown_text)
        body = markdown_text[start:end].strip()
        if body:
            sections.append((heading, body))
    return sections


def _chunk_section(heading: str, body: str, max_chars: int = 1200) -> list[str]:
    """섹션이 너무 길면 문단(빈 줄) 단위로 다시 묶어 max_chars 근처로 나눈다."""
    if len(body) <= max_chars:
        return [body]

    paragraphs = [p.strip() for p in body.split("\n\n") if p.strip()]
    chunks = []
    current = ""
    for p in paragraphs:
        if current and len(current) + len(p) + 2 > max_chars:
            chunks.append(current)
            current = p
        else:
            current = f"{current}\n\n{p}" if current else p
    if current:
        chunks.append(current)
    return chunks


MIN_CHUNK_CHARS = 40

_CHROMA_METADATA_FIELDS = (
    "document_id",
    "title",
    "document_type",
    "process_type",
    "equipment_type",
    "equipment_id",
    "version",
    "created_at",
    "security_level",
)


def _normalize_metadata(front_matter: dict, md_path: Path) -> dict:
    """front matter를 Chroma metadata로 쓸 수 있게 정리한다.

    Chroma metadata 값은 str/int/float/bool만 허용하므로 tags(list)는 콤마 join한다.
    front matter가 없는 기존 문서는 document_type=technical_document로 기본 분류한다
    (계획서 4절의 document_type 목록 중 순수 기술/모델링 문서에 해당).
    """
    metadata = {field: front_matter.get(field, "") for field in _CHROMA_METADATA_FIELDS}
    if not metadata["document_type"]:
        metadata["document_type"] = DEFAULT_DOCUMENT_TYPE
    if not metadata["title"]:
        metadata["title"] = md_path.stem

    tags = front_matter.get("tags")
    metadata["tags"] = ", ".join(tags) if isinstance(tags, list) else (tags or "")
    metadata["source_path"] = str(md_path.relative_to(DOCS_DIR))
    return metadata


def load_document_chunks(docs_dir: Path = DOCS_DIR) -> list[DocChunk]:
    """rag/docs/ 아래 모든 하위 폴더를 포함해 *.md 파일을 읽어 헤딩 기준 청크 리스트로 만든다.

    각 파일 맨 앞의 YAML front matter를 metadata(document_type 등)로 파싱하고,
    본문은 기존과 동일하게 헤딩 단위로 chunking한다.
    목차성 한 줄짜리 헤딩(예: "### Step 9\n제목만") 등 내용이 거의 없는
    청크는 검색 품질을 해치므로 제외한다.
    """
    chunks: list[DocChunk] = []
    for md_path in sorted(docs_dir.rglob("*.md")):
        raw_text = md_path.read_text(encoding="utf-8")
        front_matter, body_text = _parse_front_matter(raw_text)
        metadata = _normalize_metadata(front_matter, md_path)

        sections = _split_by_heading(body_text)
        for sec_idx, (heading, body) in enumerate(sections):
            if len(body) < MIN_CHUNK_CHARS:
                continue
            sub_chunks = _chunk_section(heading, body)
            for sub_idx, sub_text in enumerate(sub_chunks):
                doc_id = f"{md_path.stem}::{sec_idx}::{sub_idx}"
                full_text = f"{heading}\n{sub_text}" if heading else sub_text
                chunks.append(
                    DocChunk(
                        doc_id=doc_id,
                        source=md_path.name,
                        heading=heading,
                        text=full_text,
                        metadata=metadata,
                    )
                )
    return chunks
