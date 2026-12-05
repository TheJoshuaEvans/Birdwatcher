"""
Contract tests for birdwatcher.session.view, on sessions built with the fakes
of course_test.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys
from dataclasses import replace

import pytest

from birdwatcher.core.findings import Finding, Fix, Severity
from birdwatcher.session.course_test import (
    BROKEN,
    LINKS_TITLE,
    SCKIT,
    SECOND,
    WAIT,
    Checks,
    FakeChat,
    checked,
    connection,
    make_session,
)
from birdwatcher.session.grouping import Group, Grouping
from birdwatcher.session.rows import Row
from birdwatcher.session.view import (
    ALL_HIDDEN,
    NO_FINDINGS,
    NOT_CHECKED,
    Filters,
    build_view,
    matches_search,
    summarize,
)

NOTE = Finding("links", Severity.INFO, "docs/B.md", 1, "A note.")
ALL = frozenset(Severity)


def messages(tree):
    found = []
    for node in tree:
        if isinstance(node, Group):
            found.extend(messages(node.children))
        else:
            found.append((node.finding.message, node.state))
    return found


def view_of(tmp_path, findings, chat=None, **filters):
    session = checked(make_session(tmp_path, Checks(findings), chat))
    return session, build_view(session, Filters(**filters))


def test_by_default_errors_warnings_and_fixed_findings_show(tmp_path):
    session, _ = view_of(tmp_path, [BROKEN, SECOND, NOTE])
    session.ignore(SECOND.id)
    session.fix(BROKEN.id)
    assert session.wait(WAIT)
    view = build_view(session, Filters())
    assert messages(view.tree) == [("Broken link.", "fixed"), ("Broken link.", "open")]
    assert view.counts == {Severity.ERROR: 1, Severity.WARNING: 0, Severity.INFO: 1}
    assert (view.open_count, view.showing) == (2, 1)
    assert (view.fixed_count, view.ignored_count) == (1, 1)
    assert view.empty is None


def test_the_filters_choose_severities_and_fixed_and_ignored_findings(tmp_path):
    session, _ = view_of(tmp_path, [BROKEN, SECOND, NOTE])
    session.ignore(SECOND.id)
    view = build_view(
        session,
        Filters(severities=frozenset({Severity.INFO}), show_ignored=True),
    )
    assert messages(view.tree) == [("A note.", "open")]
    view = build_view(session, Filters(severities=ALL, show_ignored=True))
    assert ("Second problem.", "ignored") in messages(view.tree)
    view = build_view(session, Filters(severities=ALL, show_fixed=False))
    assert ("Second problem.", "ignored") not in messages(view.tree)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("", ["Broken link.", "Second problem."]),
        ("docs/b", ["Second problem."]),  # path, any case
        ("PROBLEM", ["Second problem."]),  # message, any case
        ("section links", ["Broken link.", "Second problem."]),  # check title
        ("  links ", ["Broken link.", "Second problem."]),  # check id, trimmed
        ("nowhere", []),
    ],
)
def test_the_search_matches_paths_messages_and_checks(tmp_path, text, shown):
    _, view = view_of(tmp_path, [BROKEN, SECOND], search=text)
    assert [message for message, _ in messages(view.tree)] == shown


def test_matches_search_on_a_single_row():
    titles = {"links": LINKS_TITLE}
    assert matches_search(Row(BROKEN), "a.MD", titles)
    assert not matches_search(Row(BROKEN), "B.md", titles)


def test_the_list_is_grouped_as_chosen(tmp_path):
    _, by_check = view_of(tmp_path, [BROKEN, SECOND])
    assert [group.label for group in by_check.tree] == [LINKS_TITLE]
    _, by_folder = view_of(tmp_path / "f", [BROKEN, SECOND], grouping=Grouping.FOLDER)
    assert [group.label for group in by_folder.tree] == ["docs"]


def test_an_empty_list_says_why(tmp_path):
    session = make_session(tmp_path)
    assert build_view(session, Filters()).empty == NOT_CHECKED
    _, clean = view_of(tmp_path / "clean", [])
    assert clean.empty == NO_FINDINGS
    _, hidden = view_of(tmp_path / "hidden", [NOTE])  # info is hidden by default
    assert hidden.empty == ALL_HIDDEN


def test_a_branch_summary_counts_what_it_holds(tmp_path):
    other = replace(SECOND, check="other", fix=Fix(2, "beta line", "b"))
    session, view = view_of(tmp_path, [BROKEN, SECOND, other], severities=ALL)
    view = build_view(session, Filters(severities=ALL, grouping=Grouping.FOLDER))
    [docs] = view.tree
    summary = summarize(session, docs)
    assert summary.open_count == 3
    assert summary.counts == {Severity.ERROR: 1, Severity.WARNING: 2}
    assert dict(summary.by_check) == {LINKS_TITLE: 2, "other": 1}
    assert {finding.message for finding in summary.fixable} == {
        "Broken link.",
        "Second problem.",
    }
    assert summary.fixable_files == 2


def test_a_branch_summary_lists_what_the_ai_could_be_asked(tmp_path):
    chat = FakeChat({"sckit": None})
    session, view = view_of(tmp_path, [SCKIT, BROKEN], chat, severities=ALL)
    summary = summarize(session, view.tree[1])  # the spelling branch
    assert [finding.message for finding in summary.askable] == [SCKIT.message]
    session.ask_ai([SCKIT.id], connection())
    assert session.wait(WAIT)
    view = build_view(session, Filters(severities=ALL))
    summary = summarize(session, view.tree[1])
    assert summary.askable == ()
    assert (summary.typos, summary.keeps) == (0, 1)
    assert summary.by_check == ()  # one check only


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
