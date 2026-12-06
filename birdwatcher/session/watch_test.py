"""
Contract tests for birdwatcher.session.watch: a course watched read-only.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import ast
import os
import sys
import threading
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from birdwatcher.checks.spelling_triage import TYPO, Verdict, save_verdicts, verdict_key
from birdwatcher.core.activity import CHECK
from birdwatcher.core.activity_test import collecting, has_event
from birdwatcher.core.check import Check
from birdwatcher.core.config import Config, save_config
from birdwatcher.core.findings import Finding, Fix, Severity
from birdwatcher.core.ignores import (
    ignore_finding,
    ignore_path,
    save_ignores,
    save_path_ignores,
)
from birdwatcher.session import watch as watch_module
from birdwatcher.session.course_test import BROKEN, SCKIT, SECOND, WAIT, make_course
from birdwatcher.session.view import overview
from birdwatcher.session.watch import (
    AI_SOURCE,
    CHECK_SOURCE,
    CourseError,
    CourseWatch,
    Watches,
    detail,
    select,
    stable_keys,
)

WHEN = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
STYLE = Finding("links", Severity.INFO, "docs/B.md", 1, "Style note.")
SITE = Finding("sites", Severity.ERROR, "docs/B.md", 2, "Gone: https://x.example.")
WHOLE_FILE = Finding("links", Severity.WARNING, "docs/B.md", None, "Whole file.")


class FakeCourse:
    """Two checks over findings a test can change: "links" (no network) and
    "sites" (network), counting their runs; "links" waits for `gate` and
    raises `failure` when set. The fingerprint is `version`, bumped by the
    test when "the files changed"."""

    def __init__(self, links=(BROKEN, SECOND), sites=()):
        self.links, self.sites = list(links), list(sites)
        self.runs = Counter()
        self.gate = threading.Event()
        self.gate.set()
        self.failure = None
        self.version = 0
        self.fresh = []
        self.skipped = []  # each "links" run's skipped paths

    def checks(self):
        return (
            Check("links", "Broken links", "d", self._links),
            Check("sites", "Dead sites", "d", self._sites, network=True),
        )

    def _links(self, context):
        self.runs["links"] += 1
        self.skipped.append(context.skipped)
        assert self.gate.wait(WAIT), "the test never opened the gate"
        if self.failure is not None:
            raise self.failure
        return list(self.links)

    def _sites(self, context):
        self.runs["sites"] += 1
        assert context.look_up_links is not None
        return list(self.sites)

    def link_look_up(self, fresh):
        self.fresh.append(fresh)
        return lambda urls, report_progress=None: {}

    def fingerprint(self, course_dir):
        return self.version


def watched(tmp_path, fake=None):
    """A CourseWatch on a fresh course, with its settings in tmp_path/settings."""
    fake = fake or FakeCourse()
    course = make_course(tmp_path / "course")
    settings = tmp_path / "settings"
    watch = CourseWatch(
        course,
        fake.checks(),
        link_look_up=fake.link_look_up,
        ignore_path=settings / "ignored.json",
        path_ignore_path=settings / "ignored-paths.json",
        verdict_path=settings / "verdicts.json",
        fingerprint=fake.fingerprint,
    )
    return watch, fake, course, settings


def keys_of(findings):
    return [item.key for item in findings]


def key_of(snapshot, finding):
    [item] = [
        item for item in snapshot.findings if item.finding.message == finding.message
    ]
    return item.key


def touched(path):
    """Move a file's time on, as a later save would (times can be coarse)."""
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))


# Keys


def test_keys_stay_the_same_when_lines_move():
    moved = Finding(BROKEN.check, BROKEN.severity, BROKEN.path, 9, BROKEN.message)
    assert stable_keys([BROKEN]) == stable_keys([moved])


def test_findings_alike_in_one_file_get_their_own_keys():
    twin = Finding(BROKEN.check, BROKEN.severity, BROKEN.path, 7, BROKEN.message)
    elsewhere = Finding(BROKEN.check, BROKEN.severity, "docs/B.md", 3, BROKEN.message)
    keys = stable_keys([BROKEN, twin, elsewhere])
    assert len(set(keys)) == 3


# Keeping up with the files


