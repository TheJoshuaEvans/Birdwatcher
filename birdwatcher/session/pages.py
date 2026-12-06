"""
A course's pages as readers meet them: which Markdown pages its site has, and
each page split into blocks (paragraphs, lists, headings, code) with the lines
they come from, so notes about a line can sit beside its block.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from dataclasses import dataclass
from pathlib import Path

from birdwatcher.checks.pages import site_pages
from birdwatcher.core.course import site_folder

FENCE = "```"


@dataclass(frozen=True)
class Block:
    """
    A run of a page's lines shown together.

    Attributes:
        start (int): Its first line's number (from 1).
        end (int): Its last line's number.
        text (str): Its lines, as in the file.
    """

    start: int
    end: int
    text: str

    def holds(self, line):
        """
        Whether a line number falls in this block.

        Args:
            line (int | None): A line number.

        Returns:
            bool: The answer (False for None).
        """
        return line is not None and self.start <= line <= self.end


def course_pages(course_dir):
    """
    The Markdown pages of a course's site, as the checks see them
    (checks.pages.site_pages over core.course.site_folder).

    Args:
        course_dir (Path): The course folder.

    Returns:
        list[str]: Their paths relative to the course folder, with forward
            slashes, in path order.
    """
    course_dir = Path(course_dir)
    return [
        page.relative_to(course_dir).as_posix()
        for page in site_pages(site_folder(course_dir))
    ]


def page_blocks(course_dir, path):
    """
    A Markdown page split into blocks: lines separated by blank lines, a
    fenced code block kept whole (blank lines and all), and the front matter
    (between --- lines at the top) left out.

    Args:
        course_dir (Path): The course folder.
        path (str): The page, relative to the course folder.

    Returns:
        list[Block] | None: The blocks in order, or None when there is no
            such Markdown file in the course.
    """
    root = Path(course_dir).resolve()
    file = (root / path).resolve()
    if (
        not file.is_relative_to(root)
        or file.suffix.lower() != ".md"
        or not file.is_file()
    ):
        return None
    lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
    blocks, start, fenced = [], None, False
    for number in range(_after_front_matter(lines), len(lines)):
        line = lines[number]
        if line.strip().startswith(FENCE):
            fenced = not fenced
        if not line.strip() and not fenced:
            if start is not None:
                blocks.append(_block(lines, start, number))
                start = None
            continue
        if start is None:
            start = number + 1
    if start is not None:
        blocks.append(_block(lines, start, len(lines)))
    return blocks


def _after_front_matter(lines):
    """The index of the first line after the front matter (0 without any)."""
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                return index + 1
    return 0


def _block(lines, start, end):
    return Block(start, end, "\n".join(lines[start - 1 : end]))
