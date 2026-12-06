"""
Turning course text into HTML for the pages: Markdown rendered and made safe
to show inside the app, and a finding's line with its problem (or its fix)
marked.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import posixpath
import re
import threading
import urllib.parse
from collections import Counter

import markdown
import nh3
from django.utils.html import escape
from django.utils.safestring import mark_safe

from birdwatcher.checks.anchors import ATX_HEADING, EXPLICIT_ID, heading_id
from birdwatcher.core.findings import Edit

MARKDOWN_EXTENSIONS = ["fenced_code", "tables", "sane_lists"]
TOC_MARKER = "[TOC]"  # Typora's, which the course's site turns into a table of contents
TOC_LEVELS = (2, 4)  # the heading levels the site's table of contents lists
TOC_SKIPS = frozenset({"contents", "table of contents"})
MERMAID_FENCE = re.compile(r"^```[ \t]*mermaid[ \t]*\n(.*?)\n```$", re.DOTALL)
FOOTNOTE_REFERENCE = re.compile(r"\[\^([^\]\s]+)\](?!:)")
FOOTNOTE_DEFINITION = re.compile(r"^\[\^([^\]\s]+)\]:[ \t]?(.*)$")
# A footnote reference passes through Markdown and nh3 between two characters
# from Unicode's private use area, then becomes a link.
REF_START, REF_END = "", ""
REF_TOKEN = re.compile(f"{REF_START}(.+?){REF_END}")
TAG = re.compile(r"<[^>]+>")
COURSE_FILES = "/course-file/"  # where the course's own images are served (urls.py)
FILES_PAGE = "/files/?"  # Files showing a course page, with page= (urls.py)
# A list item: its indent, then a marker (-, *, + or a number) and a space.
LIST_ITEM = re.compile(r"^( *)(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")
FENCE_LINE = re.compile(r"^ {0,3}(?:```|~~~)")
CODE_INDENT = (
    4  # an indent that starts a code block, and Python-Markdown's list nesting
)
# One Markdown converter per thread, reset between uses: making one costs
# more than converting a block, and one is not safe to share between threads.
_converters = threading.local()


def _converter():
    converter = getattr(_converters, "markdown", None)
    if converter is None:
        converter = markdown.Markdown(extensions=MARKDOWN_EXTENSIONS)
        _converters.markdown = converter
    return converter


def render_markdown(text, page=None):
    """
    Render Markdown as HTML that is safe to show in the app: scripts, event
    handlers, javascript: links and the like are removed (nh3), whatever the
    course's pages hold. A list item indented further than the one above it,
    by any amount, nests under it, as on the course's site.

    Args:
        text (str): Markdown (raw HTML in it is allowed, then cleaned).
        page (str | None): The page it comes from, whose own images and links
            then lead into the course (see render_page).

    Returns:
        SafeString: The HTML.
    """
    html = _converter().reset().convert(_nest_lists(text))
    if page is None:
        return mark_safe(nh3.clean(html))  # safe: nh3 has just cleaned it
    folder = posixpath.dirname(page)

    def course_addresses(element, attribute, value):
        if element == "img" and attribute == "src":
            return _course_image(folder, value)
        if element == "a" and attribute == "href":
            return _course_link(folder, value)
        return value

    # Safe: nh3 has just cleaned it; the addresses it kept are only rewritten.
    return mark_safe(nh3.clean(html, attribute_filter=course_addresses))


def _nest_lists(text):
    """
    Markdown with its list items re-indented CODE_INDENT spaces per level,
    which Python-Markdown nests by. An item nests under the one above it when
    indented further by any amount (two spaces is common), as on the course's
    site (kramdown) and GitHub. Other lines, and fenced code, stay as they are.
    """
    lines = text.split("\n")
    levels = []  # the indents of the open list levels, outermost first
    fenced = False
    for index, line in enumerate(lines):
        if FENCE_LINE.match(line):
            fenced = not fenced
            continue
        item = None if fenced else LIST_ITEM.match(line)
        if item is None:
            if not fenced and line.strip() and not line.startswith((" ", "\t")):
                levels = []  # text at the margin ends the list
            continue
        indent = len(item[1])
        if not levels and indent >= CODE_INDENT:
            continue  # an indented code block, not a list
        while levels and indent < levels[-1]:
            levels.pop()
        if not levels or indent > levels[-1]:
            levels.append(indent)
        lines[index] = " " * (CODE_INDENT * (len(levels) - 1)) + line[indent:]
    return "\n".join(lines)


def _in_course(folder, address):
    """The course path a relative address names from a page's folder, and its
    #fragment; None for another site's, the site root's, one that is not a
    file, or one that would leave the course."""
    parts = urllib.parse.urlsplit(address)
    if not parts.path or parts.scheme or parts.netloc or address.startswith("/"):
        return None
    path = posixpath.normpath(posixpath.join(folder, urllib.parse.unquote(parts.path)))
    if path == ".." or path.startswith("../"):
        return None
    return path, f"#{parts.fragment}" if parts.fragment else ""


def _course_image(folder, address):
    """An image address as Files shows it: a relative one from the course."""
    found = _in_course(folder, address)
    return COURSE_FILES + urllib.parse.quote(found[0]) if found else address


def _course_link(folder, address):
    """A link address as Files shows it: a course page in Files (its section
    kept), another course file from the course, others as they are."""
    found = _in_course(folder, address)
    if not found:
        return address
    path, fragment = found
    if path.lower().endswith(".md"):
        return FILES_PAGE + urllib.parse.urlencode({"page": path}, safe="/") + fragment
    return COURSE_FILES + urllib.parse.quote(path) + fragment


def render_page(blocks, page=None):
    """
    Render a page's blocks as the course's published site shows them: each
    block as render_markdown does, and also

    - images the page names by a relative address ("Images/a.png",
      "../b.webp") shown from the course's own files: their address becomes
      COURSE_FILES followed by the image's path in the course (resolved from
      the page's folder); other sites' images, addresses from the site's
      root, and paths that would leave the course stay as they are;
    - links to the course's own files, by the same rule: a page (.md) opens
      in Files (FILES_PAGE with page=, its #section kept), any other file
      comes from COURSE_FILES;

    - headings with the ids kramdown gives them (checks.anchors.heading_id;
      repeats numbered "-1", "-2"...; an explicit "{#id}" wins), so links to
      a section of the page lead to it;
    - a block that is just "[TOC]" as a table of contents linking to the
      page's h2 to h4 headings, leaving out one called "Contents" or "Table
      of contents" (as the site's own script does);
    - footnotes as kramdown makes them: each reference "[^name]" a numbered
      superscript link (in order of first reference) to its note, and blocks
      of definitions ("[^name]: text") a list of the notes, each linking
      back;
    - a ```mermaid code block as <pre class="mermaid"> holding its source,
      for Mermaid to draw in the browser (as the site's own script does).

    Args:
        blocks (Sequence[Block]): The page's blocks (session.pages).
        page (str | None): The page's path in the course ("docs/A.md"), for
            its images; None leaves image addresses as they are.

    Returns:
        list[SafeString]: Each block's HTML, in order.
    """
    headings = _headings(blocks)
    definitions, definition_blocks = _footnote_definitions(blocks)
    numbers = {}
    for index, block in enumerate(blocks):
        if index not in definition_blocks:
            for name in FOOTNOTE_REFERENCE.findall(block.text):
                numbers.setdefault(name, len(numbers) + 1)
    rendered = []
    for index, block in enumerate(blocks):
        text = block.text.strip()
        mermaid = MERMAID_FENCE.match(text)
        if text == TOC_MARKER:
            rendered.append(_toc(headings.values()))
        elif mermaid:
            # Safe: the diagram's source is escaped; Mermaid reads it as text.
            rendered.append(
                mark_safe(f'<pre class="mermaid">{escape(mermaid[1])}</pre>')
            )
        elif index in definition_blocks:
            rendered.append(
                _footnotes(definition_blocks[index], definitions, numbers, page)
            )
        else:
            rendered.append(_block_html(block.text, headings.get(index), numbers, page))
    return rendered


def _headings(blocks):
    """Block index -> (level, source text, id) for blocks starting with a heading."""
    headings, seen = {}, Counter()
    for index, block in enumerate(blocks):
        first = block.text.split("\n", 1)[0]
        match = ATX_HEADING.match(first)
        if not match or not match[1]:
            continue
        text = match[1]
        explicit = EXPLICIT_ID.search(text)
        if explicit:
            text, heading = text[: explicit.start()], explicit[1]
        else:
            base = heading_id(text)
            heading = base if seen[base] == 0 else f"{base}-{seen[base]}"
            seen[base] += 1
        level = len(first.lstrip()) - len(first.lstrip().lstrip("#"))
        headings[index] = (level, text, heading)
    return headings


def _footnote_definitions(blocks):
    """The footnotes' texts by name, and which blocks define which names."""
    definitions, blocks_defining = {}, {}
    for index, block in enumerate(blocks):
        if not FOOTNOTE_DEFINITION.match(block.text.split("\n", 1)[0]):
            continue
        names = []
        for line in block.text.split("\n"):
            match = FOOTNOTE_DEFINITION.match(line)
            if match:
                names.append(match[1])
                definitions[match[1]] = match[2]
            elif names:
                definitions[names[-1]] += "\n" + line
        blocks_defining[index] = names
    return definitions, blocks_defining


def _block_html(text, heading, numbers, page):
    if heading is not None:
        level, source, _ = heading
        text = "#" * level + " " + source + text[len(text.split("\n", 1)[0]) :]
    marked = FOOTNOTE_REFERENCE.sub(lambda m: f"{REF_START}{m[1]}{REF_END}", text)
    html = str(render_markdown(marked, page))

    def reference(match):
        name = match[1]
        if name not in numbers:
            return f"[^{escape(name)}]"
        return (
            f'<sup id="fnref-{escape(name)}"><a href="#fn-{escape(name)}">'
            f"{numbers[name]}</a></sup>"
        )

    html = REF_TOKEN.sub(reference, html)
    if heading is not None:
        html = re.sub(r"^<h(\d)>", rf'<h\1 id="{escape(heading[2])}">', html, count=1)
    # Safe: render_markdown cleaned the course's HTML; the footnote links and
    # heading ids added since are built from escaped names.
    return mark_safe(html)


def _footnotes(names, definitions, numbers, page):
    ordered = sorted(names, key=lambda name: numbers.get(name, len(numbers) + 1))
    items = []
    for name in ordered:
        note = str(render_markdown(definitions[name], page))
        back = f' <a href="#fnref-{escape(name)}" class="footnote-back">↩</a>'
        note = (
            note[: note.rfind("</p>")] + back + "</p>"
            if "</p>" in note
            else note + back
        )
        items.append(f'<li id="fn-{escape(name)}">{note}</li>')
    # Safe: each note was cleaned by render_markdown; names are escaped.
    return mark_safe(f'<section class="footnotes"><ol>{"".join(items)}</ol></section>')


def _toc(headings):
    links = []
    for level, text, heading in headings:
        if not TOC_LEVELS[0] <= level <= TOC_LEVELS[1]:
            continue
        shown = TAG.sub("", str(render_markdown(text))).strip()
        if shown.lower() in TOC_SKIPS:
            continue
        links.append(
            f'<li class="toc-h{level}"><a href="#{escape(heading)}">{shown}</a></li>'
        )
    # Safe: the headings' texts come cleaned and tag-free from render_markdown.
    return mark_safe(
        f'<nav class="toc" aria-label="Table of contents"><ul>{"".join(links)}</ul></nav>'
    )


def render_source(blocks):
    """
    Show a file's blocks as source, never as what they would make: each
    line escaped, after its number.

    Args:
        blocks (Sequence[Block]): The file's blocks (session.pages.source_blocks).

    Returns:
        list[SafeString]: One <pre class="source"> per block, in order, each
            line a <span class="sl"> holding <span class="ln">NUMBER</span>
            and its text.
    """
    shown = []
    for block in blocks:
        # Each line is its own box (a long one wraps under its own text), so
        # no newline goes between them.
        lines = "".join(
            f'<span class="sl"><span class="ln">{block.start + index}</span>'
            f"{escape(line)}</span>"
            for index, line in enumerate(block.text.split("\n"))
        )
        shown.append(mark_safe(f'<pre class="source">{lines}</pre>'))
    return shown


def marked_line(text, span):
    """
    A line as HTML, with its problem marked (<mark>).

    Args:
        text (str): The line.
        span (tuple[int, int] | None): Where the problem is; None marks
            nothing.

    Returns:
        SafeString: The line, escaped.
    """
    if span is None:
        return escape(text)
    start, end = span
    # Safe: every piece of the course's text is escaped.
    return mark_safe(
        f"{escape(text[:start])}<mark>{escape(text[start:end])}</mark>"
        f"{escape(text[end:])}"
    )


def fixed_lines(lines, finding):
    """
    Every line a finding's fix changes (its own line, then any in Fix.also,
    in line order), whole, before and after the fix, with only the changes
    marked (<del> and <ins>).

    Args:
        lines (Sequence[str]): The finding's file, line by line, as it is now:
            before the fix, or after it (a fixed finding's lines hold the
            fix's new text).
        finding (Finding): The finding.

    Returns:
        tuple[list[SafeString], list[SafeString]] | None: The lines before
            and the lines after, or None when the fix is not on the finding's
            line or that line holds neither its old nor its new text. A
            further line holding neither is left out.
    """
    fix = finding.fix
    if fix is None or fix.line != finding.line:
        return None
    own = Edit(fix.line, fix.before, fix.after)
    before, after = [], []
    for edit in sorted([own, *fix.also], key=lambda edit: edit.line):
        marked = _marked_edit(lines, edit)
        if marked is None and edit is own:
            return None
        if marked is not None:
            before.append(marked[0])
            after.append(marked[1])
    return before, after


def _marked_edit(lines, edit):
    """An edit's line before and after it (see fixed_lines), or None."""
    if not 1 <= edit.line <= len(lines):
        return None
    text = lines[edit.line - 1]
    # New text that holds the old (``` to ```bash) holds it after the fix too.
    if edit.after and edit.before in edit.after and edit.after in text:
        found = edit.after
    elif edit.before and edit.before in text:
        found = edit.before
    elif edit.after and edit.after in text:
        found = edit.after
    elif not edit.after and not text.strip():
        found = ""  # the fix emptied the line
    else:
        return None
    at = text.index(found)
    head, tail = escape(text[:at]), escape(text[at + len(found) :])
    return (
        mark_safe(f"{head}<del>{escape(edit.before)}</del>{tail}"),
        mark_safe(f"{head}<ins>{escape(edit.after)}</ins>{tail}"),
    )
