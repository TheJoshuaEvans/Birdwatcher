"""
Spelling: words in the course's pages and code files that are not in the
dictionary, cspell-style (identifiers are split into their words).

Words come from every line of the site's Markdown pages, code included, and
of the code files (.py, .js, .css; not minified ones) in the site folder;
links, HTML and file names are left out. A
word is fine when it is in the course's own word list (core.dictionary), in
the built-in lists of code and software words (words/, from Code Spell
Checker's dictionaries), or in the English dictionary (pyspellchecker). British spellings are noted with
their American spelling (codespell's list). Suggestions come from codespell's
list of common misspellings first, then from dictionary words one edit away
(an obvious replacement; two edits away would be both far-fetched and slow).

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import hashlib
import re
import threading
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from pathlib import Path

from spellchecker import SpellChecker

from birdwatcher.checks.pages import CODE, FENCE, line_kinds, read_page, site_pages
from birdwatcher.core.course import site_folder
from birdwatcher.core.dictionary import course_words, ignore_paths, is_ignored
from birdwatcher.core.findings import Finding, Fix, Severity

CHECK = "spelling"
MIN_LENGTH = 4  # shorter words are not checked (cspell's default)
MAX_SUGGESTIONS = 5  # shown in a message
# Code and software words every course uses, bundled from Code Spell Checker's
# dictionaries (see words/README.md)
WORD_LISTS = "words"
CODE_FILES = (".py", ".js", ".css")  # read as code, line by line
MINIFIED = (".min.js", ".min.css")  # machine-written: left out
MINIFIED_LINE = 1000  # a code file with a longer line counts as minified

FILE_EXTENSIONS = (
    "md|py|html?|ipynb|txt|csv|json|toml|ya?ml|png|jpe?g|gif|svg|pdf|js|css|zip"
    "|docx|pptx|xlsx|sh|ps1|exe"
)
LEFT_OUT = re.compile(
    r"https?://\S+|www\.\S+"  # addresses
    r"|\]\([^)]*\)"  # Markdown link targets
    r"|<[^>]*>"  # HTML tags
    r"|&#?\w+;"  # HTML entities
    r"|\S+@\S+"  # e-mail addresses
    r"|\S*[/\\]\S*"  # paths
    rf"|[\w.-]+\.(?:{FILE_EXTENSIONS})\b",  # file names
    re.IGNORECASE,
)
# Any letters, so a name such as Castañón stays one token (and is left out);
# ’ is a typographic apostrophe.
TOKEN = re.compile(r"[\w'\N{RIGHT SINGLE QUOTATION MARK}]+")
# Tokens joined by hyphens ("Berners-Lee"), which a word list can know whole.
RUN = re.compile(
    r"[\w'\N{RIGHT SINGLE QUOTATION MARK}]+(?:-[\w'\N{RIGHT SINGLE QUOTATION MARK}]+)*"
)
CONTRACTION = re.compile(r"(?:n't|'s|'re|'ve|'ll|'d|'m)$", re.IGNORECASE)
PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
WORD_CHAR = re.compile(r"[\w'\N{RIGHT SINGLE QUOTATION MARK}]")
INLINE_CODE = re.compile(r"(`+).+?\1")
QUOTED_WORD = re.compile(r"^'([^']+)'")
# Each file's findings from the last check, kept while its text and the
# course's words stay the same: (course root, path) -> (stamp, findings).
_kept = {}
_kept_lock = threading.Lock()  # courses are checked on several threads


@dataclass(frozen=True)
class Word:
    """
    A word to check, found in a line.

    Attributes:
        text (str): The word, as written.
        column (int): Where it starts in the line, from 0.
        standalone (bool): True when it is a whole token of its own, not a
            part of an identifier such as max_length or maxLength.
        token (str): The token it is part of, as written (the word itself
            when standalone; a contraction's ending left off).
        token_column (int): Where the token starts in the line.
    """

    text: str
    column: int
    standalone: bool
    token: str = ""
    token_column: int = 0


def words_in(line, whole_known=None):
    """
    The words of a line worth checking.

    URLs, Markdown link targets, HTML tags and entities, e-mail addresses,
    file names (a name with an extension) and paths (anything with a slash)
    are left out, and so are words with letters outside English (Castañón).
    Tokens are split at "_" and at camelCase humps ("HTTPServer" gives
    "HTTP" and "Server"); a contraction loses its ending ("didn't" or
    "didn’t" gives "did"). Parts in capitals (acronyms), with digits, or
    shorter than MIN_LENGTH are left out.

    A compound, a token with more than one part ("FileZilla") or tokens
    joined by hyphens ("Berners-Lee", "Sohl-Dickstein's"), gives no words at
    all when whole_known says yes to it as written (without a contraction's
    ending): a word list that knows the whole quiets its parts there, and
    only there.

    Args:
        line (str): One line of a page or file.
        whole_known (Callable[[str], bool] | None): Whether a compound is a
            known word as a whole; None splits every compound.

    Returns:
        list[Word]: In line order.
    """
    # Blank out what is left out, keeping every other character's column.
    line = LEFT_OUT.sub(lambda match: " " * len(match.group(0)), line)
    words = []
    for run in RUN.finditer(line):
        if whole_known is not None and _known_whole(run.group(0), whole_known):
            continue
        for token in TOKEN.finditer(run.group(0)):
            words += _token_words(token.group(0), run.start() + token.start())
    return words


def _known_whole(text, whole_known):
    """Whether a run of a line is a compound that whole_known knows."""
    text = text.replace("\N{RIGHT SINGLE QUOTATION MARK}", "'").strip("'")
    text = CONTRACTION.sub("", text)
    compound = "-" in text or len(PART.findall(text)) > 1
    return compound and text.isascii() and whole_known(text)


def _token_words(text, start):
    """The words of one token at column `start` (see words_in)."""
    text = text.replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    if not text.isascii():
        return []  # letters outside English
    stripped = text.lstrip("'")
    start += len(text) - len(stripped)
    text = CONTRACTION.sub("", stripped.rstrip("'"))
    if not text or "'" in text or any(c.isdigit() for c in text):
        return []
    parts = list(PART.finditer(text))
    whole = len(parts) == 1 and parts[0].group(0) == text
    return [
        Word(part.group(0), start + part.start(), whole, text, start)
        for part in parts
        if len(part.group(0)) >= MIN_LENGTH and not part.group(0).isupper()
    ]


def word_fix(word, line, number, correction, code_spans=()):
    """
    The fix that corrects one word in its own spot: its token (the word, or
    the name it is part of, such as myFunciton) with the word's part replaced
    by the correction, everything else in the token kept.

    A Fix replaces the first occurrence of its text on the line, so there is
    no fix when the token's text first comes inside another word or inside
    something the check leaves out (a link, an address); an identical token
    earlier on the line is fine, since it gets the same correction.

    Args:
        word (Word): The word, as words_in found it in the line.
        line (str): The line, as in the file.
        number (int): The line's number.
        correction (str): The word's replacement, in the case to write.
        code_spans (list[tuple[int, int]] | None): The line's inline code
            spans, as line_at gives them (None: the whole line is code). In
            code or inside a name, only a correction made of letters is a
            fix: a name cannot hold an apostrophe or a space.

    Returns:
        Fix | None: The fix, or None when it would land elsewhere.
    """
    in_code = code_spans is None or any(
        start <= word.column < end for start, end in code_spans
    )
    if (in_code or not word.standalone) and not correction.isalpha():
        return None
    token = word.token or word.text
    first = line.find(token)
    if first != word.token_column:
        # Columns are kept when what is left out is blanked.
        checked = LEFT_OUT.sub(lambda match: " " * len(match.group(0)), line)
        end = first + len(token)
        inside = (first > 0 and WORD_CHAR.match(line[first - 1])) or (
            end < len(line) and WORD_CHAR.match(line[end])
        )
        if first < 0 or inside or checked[first:end] != token:
            return None
    at = word.column - word.token_column
    fixed = token[:at] + correction + token[at + len(word.text) :]
    return Fix(number, token, fixed)


def check_spelling(repo_root, skip=None):
    """
    Find words not in the dictionary in the site's Markdown pages and the
    code files (CODE_FILES) in the site folder (see pages.site_pages, which
    also leaves out saved copies of other sites' pages). Left out too: files
    matching the course's cspell ignorePaths, and minified code (named
    .min.js or .min.css, or with a line longer than MINIFIED_LINE).

    Args:
        repo_root (Path): Root folder of the course repository.
        skip (Callable[[Path], bool] | None): Files and folders not to read
            (core.check.CheckContext.skips); None reads everything.

    Returns:
        list[Finding]: One per word, in file and line order. Each message
            starts with the word in quotes ('colour' ...):
            - a British spelling: info, naming the American spelling;
            - not in the dictionary with exactly one suggestion: a warning
              ("Did you mean ...?");
            - not in the dictionary with no suggestion or several: an error
              (naming up to MAX_SUGGESTIONS of them).
            A finding has a Fix to the one suggestion (or American spelling),
            in the word's letter case, only when the word is in prose (not a
            code block, inline code or a code file), stands alone, and is the
            first occurrence of that text on its line. Empty when the
            course has no pages.
    """
    repo_root = Path(repo_root).resolve()
    docs = site_folder(repo_root)
    if not docs.is_dir():
        return []
    known = course_words(repo_root)
    verdicts = {}  # lowercased word -> (severity, options) or None

    def verdict(word):
        key = word.lower()
        if key not in verdicts:
            verdicts[key] = _verdict(key, known)
        return verdicts[key]

    findings = []
    ignored = ignore_paths(repo_root)
    for page in site_pages(docs, suffixes=(".md", *CODE_FILES), skip=skip):
        path = page.relative_to(repo_root).as_posix()
        if is_ignored(path, ignored):
            continue
        text = read_page(page)
        if _machine_written(page, text):
            continue
        stamp = (hashlib.blake2b(text.encode(), digest_size=16).digest(), known)
        with _kept_lock:
            kept = _kept.get((repo_root, path))
        if kept is None or kept[0] != stamp:
            found = tuple(_file_findings(path, page.suffix.lower(), text, verdict))
            kept = (stamp, found)
            with _kept_lock:
                _kept[(repo_root, path)] = kept
        findings.extend(kept[1])
    return sorted(findings, key=lambda finding: (finding.path, finding.line))


def _file_findings(path, suffix, text, verdict):
    """Yield the findings in one file's text (see check_spelling)."""
    for number, line, code_spans in _lines(text, suffix):
        for word in words_in(line, lambda whole: verdict(whole) is None):
            found = verdict(word.text)
            if found is None:
                continue
            severity, options = found
            fix = None
            if len(options) == 1:
                correction = same_case(word.text, options[0])
                fix = word_fix(word, line, number, correction, code_spans)
            message = _message(word.text, severity, options)
            yield Finding(CHECK, severity, path, number, message, fix)


