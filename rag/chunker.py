import hashlib
import json
import re
from dataclasses import asdict, dataclass
from uuid import NAMESPACE_URL, uuid5

from rag.loader import Document

RULE_VERSION = "heading-token-v1"


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    project: str
    version: str
    source: str
    section: str
    content: str
    content_hash: str
    token_count: int
    ordinal: int
    chunk_rule: str

    @property
    def point_id(self) -> str:
        return str(uuid5(NAMESPACE_URL, "techresearch:chunk:" + self.chunk_id))

    def payload(self) -> dict:
        return asdict(self)


def sections(text: str):
    """ATX headings outside fenced code; hierarchy stays attached to every body."""
    stack, body = [], []
    fence = None
    for line in text.splitlines():
        match_fence = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if match_fence:
            marker = match_fence[1]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line) if fence is None else None
        if heading:
            if any(part.strip() for part in body):
                yield " > ".join(title for _, title in stack) or "正文", "\n".join(body).strip()
            level, title = len(heading[1]), heading[2]
            stack = [(n, t) for n, t in stack if n < level] + [(level, title)]
            body = []
        else:
            body.append(line)
    if any(part.strip() for part in body):
        yield " > ".join(title for _, title in stack) or "正文", "\n".join(body).strip()


def chunk_document(document: Document, tokenizer, *, max_tokens=400, overlap=48) -> list[Chunk]:
    """Use real tokenizer offsets; preserve exact original body substrings."""
    if max_tokens < 16 or not 0 <= overlap < max_tokens // 2:
        raise ValueError("Invalid chunk token window")
    chunks = []
    for section, body in sections(document.content):
        encoding = tokenizer.encode(body, add_special_tokens=False)
        offsets = [(a, b) for a, b in encoding.offsets if b > a]
        start = 0
        while start < len(offsets):
            end = min(start + max_tokens, len(offsets))
            # Prefer a paragraph/sentence boundary near the end of a long section.
            if end < len(offsets):
                lower = start + max_tokens * 3 // 4
                for candidate in range(end, lower, -1):
                    boundary = body[offsets[candidate - 1][1] - 1:offsets[candidate][0] + 1]
                    if any(mark in boundary for mark in ("\n", "。", "；", ";")):
                        end = candidate
                        break
            content = body[offsets[start][0]:offsets[end - 1][1]].strip()
            if content and any(ch.isalnum() for ch in content):
                content_hash = hashlib.sha256(content.encode()).hexdigest()
                ordinal = len(chunks)
                identity = [RULE_VERSION, max_tokens, overlap, document.project, document.version,
                            document.source, section, ordinal, content_hash]
                chunk_id = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
                chunks.append(Chunk(chunk_id, document.project, document.version, document.source,
                                    section, content, content_hash, end - start, ordinal, RULE_VERSION))
            if end == len(offsets):
                break
            start = end - overlap
    return chunks
