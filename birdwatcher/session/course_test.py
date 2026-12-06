"""
Contract tests for birdwatcher.session.course, on real files in a temporary
course folder, with the checks run by core.run.run_checks and only the AI
model faked. The fakes here are shared with the web app's tests.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
import re
import sys
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from birdwatcher.checks.spelling_triage import KEEP
from birdwatcher.core.activity import AI, CHECK, FIX, IGNORE, UNDO, WORD
from birdwatcher.core.activity_test import collecting, has_event
from birdwatcher.core.ai import AiError, Reply, connect
from birdwatcher.core.check import Check
from birdwatcher.core.findings import Finding, Fix, Severity
from birdwatcher.core.run import run_checks
from birdwatcher.session.course import ERROR, CourseSession, Notice
from birdwatcher.session.rows import FIXED, IGNORED, OPEN

WHEN = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
WAIT = 5  # seconds a test waits for background work
PAGE_A = "one\ntwo\nthe broken line\nfour\n"
PAGE_B = "alpha\nbeta line\n"
BROKEN = Finding(
    "links",
    Severity.ERROR,
    "docs/A.md",
    3,
    "Broken link.",
    Fix(3, "the broken line", "the fixed line"),
)
SECOND = Finding("links", Severity.WARNING, "docs/B.md", 2, "Second problem.")
SLOW = Finding("slow", Severity.WARNING, "docs/B.md", 1, "Slow problem.")
LINKS_TITLE, SLOW_TITLE = "Broken section links", "Slow links"

SPELLING_PAGE = (
    "Spelling\nWe use sckit here.\nAsk Claude Sonet.\nRun `numpi` now.\nWriten by me.\n"
)
SCKIT = Finding(
    "spelling",
    Severity.ERROR,
    "docs/S.md",
    2,
    "'sckit' is not in the dictionary. Did you mean one of: skit, scat?",
)
SONET = Finding(
    "spelling",
    Severity.ERROR,
    "docs/S.md",
    3,
    "'Sonet' is not in the dictionary. Did you mean one of: sonnet, sonnets?",
)
API_KEY = "sk-or-v1-test-key"
AI_MODEL = "test/model-1"
QUESTION_ITEM = re.compile(r'^(\d+)\. "([^"]+)" in \S+: (.*)$', re.MULTILINE)


def make_course(folder):
    """A usable course folder with the pages the findings here are about."""
    docs = folder / "docs"
    docs.mkdir(parents=True)
    (docs / "A.md").write_text(PAGE_A, encoding="utf-8")
    (docs / "B.md").write_text(PAGE_B, encoding="utf-8")
    (docs / "S.md").write_text(SPELLING_PAGE, encoding="utf-8")
    return folder


class Checks:
    """
    Stands in for check_course with real checks run by run_checks: "links"
    finds `links` (changeable between runs); with `slow` given, a slow check
    reports progress (3 of 10, at en.wikipedia.org) until `gate` is set, then
    finds `slow`. Records each run's should_stop, fresh and skipped paths;
    `failure`, when set, is raised instead of checking.
    """

    def __init__(self, links=(BROKEN,), slow=None):
        self.links = list(links)
        self.slow = None if slow is None else list(slow)
        self.gate = threading.Event()
        self.gate.set()
        self.stops, self.fresh, self.skipped = [], [], []
        self.failure = None

    def __call__(
        self, course_dir, on_event=None, should_stop=None, fresh=False, skipped=()
    ):
        self.stops.append(should_stop)
        self.fresh.append(fresh)
        self.skipped.append(tuple(skipped))
        if self.failure is not None:
            raise self.failure
        checks = [Check("links", LINKS_TITLE, "d", lambda context: list(self.links))]
        if self.slow is not None:
            checks.append(Check("slow", SLOW_TITLE, "d", self._slow))
        return run_checks(
            course_dir,
            checks,
            on_event=on_event,
            should_stop=should_stop,
            skipped=skipped,
        )

    def _slow(self, context):
        context.report_progress(3, 10, "en.wikipedia.org")
        while not self.gate.wait(0.01):
            context.report_progress(3, 10, "en.wikipedia.org")
        return list(self.slow)


class FakeChat:
    """Stands in for core.ai.chat: answers each numbered question it is sent
    whose word is in `words` ({word: correction, or None to keep}), and
    records each conversation. The exceptions in `failures` are raised
    first, one per call."""

    def __init__(self, words, failures=()):
        self.words = words
        self.failures = list(failures)
        self.calls = []

    def __call__(self, connection, messages):
        self.calls.append(messages)
        if self.failures:
            raise self.failures.pop(0)
        verdicts = [
            {
                "id": int(number),
                "word": word,
                "verdict": "keep" if self.words[word] is None else "typo",
                "correction": self.words[word],
                "reason": f"the reason for {word}",
            }
            for number, word, _ in QUESTION_ITEM.findall(messages[-1]["content"])
            if word in self.words
        ]
        return Reply(json.dumps({"verdicts": verdicts}), AI_MODEL, 120, 30, 0.5)


class GatedChat(FakeChat):
    """A FakeChat that holds each answer until the test opens the gate."""

    def __init__(self, words, failures=()):
        super().__init__(words, failures)
        self.gate = threading.Event()

    def __call__(self, connection, messages):
        assert self.gate.wait(WAIT), "the test never opened the gate"
        return super().__call__(connection, messages)


def connection():
    return connect("openrouter", AI_MODEL, API_KEY)


def make_session(tmp_path, checks=None, chat=None, course=None):
    """A session on a fresh course (or `course`), with its files in
    tmp_path/settings; not checked yet."""
    course = course or make_course(tmp_path / "course")
    settings = tmp_path / "settings"
    return CourseSession(
        course,
        checks or Checks(),
        fix_log_path=settings / "fixes.json",
        ignore_path=settings / "ignored.json",
        path_ignore_path=settings / "ignored-paths.json",
        verdict_path=settings / "verdicts.json",
        send_chat=chat,
        now=lambda: WHEN,
    )


def checked(session, fresh=False):
    """Start a check and wait for it (and anything else) to end."""
    session.start_check(fresh)
    assert session.wait(WAIT), "the session never finished"
    return session


def wait_until(condition):
    deadline = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < deadline, "the session never got there"
        time.sleep(0.01)


def rows_of(session, state=None):
    return [
        (row.finding.message, row.state)
        for row in session.rows()
        if state is None or row.state == state
    ]


def page(course, name="A.md"):
    return (course / "docs" / name).read_text(encoding="utf-8")


# Checking


def test_checking_finds_the_findings_in_the_background(tmp_path):
    session = checked(make_session(tmp_path, Checks([BROKEN, SECOND])))
    assert rows_of(session) == [("Broken link.", OPEN), ("Second problem.", OPEN)]
    status = session.status()
    assert status.checked
    assert not status.running
    assert status.stopped is None
    assert session.check_titles() == {"links": LINKS_TITLE}


def test_before_any_run_nothing_is_known(tmp_path):
    session = make_session(tmp_path)
    assert session.rows() == []
    assert not session.status().checked


def test_a_running_check_reports_its_progress_and_can_be_stopped(tmp_path):
    checks = Checks(slow=[SLOW])
    checks.gate.clear()
    session = make_session(tmp_path, checks)
    session.start_check()
    wait_until(lambda: session.status().progress is not None)
    status = session.status()
    assert status.running
    assert (status.progress.title, status.progress.done, status.progress.total) == (
        SLOW_TITLE,
        3,
        10,
    )
    assert status.progress.detail == "en.wikipedia.org"
    assert rows_of(session) == [("Broken link.", OPEN)]  # the quick check's
    assert session.stop()
    assert session.wait(WAIT)
    status = session.status()
    assert not status.running
    assert status.stopped == (SLOW_TITLE,)
    assert rows_of(session) == [("Broken link.", OPEN)]
    assert not session.stop()  # nothing left to stop


def test_a_rerun_keeps_earlier_findings_until_their_check_finishes(tmp_path):
    checks = Checks(slow=[SLOW])
    session = checked(make_session(tmp_path, checks))
    checks.gate.clear()
    checks.slow = []
    session.start_check()
    wait_until(lambda: session.status().progress is not None)
    assert SLOW in [row.finding for row in session.rows()]
    checks.gate.set()
    assert session.wait(WAIT)
    assert rows_of(session) == [("Broken link.", OPEN)]


def test_a_stopped_run_keeps_the_unfinished_checks_findings(tmp_path):
    checks = Checks(slow=[SLOW])
    session = checked(make_session(tmp_path, checks))
    checks.gate.clear()
    session.start_check()
    wait_until(lambda: session.status().progress is not None)
    session.stop()
    assert session.wait(WAIT)
    assert {BROKEN, SLOW} <= {row.finding for row in session.rows()}


def test_a_new_run_stops_the_one_it_replaces(tmp_path):
    checks = Checks(slow=[SLOW])
    checks.gate.clear()
    session = make_session(tmp_path, checks)
    session.start_check()
    wait_until(lambda: session.status().progress is not None)
    session.start_check()
    wait_until(lambda: len(checks.stops) == 2)
    first, second = checks.stops
    assert first() is True
    assert second() is False
    checks.gate.set()
    assert session.wait(WAIT)
    assert [row.finding for row in session.rows()].count(SLOW) == 1


def test_a_failed_run_says_why(tmp_path):
    checks = Checks()
    checks.failure = OSError("the disk is gone")
    session = checked(make_session(tmp_path, checks))
    status = session.status()
    assert not status.running
    assert "the disk is gone" in status.error
    notices = session.take_notices()
    assert [notice.level for notice in notices] == [ERROR]
    assert session.take_notices() == []  # each notice is given once


def test_a_hard_refresh_asks_web_sites_afresh(tmp_path):
    checks = Checks()
    session = checked(make_session(tmp_path, checks))
    checked(session, fresh=True)
    assert checks.fresh == [False, True]


# Fixing


SLOW_FIX = Finding(
    "slow", Severity.WARNING, "docs/B.md", 2, "Slow fix.", Fix(2, "beta line", "beta")
)


def test_a_fixed_finding_is_never_shown_open_while_its_check_runs_again(tmp_path):
    checks = Checks(links=[], slow=[SLOW_FIX])
    session = checked(make_session(tmp_path, checks))
    checks.gate.clear()  # the check that found it waits
    checks.slow = []
    session.fix(SLOW_FIX.id)
    wait_until(lambda: session.status().progress is not None)
    assert rows_of(session) == [("Slow fix.", FIXED)]  # not also still open
    checks.gate.set()
    assert session.wait(WAIT)
    assert rows_of(session) == [("Slow fix.", FIXED)]


def test_findings_fixed_together_are_never_shown_open_either(tmp_path):
    other = Finding(
        "slow",
        Severity.WARNING,
        "docs/A.md",
        3,
        "Slow two.",
        Fix(3, "the broken line", "x"),
    )
    checks = Checks(links=[], slow=[SLOW_FIX, other])
    session = checked(make_session(tmp_path, checks))
    checks.gate.clear()
    checks.slow = []
    session.fix_all([SLOW_FIX.id, other.id])
    wait_until(lambda: session.status().progress is not None)
    assert sorted(rows_of(session)) == [("Slow fix.", FIXED), ("Slow two.", FIXED)]
    checks.gate.set()
    assert session.wait(WAIT)


def test_an_undone_fix_shows_open_while_its_check_runs_again(tmp_path):
    checks = Checks(links=[], slow=[SLOW_FIX])
    session = checked(make_session(tmp_path, checks))
    checks.slow = []
    session.fix(SLOW_FIX.id)
    assert session.wait(WAIT)
    checks.gate.clear()
    checks.slow = [SLOW_FIX]
    session.undo(SLOW_FIX.id)
    wait_until(lambda: session.status().progress is not None)
    assert rows_of(session) == [("Slow fix.", OPEN)]  # not gone until checked
    checks.gate.set()
    assert session.wait(WAIT)
    assert rows_of(session) == [("Slow fix.", OPEN)]


def test_fixing_changes_the_file_records_the_fix_and_checks_again(tmp_path):
    checks = Checks()
    session = checked(make_session(tmp_path, checks))
    checks.links = []  # the next run no longer finds it
    notice = session.fix(BROKEN.id)
    assert notice.level != ERROR
    assert session.wait(WAIT)
    assert "the fixed line" in page(session.course_dir)
    assert rows_of(session) == [("Broken link.", FIXED)]
    again = checked(make_session(tmp_path, checks, course=session.course_dir))
    assert rows_of(again) == [("Broken link.", FIXED)]  # the fix log is kept


def test_a_fix_that_no_longer_applies_is_refused(tmp_path):
    session = checked(make_session(tmp_path))
    (session.course_dir / "docs" / "A.md").write_text("changed\n", encoding="utf-8")
    notice = session.fix(BROKEN.id)
    assert notice.level == ERROR
    assert rows_of(session, FIXED) == []


def test_undo_puts_the_text_back_and_reopens_the_finding(tmp_path):
    session = checked(make_session(tmp_path))
    session.fix(BROKEN.id)
    assert session.wait(WAIT)
    notice = session.undo(BROKEN.id)
    assert notice.level != ERROR
    assert session.wait(WAIT)
    assert page(session.course_dir) == PAGE_A
    assert rows_of(session) == [("Broken link.", OPEN)]


def test_clearing_forgets_fixes_but_keeps_the_files(tmp_path):
    checks = Checks([BROKEN, SECOND])
    session = checked(make_session(tmp_path, checks))
    session.fix(BROKEN.id)
    assert session.wait(WAIT)
    session.clear(BROKEN.id)
    assert rows_of(session, FIXED) == []
    assert "the fixed line" in page(session.course_dir)


def test_fixing_several_fixes_what_it_can_and_checks_once(tmp_path):
    other = Finding(
        "links", Severity.ERROR, "docs/B.md", 2, "Other.", Fix(2, "beta line", "b")
    )
    gone = Finding(
        "links", Severity.ERROR, "docs/B.md", 1, "Gone.", Fix(1, "not there", "x")
    )
    checks = Checks([BROKEN, other, gone])
    session = checked(make_session(tmp_path, checks))
    report = session.fix_all([BROKEN.id, other.id, gone.id])
    assert (report.fixed, report.total) == (2, 3)
    assert [finding for finding, _ in report.failures] == [gone]
    assert session.wait(WAIT)
    assert len(checks.stops) == 2  # one check for the whole batch


# Ignoring


def test_ignoring_hides_a_finding_with_its_reason_until_unignored(tmp_path):
    session = checked(make_session(tmp_path))
    session.ignore(BROKEN.id, "on purpose")
    [row] = session.rows()
    assert row.state == IGNORED
    assert row.ignore.reason == "on purpose"
    again = checked(make_session(tmp_path, course=session.course_dir))
    assert rows_of(again) == [("Broken link.", IGNORED)]  # the list is kept
    again.unignore(BROKEN.id)
    assert rows_of(again) == [("Broken link.", OPEN)]


def test_fixed_and_unknown_findings_cannot_be_ignored_or_fixed(tmp_path):
    checks = Checks()
    session = checked(make_session(tmp_path, checks))
    checks.links = []  # fixed for good: only the FIXED row is left
    session.fix(BROKEN.id)
    assert session.wait(WAIT)
    assert session.ignore(BROKEN.id).level == ERROR  # only open findings
    for action in (session.fix, session.undo, session.unignore, session.add_word):
        assert action("nosuchfinding").level == ERROR


# Findings that say the same thing in one file

REPEATS = [
    Finding(
        "spelling",
        Severity.WARNING,
        "docs/S.md",
        n,
        "'datset' typo.",
        Fix(n, "datset", "dataset"),
    )
    for n in (5, 2)
] + [
    Finding(
        "spelling",
        Severity.WARNING,
        "docs/S.md",
        4,
        "'Datset' typo.",
        Fix(4, "Datset", "Dataset"),
    ),
    Finding(
        "spelling",
        Severity.WARNING,
        "docs/A.md",
        1,
        "'datset' typo.",
        Fix(1, "datset", "dataset"),
    ),
]


def test_findings_alike_in_a_file_are_grouped_in_line_order(tmp_path):
    session = checked(make_session(tmp_path, Checks(REPEATS)))
    late, early, capital, elsewhere = REPEATS
    alike = session.alike("docs/S.md")
    assert alike[early.id] == alike[late.id] == (early.id, late.id)
    assert capital.id not in alike  # a different message: alone
    assert elsewhere.id not in alike  # another file
    session.ignore(late.id)
    assert session.alike("docs/S.md") == {}  # only open findings count


def test_findings_alike_can_be_fixed_together(tmp_path):
    session = checked(make_session(tmp_path, Checks(REPEATS)))
    page = session.course_dir / "docs" / "S.md"
    page.write_text("x\ndatset one\nx\nDatset\ndatset two\n", encoding="utf-8")
    early = REPEATS[1]
    report = session.fix_all(session.alike("docs/S.md")[early.id])
    assert (report.fixed, report.total) == (2, 2)
    assert session.wait(WAIT)


def with_repeats(tmp_path):
    """A session whose S.md has the same misspelling on lines 2 and 5."""
    checks = Checks(REPEATS)
    session = checked(make_session(tmp_path, checks))
    page = session.course_dir / "docs" / "S.md"
    page.write_text("x\ndatset one\nx\nDatset\ndatset two\n", encoding="utf-8")
    return session, checks, page


def states_of(session, *findings):
    by_id = {row.finding.id: row.state for row in session.rows()}
    return [by_id.get(finding.id) for finding in findings]


def test_ignoring_one_of_findings_alike_leaves_the_others(tmp_path):
    session, _, _ = with_repeats(tmp_path)
    late, early = REPEATS[0], REPEATS[1]
    session.ignore(early.id, "on purpose")
    assert states_of(session, early, late) == [IGNORED, OPEN]
    session.unignore(early.id)
    assert states_of(session, early, late) == [OPEN, OPEN]


def test_ignoring_all_alike_ignores_every_one_in_the_file(tmp_path):
    session, _, _ = with_repeats(tmp_path)
    late, early = REPEATS[0], REPEATS[1]
    session.ignore(early.id)  # one first: ignoring all takes its place
    session.ignore(late.id, "not a typo here", alike=True)
    assert states_of(session, early, late) == [IGNORED, IGNORED]
    again = checked(make_session(tmp_path, Checks(REPEATS), course=session.course_dir))
    assert states_of(again, early, late) == [IGNORED, IGNORED]  # remembered
    [row] = [r for r in again.rows() if r.finding.id == early.id]
    assert row.ignore.reason == "not a typo here"  # the one ignore of all


def test_an_ignore_of_one_finding_follows_its_line_when_it_moves(tmp_path):
    session, checks, page = with_repeats(tmp_path)
    early = REPEATS[1]
    session.ignore(early.id)
    page.write_text("new\nx\ndatset one\nx\nDatset\ndatset two\n", encoding="utf-8")
    moved = [
        replace(f, line=f.line + 1, fix=replace(f.fix, line=f.line + 1))
        for f in REPEATS
    ]
    checks.links = moved
    checked(session)
    assert states_of(session, moved[1], moved[0]) == [IGNORED, OPEN]


# Ignoring files and folders


def test_ignoring_a_folder_hides_what_is_in_it_and_skips_it_from_then_on(tmp_path):
    checks = Checks([BROKEN, SECOND])
    session = checked(make_session(tmp_path, checks))
    notice = session.ignore_path("docs\\", "  not mine ")
    assert notice.level != ERROR
    assert rows_of(session) == []  # at once, before any check
    [ignore] = session.path_ignores()
    assert (ignore.path, ignore.reason) == ("docs", "not mine")
    assert session.ignored_path("docs/A.md") == ignore
    assert session.ignored_path("other.md") is None
    checked(session)
    assert checks.skipped[-1] == ("docs",)  # the next check leaves it unread
    again = make_session(tmp_path, checks, course=session.course_dir)
    assert [i.path for i in again.path_ignores()] == ["docs"]  # remembered


def test_ignoring_a_file_hides_only_that_file(tmp_path):
    session = checked(make_session(tmp_path, Checks([BROKEN, SECOND])))
    session.ignore_path("docs/A.md")
    assert rows_of(session) == [("Second problem.", OPEN)]


def test_stopping_ignoring_a_path_checks_again(tmp_path):
    checks = Checks([BROKEN])
    session = checked(make_session(tmp_path, checks))
    session.ignore_path("docs")
    assert session.unignore_path("docs").level != ERROR
    assert session.wait(WAIT)
    assert session.path_ignores() == []
    assert checks.skipped[-1] == ()  # checked again, everything read
    assert rows_of(session) == [("Broken link.", OPEN)]


@pytest.mark.parametrize("path", ["", ".", "../elsewhere", "docs/missing.md"])
def test_only_the_courses_own_files_and_folders_can_be_ignored(tmp_path, path):
    session = checked(make_session(tmp_path))
    assert session.ignore_path(path).level == ERROR
    assert session.path_ignores() == []


def test_ignoring_a_path_twice_or_unknown_paths_change_nothing(tmp_path):
    session = checked(make_session(tmp_path))
    session.ignore_path("docs")
    assert session.ignore_path("docs/A.md").level == ERROR  # already covered
    assert session.unignore_path("docs/A.md").level == ERROR  # not an ignore
    assert [i.path for i in session.path_ignores()] == ["docs"]


# The course's dictionary


def test_adding_a_word_writes_the_course_dictionary_and_checks_again(tmp_path):
    checks = Checks([SCKIT])
    session = checked(make_session(tmp_path, checks))
    notice = session.add_word(SCKIT.id)
    assert "sckit" in notice.text
    assert session.wait(WAIT)
    words = json.loads((session.course_dir / "cspell.json").read_text("utf-8"))
    assert "sckit" in words["words"]
    assert len(checks.stops) == 2


def test_only_a_spelling_finding_has_a_word_to_add(tmp_path):
    session = checked(make_session(tmp_path))
    assert session.add_word(BROKEN.id).level == ERROR


# Asking the AI


def test_asking_the_ai_keeps_verdicts_and_the_fixes_they_decide(tmp_path):
    chat = FakeChat({"sckit": "scikit", "Sonet": None})
    session = checked(make_session(tmp_path, Checks([SCKIT, SONET]), chat))
    assert all(session.can_ask(row) for row in session.rows())
    notice = session.ask_ai([SCKIT.id, SONET.id], connection())
    assert AI_MODEL in notice.text
    assert session.wait(WAIT)
    assert session.verdict(SCKIT).correction == "scikit"
    assert session.verdict(SONET).kind == KEEP
    fixes = {row.finding.message: row.finding.fix for row in session.rows()}
    sckit_fix = fixes[SCKIT.message]
    assert (sckit_fix.line, sckit_fix.before, sckit_fix.after) == (2, "sckit", "scikit")
    assert fixes[SONET.message] is None
    [report] = session.take_notices()
    assert "2 of 2" in report.text
    again = checked(make_session(tmp_path, Checks([SCKIT]), course=session.course_dir))
    assert again.verdict(SCKIT).correction == "scikit"  # the verdicts are kept


def test_a_files_unasked_errors_are_those_without_a_verdict(tmp_path):
    chat = FakeChat({"sckit": "scikit"})
    session = checked(make_session(tmp_path, Checks([BROKEN, SCKIT, SONET]), chat))
    assert session.unasked("docs/S.md") == [SCKIT.id, SONET.id]
    assert session.unasked("docs/A.md") == []  # a broken link is not asked about
    session.ask_ai([SCKIT.id], connection())
    assert session.wait(WAIT)
    assert session.unasked("docs/S.md") == [SONET.id]


def test_without_a_way_to_chat_a_file_has_nothing_to_ask(tmp_path):
    session = checked(make_session(tmp_path, Checks([SCKIT])))
    assert session.unasked("docs/S.md") == []


def test_asking_shows_progress_and_can_be_stopped(tmp_path):
    chat = GatedChat({"sckit": "scikit"})
    session = checked(make_session(tmp_path, Checks([SCKIT]), chat))
    session.ask_ai([SCKIT.id], connection())
    wait_until(lambda: chat.calls == [] and session.status().asking is not None)
    asking = session.status().asking
    assert (asking.model, asking.total) == (AI_MODEL, 1)
    assert session.stop()
    assert session.status().asking.stopping
    chat.gate.set()  # the request already sent is answered
    assert session.wait(WAIT)
    assert session.status().asking is None


def test_a_failing_model_is_reported(tmp_path):
    chat = FakeChat({}, failures=[AiError("No credit left.")])
    session = checked(make_session(tmp_path, Checks([SCKIT]), chat))
    session.ask_ai([SCKIT.id], connection())
    assert session.wait(WAIT)
    [notice] = session.take_notices()
    assert notice.level == ERROR
    assert "No credit left." in notice.text
    assert session.verdict(SCKIT) is None


def test_without_a_way_to_chat_the_ai_cannot_be_asked(tmp_path):
    session = checked(make_session(tmp_path, Checks([SCKIT])))
    assert not any(session.can_ask(row) for row in session.rows())
    assert session.ask_ai([SCKIT.id], connection()).level == ERROR


def test_only_open_spelling_errors_are_asked_about(tmp_path):
    chat = FakeChat({})
    session = checked(make_session(tmp_path, Checks([BROKEN, SCKIT]), chat))
    asks = {row.finding.check: session.can_ask(row) for row in session.rows()}
    assert asks == {"links": False, "spelling": True}
    assert session.ask_ai([BROKEN.id], connection()) is None  # nothing to ask
    assert session.estimate([SCKIT.id]).questions == 1


def test_the_version_changes_whenever_the_list_may_have(tmp_path):
    session = make_session(tmp_path)
    before = session.version()
    checked(session)
    after_check = session.version()
    assert after_check != before
    assert session.version() == after_check  # looking changes nothing
    session.ignore(BROKEN.id)
    after_ignore = session.version()
    assert after_ignore != after_check
    session.unignore(BROKEN.id)
    assert session.version() != after_ignore


def test_a_notice_is_a_sentence_with_a_level():
    assert Notice("Done.").level != ERROR


# The activity feed


def test_what_a_session_does_is_activity(tmp_path):
    chat = FakeChat({"sckit": "scikit"})
    checks = Checks([BROKEN, SECOND, SCKIT])
    with collecting() as feed:
        session = checked(make_session(tmp_path, checks, chat))
        session.fix(BROKEN.id)
        assert session.wait(WAIT)
        session.undo(BROKEN.id)
        assert session.wait(WAIT)
        session.fix(BROKEN.id)
        assert session.wait(WAIT)
        session.clear(BROKEN.id)
        session.ignore(SECOND.id, "on purpose")
        session.unignore(SECOND.id)
        session.ignore_path("docs/B.md", "not mine")
        session.unignore_path("docs/B.md")
        assert session.wait(WAIT)
        session.ask_ai([SCKIT.id], connection())
        assert session.wait(WAIT)
        session.add_word(SCKIT.id)
        assert session.wait(WAIT)
    for kind, words in (
        (CHECK, f"checking {session.course_dir}"),
        (CHECK, "3 findings"),
        (FIX, "fixed docs/A.md"),
        (UNDO, "undid docs/A.md"),
        (FIX, "cleared the fix of"),
        (IGNORE, "ignored links docs/B.md"),
        (IGNORE, "un-ignored links docs/B.md"),
        (IGNORE, "ignoring docs/B.md, reason: not mine"),
        (IGNORE, "checking docs/B.md again"),
        (AI, f"asking {AI_MODEL}"),
        (AI, "verdict"),
        (WORD, "added 'sckit'"),
    ):
        assert has_event(feed, kind, words), (kind, words)
    # A run's per-check timings stay in the log file.
    assert not any("findings in" in event.message for event in feed.events())


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