def line_at(repo_root, path, number):
    """
    One line of a page or code file, read as the check reads it.

    Args:
        repo_root (Path): Root folder of the course repository.
        path (str): The file, relative to repo_root.
        number (int): 1-based line number.

    Returns:
        tuple[str, list[tuple[int, int]] | None] | None: The line and its
            inline code spans as (start, end) columns (None when the whole
            line is code), or None when the file or line is gone or the line
            is a code fence.
    """
    page = Path(repo_root) / path
    if not page.is_file():
        return None
    for found, line, code_spans in _lines(read_page(page), page.suffix.lower()):
        if found == number:
            return line, code_spans
    return None


def same_case(word, replacement):
    """
    A replacement in a word's letter case.

    Args:
        word (str): The word as written.
        replacement (str): Its replacement, in lowercase.

    Returns:
        str: The replacement, Capitalized when the word is.
    """
    return (
        replacement[:1].upper() + replacement[1:] if word[:1].isupper() else replacement
    )


def word_of(finding):
    """
    The word a spelling finding is about.

    Args:
        finding (Finding): Any finding.

    Returns:
        str | None: The word, or None for another check's finding.
    """
    if finding.check != CHECK:
        return None
    quoted = QUOTED_WORD.match(finding.message)
    return quoted.group(1) if quoted else None


