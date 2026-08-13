#!/usr/bin/env python3
"""Turn learn/ into a book - a web page and a PDF somebody can download.

    python3 scripts/build_book.py            -> dist/toy-mars.html + .pdf
    python3 scripts/build_book.py --no-pdf   -> just the HTML

Same shape as build_viz.py and build_consoles.py: a hand-written template in
assets/, filled at build time, output to disposable dist/.

The thing worth knowing about this script is that it does not transcribe
anything. Each chapter's prose *is* the lesson's module docstring, the
listing *is* the source file, and the terminal output *is* what that file
printed when the book was built - captured by running it in a subprocess.
A book of program output that was assembled by hand is a book of claims; one
that cannot disagree with the programs is evidence. It also means the book
cannot go stale without the build failing or the numbers changing.

Highlighting uses Python's own ``tokenize``, so the colours agree with the
parser rather than with a regular expression's opinion of it - no
third-party dependency, and f-strings, nested quotes and decorators come out
right for free.

PDF rendering tries WeasyPrint first and headless Chrome second. Both
produce a book; WeasyPrint additionally supports CSS ``string-set``, which
is what puts the chapter title at the top of every page. If neither is
present the HTML is still written, and it prints correctly from any browser.
"""

from __future__ import annotations

import argparse
import html
import io
import keyword
import re
import shutil
import subprocess
import sys
import tokenize
import zlib
from datetime import date
from pathlib import Path

#: Defaults are this repository's layout. They are overridable because the
#: same twelve programs are also published on their own, with the lessons at
#: the root of that tree rather than under learn/ - and one builder that
#: takes paths beats two builders that drift apart.
ROOT = Path(__file__).resolve().parent.parent
LESSONS_DIR = ROOT / "learn"
TEMPLATE = ROOT / "assets" / "book_template.html"
OUT_DIR = ROOT / "dist"
OUT_HTML = OUT_DIR / "toy-mars.html"
OUT_PDF = OUT_DIR / "toy-mars.pdf"

#: Labelled blocks in a lesson docstring, in the order the book shows them.
#: Anything else at the left margin followed by an indented block is treated
#: as one of these too, which is how chapter 7's warning gets picked up.
MEET_LABELS = ("Python you will meet", "Mars you will meet", "The real thing")
WARN_LABEL = "A WARNING ABOUT THIS TOY"

_BUILTINS = frozenset(dir(__builtins__) if isinstance(__builtins__, dict)
                      else dir(__builtins__))


# --------------------------------------------------------------------------
# Syntax highlighting
# --------------------------------------------------------------------------


def _span(escaped: str, cls: str) -> str:
    """Wrap text in a class, one span per line.

    A docstring or a triple-quoted block is a *single* token spanning many
    lines. Emitting it as one span would leave that span straddling the
    newlines that ``numbered`` later splits on, and every line of the
    listing after the first docstring would come out as a fragment of a
    broken element. Closing at each newline costs a few bytes and makes the
    output splittable by construction.
    """
    if not cls:
        return escaped
    return "\n".join(f'<span class="{cls}">{part}</span>' if part else ""
                     for part in escaped.split("\n"))


