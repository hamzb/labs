"""Merge main and tool instruction files into one build-time AGENTS.md."""
from pathlib import Path
import sys


def compile_instructions(directory):
    sources = [source for group in ("main", "tools")
               for source in sorted((directory / group).rglob("*")) if source.is_file()]
    if not sources:
        raise ValueError("no instruction files found under main/ or tools/")
    (directory / "AGENTS.md").write_text("\n".join(
        f"## Source: instructions/{source.relative_to(directory)}\n\n{source.read_text(encoding='utf-8').strip()}\n"
        for source in sources
    ), encoding="utf-8")


if __name__ == "__main__":
    try:
        compile_instructions(Path(sys.argv[1]))
    except (OSError, ValueError, IndexError):
        sys.exit("cannot compile packaged instructions; provide UTF-8 text files under main/ or tools/")