def _machine_written(page, text):
    """Whether a file is minified code: by name, or by a line no person would
    write. (Saved web pages never reach here: see site_pages.)"""
    if page.suffix.lower() not in CODE_FILES:
        return False
    if page.name.lower().endswith(MINIFIED):
        return True
    return any(len(line) > MINIFIED_LINE for line in text.split("\n"))


def _lines(text, suffix):
    """Yield (line number, line, code spans) for a page's or file's text, its
    suffix lowercased. The spans are (start, end) columns of inline code; None
    means the whole line is code."""
    if suffix in CODE_FILES:
        for number, line in enumerate(text.split("\n"), start=1):
            yield number, line, None
        return
    for number, (kind, line) in enumerate(line_kinds(text), start=1):
        if kind == FENCE:
            continue
        if kind == CODE:
            yield number, line, None
        else:
            spans = [(m.start(), m.end()) for m in INLINE_CODE.finditer(line)]
            yield number, line, spans


def _verdict(key, known):
    """(severity, options) for a lowercased word, or None when it is fine."""
    if key in known:
        return None
    # Before the built-in lists: some of them hold British spellings too.
    british = _british().get(key)
    if british:
        return Severity.INFO, british
    if key in _built_in():
        return None
    if _english().known([key]):
        return None
    options = _typos().get(key) or _suggestions(key)
    return (Severity.WARNING if len(options) == 1 else Severity.ERROR), options


