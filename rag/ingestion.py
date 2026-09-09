from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

RAG_DIR = Path(__file__).resolve().parent
DOCS_DIR = RAG_DIR / "docs"

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$", re.MULTILINE)


@dataclass
class DocChunk:
    doc_id: str
    source: str
    heading: str
    text: str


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


def load_document_chunks(docs_dir: Path = DOCS_DIR) -> list[DocChunk]:
    """rag/docs/*.md 파일들을 읽어 헤딩 기준 청크 리스트로 만든다.

    목차성 한 줄짜리 헤딩(예: "### Step 9\n제목만") 등 내용이 거의 없는
    청크는 검색 품질을 해치므로 제외한다.
    """
    chunks: list[DocChunk] = []
    for md_path in sorted(docs_dir.glob("*.md")):
        text = md_path.read_text(encoding="utf-8")
        sections = _split_by_heading(text)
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
                    )
                )
    return chunks