def test_the_first_look_checks_the_files_but_not_the_network(tmp_path):
    watch, fake, _, _ = watched(tmp_path)
    snapshot, changes = watch.current()
    assert [item.finding for item in snapshot.findings] == [BROKEN, SECOND]
    assert fake.runs == Counter(links=1)
    assert snapshot.network_checked_at is None
    assert snapshot.stale_network
    assert changes is None


def test_each_check_is_activity_naming_the_course(tmp_path):
    with collecting() as feed:
        watch, _, course, _ = watched(tmp_path)
        watch.current()
        watch.current()  # nothing changed: nothing runs, nothing said
    assert has_event(feed, CHECK, f"checking {course}")
    assert has_event(feed, CHECK, f"checked {course}: 2 findings")
    assert len(feed.events()) == 2


def test_nothing_runs_again_while_nothing_changed(tmp_path):
    watch, fake, _, _ = watched(tmp_path)
    first, _ = watch.current()
    again, changes = watch.current()
    assert fake.runs == Counter(links=1)
    assert again.findings == first.findings
    assert changes is None


def test_changed_files_are_checked_again_and_the_changes_said(tmp_path):
    watch, fake, _, _ = watched(tmp_path)
    before, _ = watch.current()
    fake.links = [SECOND, STYLE]
    fake.version += 1
    after, changes = watch.current()
    assert fake.runs["links"] == 2
    assert keys_of(changes.resolved) == [key_of(before, BROKEN)]
    assert [item.finding for item in changes.new] == [STYLE]
    assert key_of(after, SECOND) == key_of(before, SECOND)


def test_the_network_checks_run_only_when_asked_and_are_kept(tmp_path):
    watch, fake, _, _ = watched(tmp_path, FakeCourse(sites=[SITE]))
    snapshot, _ = watch.current(network=True)
    assert fake.runs == Counter(links=1, sites=1)
    assert SITE in [item.finding for item in snapshot.findings]
    assert snapshot.network_checked_at is not None
    assert not snapshot.stale_network
    fake.version += 1
    snapshot, _ = watch.current()
    assert fake.runs == Counter(links=2, sites=1)
    assert SITE in [item.finding for item in snapshot.findings]
    assert snapshot.stale_network


def test_web_sites_are_asked_afresh_only_when_asked(tmp_path):
    watch, fake, _, _ = watched(tmp_path)
    watch.current(network=True)
    watch.current(network=True, fresh_links=True)
    assert fake.fresh == [False, True]


def test_a_recheck_runs_even_when_nothing_changed_and_can_be_limited(tmp_path):
    watch, fake, _, _ = watched(tmp_path)
    watch.current()
    watch.current(recheck=True)
    watch.current(recheck=True, network=True, only={"sites"})
    assert fake.runs == Counter(links=2, sites=1)


def test_parallel_looks_share_one_check(tmp_path):
    watch, fake, _, _ = watched(tmp_path)
    fake.gate.clear()
    threads = [threading.Thread(target=watch.current) for _ in range(3)]
    for thread in threads:
        thread.start()
    fake.gate.set()
    for thread in threads:
        thread.join(WAIT)
    assert fake.runs == Counter(links=1)


def test_a_failed_check_is_reported_with_its_error(tmp_path):
    fake = FakeCourse()
    fake.failure = ValueError("boom")
    watch, _, _, _ = watched(tmp_path, fake)
    snapshot, _ = watch.current()
    [(check_id, error)] = snapshot.failed
    assert check_id == "links"
    assert "boom" in error


# What the web app decided


def test_ignores_made_in_the_web_app_later_are_respected(tmp_path):
    watch, _, course, settings = watched(tmp_path)
    watch.current()
    path = settings / "ignored.json"
    save_ignores(path, course, [ignore_finding(BROKEN, "on purpose", WHEN)])
    touched(path)
    snapshot, _ = watch.current()
    [ignored] = [item for item in snapshot.findings if item.ignore is not None]
    assert ignored.finding == BROKEN
    assert ignored.ignore.reason == "on purpose"


def test_files_ignored_in_the_web_app_later_are_left_unchecked(tmp_path):
    watch, fake, course, settings = watched(tmp_path)
    watch.current()
    path = settings / "ignored-paths.json"
    lib = ignore_path("docs/A.md", "not mine", WHEN)
    save_path_ignores(path, course, [lib])
    touched(path)
    snapshot, _ = watch.current()
    assert BROKEN not in [item.finding for item in snapshot.findings]
    assert fake.skipped[-1] == ("docs/A.md",)  # checked again, leaving it unread
    assert snapshot.path_ignores == (lib,)