# Kept for the process: the dictionary never changes, and finding a word's
# neighbours is most of a check's time, every time a course is checked again.
@cache
def _suggestions(key):
    """Dictionary words one edit from an unknown word, most common first."""
    checker = _english()
    options = (checker.candidates(key) or set()) - {key}
    return tuple(sorted(options, key=lambda w: (-checker.word_usage_frequency(w), w)))


def _message(word, severity, options):
    if severity == Severity.INFO:
        return f"'{word}' is the British spelling; American English writes '{' or '.join(options)}'."
    if len(options) == 1:
        return f"'{word}' is not in the dictionary. Did you mean '{options[0]}'?"
    if options:
        shown = ", ".join(options[:MAX_SUGGESTIONS])
        return f"'{word}' is not in the dictionary. Did you mean one of: {shown}?"
    return f"'{word}' is not in the dictionary, and no word is close to it."


@cache
def _english():
    return SpellChecker(distance=1)


@cache
def _built_in():
    """Every word of the built-in word lists (words/*.txt), lowercased."""
    folder = files("birdwatcher.checks").joinpath(WORD_LISTS)
    return frozenset(
        word.strip().lower()
        for item in folder.iterdir()
        if item.name.endswith(".txt")
        for word in item.read_text(encoding="utf-8").splitlines()
        if word.strip()
    )


@cache
def _typos():
    return _codespell_list("dictionary.txt")


@cache
def _british():
    return _codespell_list("dictionary_en-GB_to_en-US.txt")


def _codespell_list(name):
    """codespell's "wrong->right, other," lines as {wrong: [right, other]}; a
    reason it gives instead of a correction ("disabled because ...") is
    dropped."""
    table = {}
    text = files("codespell_lib").joinpath("data", name).read_text(encoding="utf-8")
    for line in text.splitlines():
        wrong, _, right = line.partition("->")
        options = [o.strip() for o in right.split(",")]
        table[wrong.strip().lower()] = [o for o in options if o and " " not in o]
    return table