def highlight(source: str) -> str:
    """Python source -> HTML, with a class on every interesting token.

    Walks the token stream and copies the *gaps* between tokens verbatim, so
    every space, blank line and alignment in the original survives. Anything
    that reformats whitespace here would silently reflow code whose columns
    were chosen by a person.
    """
    out: list[str] = []
    row, col = 1, 0
    lines = source.splitlines(keepends=True)
    prev_kw = ""

    def gap(to_row: int, to_col: int) -> None:
        """Emit untokenised text between the cursor and (to_row, to_col)."""
        nonlocal row, col
        while (row, col) < (to_row, to_col):
            line = lines[row - 1] if row <= len(lines) else ""
            if row < to_row:
                out.append(html.escape(line[col:]))
                row, col = row + 1, 0
            else:
                out.append(html.escape(line[col:to_col]))
                col = to_col

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except tokenize.TokenError:
        # A file that will not tokenise is a bug worth seeing, not one worth
        # hiding behind an unhighlighted listing.
        raise

    for tok in tokens:
        if tok.type in (tokenize.ENCODING, tokenize.ENDMARKER):
            continue
        gap(*tok.start)
        text = html.escape(tok.string)
        cls = ""

        if tok.type == tokenize.NAME:
            if keyword.iskeyword(tok.string):
                cls = "k"
            elif prev_kw in ("def", "class"):
                cls = "fn"
            elif tok.string in _BUILTINS:
                cls = "bn"
            prev_kw = tok.string
        elif tok.type == tokenize.STRING:
            cls = "s"
        elif tok.type == tokenize.NUMBER:
            cls = "n"
        elif tok.type == tokenize.COMMENT:
            cls = "c"
        elif tok.type == tokenize.OP:
            cls = "dec" if tok.string == "@" and tok.start[1] == 0 else "o"
            prev_kw = ""
        elif getattr(tokenize, "FSTRING_START", None) is not None and tok.type in (
            tokenize.FSTRING_START, tokenize.FSTRING_MIDDLE, tokenize.FSTRING_END
        ):
            cls = "s"

        out.append(_span(text, cls))
        row, col = tok.end

    gap(len(lines) + 1, 0)
    return "".join(out)


def numbered(highlighted: str, start: int = 1) -> str:
    """Prefix each line with a line-number span.

    Numbers are the original file's, not the extract's: a reader who wants to
    look something up in the repository should be able to jump straight to
    the line, and a listing that renumbered from 1 would send them to the
    wrong place.
    """
    rows = highlighted.split("\n")
    while rows and not rows[-1].strip():
        rows.pop()
    # One element per line rather than one text node with newlines in it: the
    # stylesheet lays each row out as a flex pair so that a line long enough
    # to wrap hangs under the code and not under the gutter.
    return "".join(
        f'<span class="cl"><span class="ln">{start + i}</span>'
        f'<span class="lt">{row or " "}</span></span>'
        for i, row in enumerate(rows)
    )


# --------------------------------------------------------------------------
# Parsing a lesson
# --------------------------------------------------------------------------


def split_docstring(
    doc: str,
) -> tuple[str, str, list[tuple[str, str]], dict[str, str]]:
    """Docstring -> (title, run command, prose blocks, labelled blocks).

    The lessons all follow one shape, and this relies on it: a title line, an
    indented command, prose, then labelled blocks whose label sits at the
    left margin with an indented body under it.

    Prose comes back as ``(kind, text)`` pairs. Most of it is ``"p"`` - a
    paragraph, rewrapped, because the source wrapping is an artefact of an
    80-column file rather than anything the author meant. Indented runs come
    back as ``"pre"`` and keep every space: chapter 7's three-part envelope
    table and chapter 8's quoted command are aligned on purpose, and
    rewrapping them turns a table into a run-on sentence.
    """
    lines = doc.splitlines()
    title = lines[0].strip().rstrip(".")
    title = re.sub(r"^Lesson\s+\d+\s*-\s*", "", title)

    body = lines[1:]
    command = ""
    labelled: dict[str, list[str]] = {}
    prose: list[tuple[str, str]] = []
    para: list[str] = []
    literal: list[str] = []
    current: str | None = None

    def flush() -> None:
        """Close whichever kind of prose block is open."""
        nonlocal para, literal
        if para:
            prose.append(("p", " ".join(para)))
            para = []
        if literal:
            while literal and not literal[-1].strip():
                literal.pop()
            pad = min((len(ln) - len(ln.lstrip())
                       for ln in literal if ln.strip()), default=0)
            prose.append(("pre", "\n".join(ln[pad:] for ln in literal)))
            literal = []

    i = 0
    while i < len(body):
        line = body[i]
        stripped = line.strip()
        indented = line.startswith("    ")

        if not stripped:
            if current is not None:
                labelled[current].append("")
            elif literal:
                literal.append("")          # a blank line inside a table
            else:
                flush()
            i += 1
            continue

        if not command and indented and stripped.startswith("python3 "):
            command = stripped
            i += 1
            continue

        if not indented:
            # A left-margin line whose next non-blank line is indented, with
            # no blank between them, opens a labelled block. The blank-line
            # rule is what keeps "...the whole idea:" from being read as a
            # label for the table beneath it.
            nxt = body[i + 1] if i + 1 < len(body) else ""
            if nxt.startswith("    ") and nxt.strip():
                flush()
                current = stripped
                labelled[current] = []
                i += 1
                continue
            if current is not None:
                flush()
                current = None
            if literal:
                flush()
            para.append(stripped)
            i += 1
            continue

        if current is not None:
            labelled[current].append(stripped)
        else:
            if para:
                flush()
            literal.append(line)
        i += 1

    flush()

    def paragraphs(raw: list[str]) -> str:
        out, buf = [], []
        for line in raw:
            if line:
                buf.append(line)
            elif buf:
                out.append(" ".join(buf))
                buf = []
        if buf:
            out.append(" ".join(buf))
        return " ".join(out)

    blocks = {label: paragraphs(raw) for label, raw in labelled.items()}
    return title, command, prose, blocks