def test_a_path_no_longer_ignored_is_read_again(tmp_path):
    watch, fake, course, settings = watched(tmp_path)
    path = settings / "ignored-paths.json"
    save_path_ignores(path, course, [ignore_path("docs", "", WHEN)])
    first, _ = watch.current()
    assert first.findings == ()
    save_path_ignores(path, course, [])
    touched(path)
    snapshot, _ = watch.current()
    assert fake.skipped[-1] == ()
    assert BROKEN in [item.finding for item in snapshot.findings]


def test_an_ignore_of_one_line_is_respected_on_that_line_only(tmp_path):
    watch, _, course, settings = watched(tmp_path)
    path = settings / "ignored.json"
    line = (course / "docs" / "A.md").read_text(encoding="utf-8").splitlines()[2]
    save_ignores(path, course, [ignore_finding(BROKEN, "", WHEN, line_text=line)])
    snapshot, _ = watch.current()
    [ignored] = [item for item in snapshot.findings if item.ignore is not None]
    assert ignored.finding == BROKEN
    save_ignores(path, course, [ignore_finding(BROKEN, "", WHEN, line_text="other")])
    touched(path)
    snapshot, _ = watch.current()
    assert [item for item in snapshot.findings if item.ignore is not None] == []


def test_an_ai_verdict_decides_a_spelling_errors_fix(tmp_path):
    watch, _, course, settings = watched(tmp_path, FakeCourse(links=[SCKIT]))
    word, context = verdict_key(course, SCKIT)
    verdict = Verdict(word, context, TYPO, "scikit", "a library's name", "test/model")
    save_verdicts(settings / "verdicts.json", course, {(word, context): verdict})
    [item] = watch.current()[0].findings
    assert item.fix_source == AI_SOURCE
    assert item.verdict == verdict
    assert item.finding.fix.after == "scikit"


def test_a_checks_own_fix_says_so(tmp_path):
    watch, _, _, _ = watched(tmp_path)
    [broken] = [i for i in watch.current()[0].findings if i.finding == BROKEN]
    assert broken.fix_source == CHECK_SOURCE


def test_fixes_recorded_in_the_web_app_are_not_findings(tmp_path):
    watch, _, _, _ = watched(tmp_path)
    assert all(item.ignore is None for item in watch.current()[0].findings)
    assert len(watch.current()[0].findings) == 2  # the fix log adds nothing


def test_a_snapshot_has_an_overview(tmp_path):
    watch, _, _, _ = watched(tmp_path, FakeCourse(links=[BROKEN, SECOND, STYLE]))
    summary = overview(watch.current()[0])
    assert summary.counts[Severity.ERROR] == 1
    assert summary.needs_look == 2


# Choosing findings


def test_errors_and_warnings_are_chosen_unless_info_is_asked_for(tmp_path):
    watch, _, _, _ = watched(tmp_path, FakeCourse(links=[BROKEN, SECOND, STYLE]))
    snapshot, _ = watch.current()
    assert STYLE not in [i.finding for i in select(snapshot)]
    assert STYLE in [i.finding for i in select(snapshot, min_severity=Severity.INFO)]


@pytest.mark.parametrize("path", ["docs/B.md", "docs\\B.md", "./docs/B.md", "docs"])
def test_findings_can_be_chosen_by_file_or_folder(tmp_path, path):
    watch, _, _, _ = watched(tmp_path)
    snapshot, _ = watch.current()
    chosen = [i.finding for i in select(snapshot, path=path)]
    assert SECOND in chosen
    assert (BROKEN in chosen) == (path == "docs")


def test_a_path_can_be_absolute_inside_the_course(tmp_path):
    watch, _, course, _ = watched(tmp_path)
    snapshot, _ = watch.current()
    absolute = str(course / "docs" / "A.md")
    assert [i.finding for i in select(snapshot, path=absolute)] == [BROKEN]


def test_a_path_outside_the_course_is_refused(tmp_path):
    watch, _, _, _ = watched(tmp_path)
    snapshot, _ = watch.current()
    with pytest.raises(CourseError):
        select(snapshot, path=str(tmp_path / "elsewhere"))


