"""
Turning course text into HTML for the pages: Markdown rendered and made safe
to show inside the app, and a finding's line with its problem (or its fix)
marked.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import markdown
import nh3
from django.utils.html import escape
from django.utils.safestring import mark_safe

MARKDOWN_EXTENSIONS = ["fenced_code", "tables", "sane_lists"]


def render_markdown(text):
    """
    Render Markdown as HTML that is safe to show in the app: scripts, event
    handlers, javascript: links and the like are removed (nh3), whatever the
    course's pages hold.

    Args:
        text (str): Markdown (raw HTML in it is allowed, then cleaned).

    Returns:
        SafeString: The HTML.
    """
    html = markdown.markdown(text, extensions=MARKDOWN_EXTENSIONS)
    return mark_safe(nh3.clean(html))  # safe: nh3 has just cleaned it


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


def fixed_lines(text, finding):
    """
    A finding's whole line before and after its fix, with only the change
    marked (<del> and <ins>).

    Args:
        text (str): The finding's line.
        finding (Finding): The finding.

    Returns:
        tuple[SafeString, SafeString] | None: The line before and after, or
            None when the fix is not on this line or its text is not there.
    """
    fix = finding.fix
    if (
        fix is None
        or fix.line != finding.line
        or not fix.before
        or fix.before not in text
    ):
        return None
    at = text.index(fix.before)
    head, tail = escape(text[:at]), escape(text[at + len(fix.before) :])
    return (
        mark_safe(f"{head}<del>{escape(fix.before)}</del>{tail}"),
        mark_safe(f"{head}<ins>{escape(fix.after)}</ins>{tail}"),
    )