def run_lesson(path: Path) -> tuple[str, list[str]]:
    """Run a lesson and split its output into (what it printed, exercises).

    ``-E -s`` ignores PYTHONPATH and the user site directory, so the output
    in the book is what a reader with nothing installed will see. Not ``-I``:
    that would also drop the script's own directory from the import path,
    which is exactly how the lessons find ``toolkit``.
    """
    result = subprocess.run(
        [sys.executable, "-E", "-s", str(path)],
        capture_output=True, text=True, timeout=180, cwd=str(ROOT),
    )
    if result.returncode != 0:
        raise SystemExit(f"{path.name} exited {result.returncode}:\n{result.stderr}")

    head, _, tail = result.stdout.partition("TRY THIS")
    exercises: list[str] = []
    if tail:
        # Drop the rule under the heading, then regroup the wrapped lines:
        # a new exercise starts at "N." and continuations are indented.
        for line in tail.splitlines()[1:]:
            if not line.strip():
                continue
            if re.match(r"\s*\d+\.\s", line):
                exercises.append(line.strip())
            elif exercises:
                exercises[-1] += " " + line.strip()
    return head.rstrip(), exercises


def strip_module_docstring(source: str) -> tuple[str, int]:
    """Drop the module docstring from a listing, and say where the rest starts.

    The docstring is already the chapter's opening prose. Printing it twice
    would add forty lines to every chapter and teach nothing the second time.
    """
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type in (tokenize.ENCODING, tokenize.NL, tokenize.NEWLINE,
                        tokenize.COMMENT):
            continue
        if tok.type == tokenize.STRING:
            rest = source.splitlines(keepends=True)[tok.end[0]:]
            while rest and not rest[0].strip():
                rest.pop(0)
                tok = tok._replace(end=(tok.end[0] + 1, 0))
            return "".join(rest), tok.end[0] + 1
        break
    return source, 1


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def inline(text: str) -> str:
    """Escape, then honour the two bits of markup the docstrings use.

    ``*emphasis*`` and ``double backticks``, which is all the lessons need
    and all a reader of the plain files sees.
    """
    out = html.escape(text)
    out = re.sub(r"``([^`]+)``", r"<code>\1</code>", out)
    out = re.sub(r"(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])", r"<em>\1</em>", out)
    return out