def test_findings_can_be_chosen_by_check_fix_and_ignore(tmp_path):
    watch, _, course, settings = watched(tmp_path)
    save_ignores(settings / "ignored.json", course, [ignore_finding(SECOND, "", WHEN)])
    snapshot, _ = watch.current()
    assert [i.finding for i in select(snapshot)] == [BROKEN]
    assert [i.finding for i in select(snapshot, include_ignored=True)] == [
        BROKEN,
        SECOND,
    ]
    assert [i.finding for i in select(snapshot, fixable_only=True)] == [BROKEN]
    assert select(snapshot, check="sites") == []


# A finding in detail


def test_a_finding_in_detail_has_its_line_context_and_ready_edits(tmp_path):
    watch, _, course, _ = watched(tmp_path)
    snapshot, _ = watch.current()
    [broken] = [i for i in snapshot.findings if i.finding == BROKEN]
    shown = detail(snapshot, broken, context_lines=1)
    assert shown.file == course / "docs" / "A.md"
    assert shown.line_text == "the broken line"
    assert shown.context == ((2, "two"), (3, "the broken line"), (4, "four"))
    assert shown.edits[0].old == "the broken line"
    assert shown.edits[0].new == "the fixed line"


def test_a_finding_about_a_whole_file_has_no_line(tmp_path):
    watch, _, _, _ = watched(tmp_path, FakeCourse(links=[WHOLE_FILE]))
    snapshot, _ = watch.current()
    shown = detail(snapshot, snapshot.findings[0])
    assert (shown.line_text, shown.context, shown.edits) == (None, (), None)


def test_a_fix_the_file_no_longer_fits_has_no_edits(tmp_path):
    stale = Finding(
        "links", Severity.ERROR, "docs/A.md", 1, "Old.", Fix(1, "gone", "x")
    )
    watch, _, _, _ = watched(tmp_path, FakeCourse(links=[stale]))
    snapshot, _ = watch.current()
    assert detail(snapshot, snapshot.findings[0]).edits is None


# Which course


def make_settings(tmp_path, course=None, recent=()):
    path = tmp_path / "settings" / "config.json"
    if course is not None:
        save_config(path, Config(course_dir=course, recent=tuple(recent)))
    return path


def test_the_course_given_at_start_comes_first(tmp_path):
    given = make_course(tmp_path / "given")
    cwd = make_course(tmp_path / "cwd")
    saved = make_course(tmp_path / "saved")
    watches = Watches(make_settings(tmp_path, saved), course_dir=given, cwd=cwd)
    assert watches.default_course() == given


def test_then_the_working_folder_when_it_is_a_course(tmp_path):
    cwd = make_course(tmp_path / "cwd")
    saved = make_course(tmp_path / "saved")
    assert Watches(make_settings(tmp_path, saved), cwd=cwd).default_course() == cwd
    not_a_course = tmp_path / "plain"
    not_a_course.mkdir()
    watches = Watches(make_settings(tmp_path, saved), cwd=not_a_course)
    assert watches.default_course() == saved


def test_a_named_course_has_one_watch(tmp_path):
    course = make_course(tmp_path / "course")
    watches = Watches(make_settings(tmp_path))
    assert watches.get(str(course)) is watches.get(course)
    assert isinstance(watches.get(course), CourseWatch)


def test_no_course_at_all_is_explained(tmp_path):
    watches = Watches(make_settings(tmp_path), cwd=tmp_path)
    with pytest.raises(CourseError, match="course"):
        watches.get()


def test_an_unusable_course_is_explained_with_the_saved_ones(tmp_path):
    saved = make_course(tmp_path / "saved")
    watches = Watches(make_settings(tmp_path, saved, recent=[saved]))
    with pytest.raises(CourseError) as refused:
        watches.get(tmp_path / "nowhere")
    assert "nowhere" in str(refused.value)
    assert str(saved) in str(refused.value)


# Read-only by construction

WRITERS = {
    "apply_fix",
    "undo_fix",
    "add_words",
    "write_entries",
    "save_config",
    "save_fixed",
    "save_ignores",
    "save_path_ignores",
    "save_verdicts",
    "ignore_finding",
    "ignore_path",
}


def test_watching_can_reach_no_function_that_writes():
    tree = ast.parse(Path(watch_module.__file__).read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert imported.isdisjoint(WRITERS)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
