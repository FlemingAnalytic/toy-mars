"""The twelve programs run, and the book still builds from them.

Nothing here checks their arithmetic. They are deliberately simplified
models and pinning them to anything would defeat the point of having them.
What this checks is the promise the README makes: clone the repository, type
the command, get output rather than a traceback, on nothing but the standard
library.

    python3 -m pytest          (pytest is the only thing you need installed,
                                and only to run these - not the lessons)
"""

from __future__ import annotations

import ast
import importlib.util
import re
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LESSONS = sorted(ROOT.glob("lesson*.py"))


def _build_book():
    spec = importlib.util.spec_from_file_location(
        "build_book", ROOT / "book" / "build_book.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bb = _build_book()


# --- the lessons ------------------------------------------------------------


def test_there_are_twelve() -> None:
    """A glob that silently matched nothing would make everything below pass."""
    assert len(LESSONS) == 12


@pytest.mark.parametrize("path", LESSONS, ids=lambda p: p.stem)
def test_lesson_runs(path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sys.path.insert(0, str(ROOT))
    try:
        with pytest.raises(SystemExit) as exc:
            runpy.run_path(str(path), run_name="__main__")
    finally:
        sys.path.remove(str(ROOT))

    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "TRY THIS" in out, "every lesson ends with its exercises"
    assert len(out.splitlines()) > 20


@pytest.mark.parametrize("path", LESSONS, ids=lambda p: p.stem)
def test_run_command_matches_this_layout(path: Path) -> None:
    """The docstring's command must be the one that actually works here.

    These files are mirrored out of a repository where they live in learn/
    and the command carries that prefix. The mirror rewrites it. If that
    rewrite is ever missed, the book prints a run line that does not work -
    in the chapter heading, in the docstring and in the README at once.
    """
    doc = ast.get_docstring(ast.parse(path.read_text())) or ""
    command = next((ln.strip() for ln in doc.splitlines()
                    if ln.strip().startswith("python3 ")), "")
    assert command == f"python3 {path.name}", f"{path.name} says {command!r}"


def test_only_the_standard_library() -> None:
    """The whole promise of this repository.

    ``-E -s`` ignores PYTHONPATH and the user site directory, so an import of
    anything installed would fail here. Not ``-I``: that also drops the
    script's own directory, which is how the lessons find ``toolkit``.
    """
    result = subprocess.run(
        [sys.executable, "-E", "-s", str(ROOT / "lesson12_the_whole_mission.py")],
        capture_output=True, text=True, timeout=120, cwd=str(ROOT),
    )
    assert result.returncode == 0, result.stderr
    assert "TRY THIS" in result.stdout


def test_run_all_runs_all() -> None:
    result = subprocess.run([sys.executable, str(ROOT / "run_all.py")],
                            capture_output=True, text=True, timeout=300,
                            cwd=str(ROOT))
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("TRY THIS") == 12


# --- the book ---------------------------------------------------------------


def test_highlight_preserves_every_character() -> None:
    """Strip the markup back out and you must get the source you put in."""
    source = (ROOT / "lesson06_store_and_forward.py").read_text()
    plain = re.sub(r"</?span[^>]*>", "", bb.highlight(source))
    for entity, char in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"),
                         ("&quot;", '"'), ("&#x27;", "'")):
        plain = plain.replace(entity, char)
    assert plain == source


@pytest.mark.parametrize("path", LESSONS, ids=lambda p: p.stem)
def test_every_lesson_parses_into_a_chapter(path: Path) -> None:
    doc = ast.get_docstring(ast.parse(path.read_text()))
    title, command, prose, blocks = bb.split_docstring(doc)

    assert title and not title.startswith("Lesson")
    assert command.startswith("python3 ")
    assert any(kind == "p" for kind, _ in prose), "no prose survived"
    # Every chapter names the module of the production system it models. That
    # system is not in this repository, so the path cannot be checked - only
    # that the pointer is there and looks like one.
    assert blocks.get("The real thing", "").startswith("marsnet/")


def test_book_builds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", [
        "build_book.py", "--no-pdf",
        "--lessons", str(ROOT),
        "--template", str(ROOT / "book" / "template.html"),
        "--out-dir", str(tmp_path),
    ])
    assert bb.main() == 0

    book = (tmp_path / "toy-mars.html").read_text()
    assert "__CHAPTERS__" not in book and "__CONTENTS__" not in book
    assert book.count('<section class="chapter">') == 12
    # The output really was captured, not left as a placeholder.
    assert "1,204 ppb marzite" in book
    assert "REFUSED" in book


def test_committed_pdf_is_current() -> None:
    """The PDF in the repository should match the programs beside it.

    Only a page-count sanity check - regenerating the PDF here would need a
    renderer. If a lesson grows enough to change the length, this says so
    rather than letting the download drift from the source.
    """
    pdf = ROOT / "toy-mars.pdf"
    if not pdf.exists():
        pytest.skip("no committed PDF")
    pages = bb.page_count(pdf)
    claimed = re.search(r"(\d+)\s+pages", (ROOT / "README.md").read_text())
    assert claimed, "the README should say how long the book is"
    assert int(claimed.group(1)) == pages, (
        f"README says {claimed.group(1)} pages, the committed PDF has {pages}")