def render_chapter(n: int, path: Path) -> tuple[str, str, str]:
    """One lesson -> (chapter HTML, title, first prose sentence)."""
    source = path.read_text()
    module_doc = _module_docstring(source)
    title, command, prose, blocks = split_docstring(module_doc)
    printed, exercises = run_lesson(path)
    listing, first_line = strip_module_docstring(source)

    parts: list[str] = []
    parts.append('<section class="chapter"><div class="sheet">')
    parts.append('<div class="chaphead">')
    parts.append(f'<div class="n">Chapter {n}</div>')
    parts.append(f"<h2>{inline(title)}</h2>")
    if command:
        parts.append(f'<div class="cmd">$ {html.escape(command)}</div>')
    parts.append("</div>")

    for kind, text in prose:
        if kind == "pre":
            parts.append(f'<pre class="defs">{html.escape(text)}</pre>')
        else:
            parts.append(f"<p>{inline(text)}</p>")

    if WARN_LABEL in blocks:
        parts.append('<div class="warn"><span class="lbl">'
                     'A warning about this toy</span>'
                     f"<p style=\"margin:0\">{inline(blocks[WARN_LABEL])}</p></div>")

    meets = [(label, blocks[label]) for label in MEET_LABELS if label in blocks]
    if meets:
        parts.append('<div class="meets"><dl>')
        for label, text in meets:
            body = (f'<span class="real">{html.escape(text)}</span>'
                    if label == "The real thing" else inline(text))
            parts.append(f"<dt>{html.escape(label)}</dt><dd>{body}</dd>")
        parts.append("</dl></div>")

    parts.append(f'<h3 class="sec">The program &middot; {path.name}</h3>')
    parts.append('<pre class="code">'
                 + numbered(highlight(listing), start=first_line)
                 + "</pre>")

    parts.append('<h3 class="sec">What it prints</h3>')
    parts.append(f'<p class="outnote">$ python3 {path.name}</p>')
    parts.append(f'<pre class="out">{html.escape(printed)}</pre>')

    if exercises:
        parts.append('<div class="tryit"><h3 class="sec">Try this</h3><ol>')
        for item in exercises:
            parts.append("<li>"
                         + inline(re.sub(r"^\d+\.\s*", "", item))
                         + "</li>")
        parts.append("</ol></div>")

    parts.append("</div></section>")
    opening = next((text for kind, text in prose if kind == "p"), "")
    return "\n".join(parts), title, opening


def _module_docstring(source: str) -> str:
    """The module docstring, or a loud failure. Every lesson has one."""
    import ast

    doc = ast.get_docstring(ast.parse(source))
    if not doc:
        raise SystemExit("lesson has no module docstring - the book needs it")
    return doc


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------


def _weasy_env() -> dict[str, str]:
    """Environment for WeasyPrint, with the macOS library quirk handled.

    WeasyPrint needs pango and glib, which are C libraries rather than
    wheels. On macOS Homebrew installs them under /opt/homebrew/lib, which
    the dynamic loader does not search by default, so an otherwise perfectly
    installed WeasyPrint fails at import with a dlopen error about
    libgobject. Pointing DYLD_FALLBACK_LIBRARY_PATH at the Homebrew prefix
    fixes it for this subprocess and changes nothing on the machine.
    """
    import os

    env = dict(os.environ)
    if sys.platform == "darwin":
        extra = [p for p in ("/opt/homebrew/lib", "/usr/local/lib")
                 if Path(p).is_dir()]
        if extra:
            existing = env.get("DYLD_FALLBACK_LIBRARY_PATH", "")
            env["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(
                [*extra, *( [existing] if existing else [] )])
    return env


def _short(path: Path) -> str:
    """Repo-relative if it is in the repo, absolute otherwise.

    A bare relative_to() raises on any path outside the tree, which is where
    a test or a one-off output location would put it - and a progress line
    is not worth an exception.
    """
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def page_count(pdf_path: Path) -> int:
    """How many pages the book came out at, or 0 if it cannot be told.

    Counted from the PDF's own page objects rather than shelling out to
    pdfinfo, which is one more thing that has to be installed.

    The second half is not optional. Chrome writes page dictionaries into
    the file as plain bytes, so the first count finds them; WeasyPrint packs
    every object into a compressed object stream, so it finds nothing at all
    and would report a 95-page book as zero pages. Inflating the streams
    costs a few milliseconds and is the difference between this being a
    check and being a decoration.
    """
    raw = pdf_path.read_bytes()

    def count(buf: bytes) -> int:
        return len(re.findall(rb"/Type\s*/Page[^s]", buf))

    found = count(raw)
    if found:
        return found

    for match in re.finditer(rb"stream\r?\n", raw):
        start = match.end()
        end = raw.find(b"endstream", start)
        if end == -1:
            continue
        try:
            found += count(zlib.decompress(raw[start:end]))
        except zlib.error:
            continue          # not a Flate stream, or not one we can read
    return found


