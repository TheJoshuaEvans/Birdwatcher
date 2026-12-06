"""
Contract tests for birdwatcher.core.ignores.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import json
import sys
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from birdwatcher.core.findings import Finding, Fix, Severity
from birdwatcher.core.ignores import (
    PATH_IGNORE_FILE,
    Ignore,
    covering,
    ignore_finding,
    ignore_for,
    ignore_path,
    line_of,
    load_ignores,
    load_path_ignores,
    save_ignores,
    save_path_ignores,
)

WHEN = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)
FINDING = Finding("links", Severity.ERROR, "docs/Page.md", 25, "Broken link.")


def test_an_ignore_matches_its_finding_and_keeps_the_reason():
    ignore = ignore_finding(FINDING, "  kept on purpose ", WHEN)
    assert ignore.matches(FINDING)
    assert ignore.reason == "kept on purpose"
    assert ignore.ignored_at == WHEN


@pytest.mark.parametrize(
    "change",
    [
        {"line": 40},
        {"line": None},
        {"severity": Severity.INFO},
        {"fix": Fix(1, "a", "b")},
    ],
    ids=["moved-line", "no-line", "severity", "fix"],
)
def test_an_ignore_still_matches_when_line_or_severity_change(change):
    ignore = ignore_finding(FINDING, "", WHEN)
    assert ignore.matches(replace(FINDING, **change))


@pytest.mark.parametrize(
    "change",
    [{"check": "other"}, {"path": "docs/Other.md"}, {"message": "Else."}],
    ids=["check", "path", "message"],
)
def test_an_ignore_does_not_match_other_findings(change):
    ignore = ignore_finding(FINDING, "", WHEN)
    assert not ignore.matches(replace(FINDING, **change))


LINE = "    ('short', 'low'): (['corp', 'coporate'])"


def test_an_ignore_of_one_line_covers_only_the_finding_on_that_line():
    one = ignore_finding(FINDING, "", WHEN, line_text=LINE)
    assert ignore_for([one], FINDING, lambda: LINE) == one
    assert ignore_for([one], FINDING, lambda: "another line") is None
    moved = replace(FINDING, line=99)  # the same line, moved down
    assert ignore_for([one], moved, lambda: LINE) == one


def test_an_ignore_without_a_line_covers_every_finding_alike():
    every = ignore_finding(FINDING, "", WHEN)
    asked = []
    assert ignore_for([every], FINDING, lambda: asked.append(1) or "x") == every
    assert asked == []  # the line is read only when an ignore names one


def test_an_ignores_line_survives_saving(tmp_path):
    store = tmp_path / "ignored.json"
    one = ignore_finding(FINDING, "why", WHEN, line_text=LINE)
    every = ignore_finding(FINDING, "", WHEN)
    save_ignores(store, tmp_path, [one, every])
    assert load_ignores(store, tmp_path) == [one, every]


def test_a_findings_line_is_read_from_its_file_once(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "Page.md").write_bytes(b"one\r\ntwo\n")  # Windows endings
    cache = {}
    finding = replace(FINDING, line=2)
    assert line_of(tmp_path, finding, cache) == "two"
    assert line_of(tmp_path, replace(FINDING, line=None), cache) is None
    assert line_of(tmp_path, replace(FINDING, line=9), cache) is None
    assert line_of(tmp_path, replace(FINDING, path="gone.md"), cache) is None


def test_saved_ignores_load_back_per_course(tmp_path):
    store = tmp_path / "ignored.json"
    first = ignore_finding(FINDING, "why", WHEN)
    second = Ignore("numbering", "docs/Labs/Lab02-X", "Shared.", "", WHEN)
    save_ignores(store, tmp_path / "a", [first, second])
    save_ignores(store, tmp_path / "b", [second])
    assert load_ignores(store, tmp_path / "a") == [first, second]
    assert load_ignores(store, tmp_path / "b") == [second]


def test_unreadable_ignores_are_left_out(tmp_path):
    store = tmp_path / "ignored.json"
    course = tmp_path / "course"
    good = ignore_finding(FINDING, "", WHEN)
    save_ignores(store, course, [good])
    data = json.loads(store.read_text(encoding="utf-8"))
    [key] = data
    data[key].append({"check": "x"})
    store.write_text(json.dumps(data), encoding="utf-8")
    assert load_ignores(store, course) == [good]


# Path ignores


@pytest.mark.parametrize(
    ("path", "covered"),
    [
        ("docs/lib", True),  # the folder itself
        ("docs/lib/a.js", True),
        ("docs/lib/deep/b.css", True),
        ("docs/library.md", False),  # a name that only starts the same
        ("docs", False),  # the folder holding it
        ("other/lib/a.js", False),
    ],
)
def test_a_path_ignore_covers_its_path_and_everything_in_it(path, covered):
    assert ignore_path("docs/lib", "", WHEN).covers(path) is covered


def test_a_path_ignore_is_tidied_and_keeps_the_reason():
    ignore = ignore_path("\\docs\\lib\\", "  jQuery, not mine ", WHEN)
    assert (ignore.path, ignore.reason, ignore.ignored_at) == (
        "docs/lib",
        "jQuery, not mine",
        WHEN,
    )


def test_the_covering_ignore_is_found():
    lib = ignore_path("docs/lib", "", WHEN)
    page = ignore_path("docs/old.html", "", WHEN)
    assert covering("docs/lib/x.js", [page, lib]) == lib
    assert covering("docs/old.html", [page, lib]) == page
    assert covering("docs/new.html", [page, lib]) is None


def test_saved_path_ignores_load_back_per_course(tmp_path):
    store = tmp_path / PATH_IGNORE_FILE
    lib = ignore_path("docs/lib", "a library", WHEN)
    page = ignore_path("docs/saved.html", "", WHEN)
    save_path_ignores(store, tmp_path / "a", [lib, page])
    save_path_ignores(store, tmp_path / "b", [page])
    assert load_path_ignores(store, tmp_path / "a") == [lib, page]
    assert load_path_ignores(store, tmp_path / "b") == [page]
    assert load_path_ignores(tmp_path / "missing.json", tmp_path / "a") == []


def test_unreadable_path_ignores_are_left_out(tmp_path):
    store = tmp_path / PATH_IGNORE_FILE
    course = tmp_path / "course"
    good = ignore_path("docs/lib", "", WHEN)
    save_path_ignores(store, course, [good])
    data = json.loads(store.read_text(encoding="utf-8"))
    [key] = data
    data[key] += [{"path": "x"}, {"path": "y", "reason": "", "ignored_at": "soon"}]
    store.write_text(json.dumps(data), encoding="utf-8")
    assert load_path_ignores(store, course) == [good]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
