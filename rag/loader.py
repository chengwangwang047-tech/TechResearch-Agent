from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Document:
    source: str
    content: str
    project: str
    version: str


def load_markdown(root: Path, *, project: str, version: str) -> list[Document]:
    root = root.resolve(strict=True)
    if not root.is_dir() or not project.strip() or not version.strip():
        raise ValueError("Knowledge root, project and version are required")
    docs = []
    for path in sorted(root.rglob("*.md")):
        # Never follow a linked file out of the selected knowledge root.
        if not path.resolve().is_relative_to(root):
            raise ValueError("Knowledge file escapes root")
        content = path.read_text(encoding="utf-8").strip()
        if content:
            docs.append(Document(path.relative_to(root).as_posix(), content, project, version))
    return docs
