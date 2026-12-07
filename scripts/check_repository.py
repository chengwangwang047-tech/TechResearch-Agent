"""Check repository conventions without credentials, external APIs, or local archives."""
import ast
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
LOCAL_PREFIXES = ("artifacts/", "docs/learning/", "docs/reports/", "docs/source/", "docs/plans/")


def git(*arguments, input=None):
    return subprocess.run(["git", *arguments], cwd=ROOT, input=input, text=True,
                          capture_output=True, check=False)


def main():
    errors = []
    tracked = git("ls-files", "-z")
    if tracked.returncode:
        raise SystemExit("Run this check inside the project Git checkout")
    for name in filter(None, tracked.stdout.split("\0")):
        if name.startswith(LOCAL_PREFIXES) or name == "report.md":
            errors.append(f"Local archive is still tracked: {name}")

    visible = git("ls-files", "--cached", "--others", "--exclude-standard", "-z")
    python_count = 0
    for name in sorted(set(filter(None, visible.stdout.split("\0")))):
        path = ROOT / name
        if path.is_file() and path.suffix == ".py":
            try:
                ast.parse(path.read_text(encoding="utf-8"), filename=name)
                python_count += 1
            except (SyntaxError, UnicodeError) as exc:
                errors.append(f"Invalid Python source {name}: {type(exc).__name__}")

    ignored = [".env", ".env.local", ".venv/example", ".cache/example", ".data/tasks.sqlite3",
               "artifacts/example/report.md", "docs/learning/example.md", "docs/reports/example.md",
               "docs/source/example.md", "docs/plans/example.md", "report.md"]
    matched = set(git("check-ignore", "--no-index", "--stdin", input="\n".join(ignored) + "\n").stdout.splitlines())
    errors.extend(f"Missing ignore rule: {name}" for name in ignored if name not in matched)
    public = ["README.md", "docs/README.md", ".env.example", "service/api.py", "test_service.py",
              "knowledge/manifest.json", "evaluation/cases/resq_eval_v1.jsonl"]
    accidentally_ignored = git("check-ignore", "--no-index", "--stdin", input="\n".join(public) + "\n").stdout.splitlines()
    errors.extend(f"Required project file is ignored: {name}" for name in accidentally_ignored)

    # Validate the two distributed docs. Local learning archives may be absent after cloning.
    for name in ("README.md", "docs/README.md"):
        path = ROOT / name
        text = re.sub(r"^```.*?^```[^\n]*$", "", path.read_text(encoding="utf-8"), flags=re.M | re.S)
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if "://" in target or target.startswith("#"):
                continue
            destination = unquote(target.split("#", 1)[0])
            if destination and not (path.parent / destination).is_file():
                errors.append(f"Broken documentation link: {name} -> {target}")

    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Repository conventions passed; {python_count} Python files parsed; local archives are ignored")


if __name__ == "__main__":
    main()