def render_pdf(html_path: Path, pdf_path: Path) -> str | None:
    """Render to PDF with whatever this machine has. Returns the tool used."""
    # 1. WeasyPrint. Honours @page margin boxes, so this is the one that
    #    produces running heads, page numbers and a PDF outline.
    env = _weasy_env()
    for cmd in (["weasyprint"], [sys.executable, "-m", "weasyprint"]):
        if cmd[0] == "weasyprint" and not shutil.which("weasyprint"):
            continue
        try:
            proc = subprocess.run(cmd + [str(html_path), str(pdf_path)],
                                  capture_output=True, text=True, timeout=900,
                                  env=env)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0 and pdf_path.exists():
            return "weasyprint"

    # 2. Headless Chrome. Present on nearly every desktop. Recent versions
    #    do honour @page and the folio in @bottom-center; what they do not
    #    support is string-set/string(), so the running heads are dropped
    #    and the book comes out with page numbers and no chapter titles at
    #    the top. That is an ordinary-looking book, so it is a fine default.
    for chrome in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"), shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ):
        if not chrome or not Path(chrome).exists():
            continue
        try:
            proc = subprocess.run(
                [chrome, "--headless", "--disable-gpu", "--no-sandbox",
                 "--no-pdf-header-footer",
                 f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()],
                capture_output=True, text=True, timeout=600,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
        if pdf_path.exists():
            return "chrome"

    return None


# --------------------------------------------------------------------------


def main() -> int:
    global TEMPLATE, OUT_HTML, OUT_PDF

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-pdf", action="store_true",
                    help="write the HTML only")
    ap.add_argument("--lessons", type=Path, default=LESSONS_DIR, metavar="DIR",
                    help="where the lesson*.py files are")
    ap.add_argument("--template", type=Path, default=TEMPLATE, metavar="FILE",
                    help="the book template to fill")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR, metavar="DIR",
                    help="where to write toy-mars.html and toy-mars.pdf")
    args = ap.parse_args()

    TEMPLATE = args.template
    OUT_HTML = args.out_dir / "toy-mars.html"
    OUT_PDF = args.out_dir / "toy-mars.pdf"

    lessons = sorted(args.lessons.glob("lesson*.py"))
    if not lessons:
        print(f"no lessons in {args.lessons}", file=sys.stderr)
        return 1

    chapters, contents = [], []
    for n, path in enumerate(lessons, start=1):
        chapter, title, blurb = render_chapter(n, path)
        chapters.append(chapter)
        # First sentence of the chapter, as a contents line.
        summary = blurb.split(". ")[0].rstrip(".")
        contents.append(
            f'      <li><span class="num">{n}</span><span class="t">'
            f"<b>{inline(title)}</b><span>{inline(summary)}</span>"
            f"</span></li>"
        )
        print(f"  chapter {n:2d}  {title}")

    book = TEMPLATE.read_text()
    book = book.replace("__CONTENTS__", "\n".join(contents))
    book = book.replace("__CHAPTERS__", "\n\n".join(chapters))
    book = book.replace("__BUILT__", f"Built {date.today():%d %B %Y} "
                                     f"from {len(lessons)} programs.")

    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(book)
    print(f"\nwrote {_short(OUT_HTML)} "
          f"({OUT_HTML.stat().st_size / 1024:.0f} KB)")

    if args.no_pdf:
        return 0

    tool = render_pdf(OUT_HTML, OUT_PDF)
    if tool is None:
        print("\nno PDF renderer found. The HTML above prints correctly from")
        print("any browser (File > Print > Save as PDF). For the typeset")
        print("version with running heads and page numbers:")
        print("    pip install weasyprint && python3 scripts/build_book.py")
        return 0

    pages = page_count(OUT_PDF)
    print(f"wrote {_short(OUT_PDF)} "
          f"({OUT_PDF.stat().st_size / 1024:.0f} KB, {pages} pages, via {tool})")

    # The landing page quotes the length. It is a static file, so nothing but
    # this check would notice it drifting after a lesson grew.
    landing = ROOT / "web" / "index.html"
    if pages and landing.exists() and OUT_DIR == args.out_dir:
        claimed = re.search(r"(\d+)\s+pages\.", landing.read_text())
        if claimed and int(claimed.group(1)) != pages:
            print(f"\n  ! web/index.html still says {claimed.group(1)} pages; "
                  f"this build is {pages}")
    if tool == "chrome":
        print("\nRendered by Chrome: page numbers yes, running heads no -")
        print("it does not implement CSS string-set. Install WeasyPrint if")
        print("you want the chapter title at the top of every page.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
