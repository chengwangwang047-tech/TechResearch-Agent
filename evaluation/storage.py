"""Versioned, resumable experiment records. Secrets/config credentials are never serialized."""
import hashlib
import json
import os
import platform
import subprocess
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    """Atomic replace of an owned result; completed case files are skipped by runners."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                        encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def append_event(path, data):
    with Path(path).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n")
        stream.flush()


def environment():
    packages = {}
    for name in ("jieba", "rank-bm25", "fastembed", "qdrant-client", "httpx", "langgraph"):
        try:
            packages[name] = version(name)
        except ModuleNotFoundError:
            packages[name] = None
    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                         capture_output=True, check=False)
    # Hash only Python source, requirements and non-secret RAG configuration, never .env.
    files = [*ROOT.glob("*.py"), *ROOT.glob("evaluation/*.py"), *ROOT.glob("rag/*.py"),
             ROOT / "requirements.txt", ROOT / "rag-runtime.json"]
    return {"python": platform.python_version(), "packages": packages,
            "git_head": git.stdout.strip(),
            "code_hash": digest({str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in sorted(files) if p.is_file()})}


def start_run(kind, config, directory=None):
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    path = Path(directory) if directory else ROOT / "artifacts/day6/runs" / (
        now.strftime("%Y%m%dT%H%M%S") + "_" + kind + "_" + uuid4().hex[:8])
    path.mkdir(parents=True, exist_ok=True)
    metadata = path / "run.json"
    current_environment = environment()
    if metadata.exists():
        saved = read_json(metadata)
        if saved["kind"] != kind or saved["config"] != config:
            raise ValueError("Run configuration changed; use a new run directory")
        if saved["environment"]["code_hash"] != current_environment["code_hash"]:
            raise ValueError("Code changed; preserve the old run and choose a new directory")
    else:
        if any(path.iterdir()):
            raise ValueError("Nonempty directory without run metadata")
        write_json(metadata, {"kind": kind, "created_at": now.isoformat(), "config": config,
                              "environment": current_environment})
    return path
