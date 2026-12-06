"""
The MCP server: Birdwatcher's deterministic findings for a coding agent
(Claude Code, Copilot), over standard input and output. Read-only: the agent
makes the edits with its own tools, and Birdwatcher checks again when the
files change (session.watch).

Every tool answers with compact JSON text and the same data as structured
content.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
import logging
import sys
from pathlib import Path
from typing import Annotated, Literal

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from birdwatcher.core.findings import Severity
from birdwatcher.session.view import overview
from birdwatcher.session.watch import CourseError, Watches, detail, select

_log = logging.getLogger(__name__)

INSTRUCTIONS = """\
Birdwatcher checks a course website's materials (Markdown pages, links,
spelling, Python style) and reports findings. It is read-only: you make the
edits with your own tools, and the instructor reviews them before committing.

- Start with course_summary, then list_findings (by file or check). Fixable
  findings carry `edits`: replace each `old` with `new` exactly, in order;
  each `old` occurs once in the file.
- Answers re-check the files whenever they changed, and say what changed
  (`changes`), so you can confirm an edit worked. recheck also asks web
  sites about links to other sites.
- Leave ignored findings alone: the instructor decided to keep them. The
  files and folders in `not_checked` (course_summary) are not checked at
  all, someone else's code kept in the course, say: leave them alone too.
- A fix from an AI verdict (`fix_source: ai-verdict`) is a model's opinion:
  mention it to the instructor.
- Lines are 1-based; paths are relative to `course_dir`. A finding's id stays
  the same when lines move.
"""

DEFAULT_LIMIT = 50  # findings in one list_findings answer
MAX_LIMIT = 200
MAX_SHOWN = 20  # findings in one show_findings answer
MAX_CONTEXT = 20  # lines around a finding in show_findings
CHANGES_LISTED = 10  # new findings listed in `changes`
GONE = (
    "Not in the current findings: list_findings again (ids stay the same when "
    "lines move, so this one was fixed, or never existed)."
)

READ = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
READ_ONLINE = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
)


def build_server(watches):
    """
    The MCP server, with its tools:

    - course_summary(course?): counts by severity and check, the pages with
      the most to fix, failed checks, the paths not checked, when it was
      checked.
    - list_findings(course?, path?, check?, min_severity="warning",
      fixable_only=False, include_ignored=False, offset=0, limit=50): findings
      in file and line order, each with its ready `edits` when fixable.
    - show_findings(ids, context_lines=3, course?): each finding's file, line,
      context, fix, AI verdict and published page.
    - recheck(course?, checks?, network=True, fresh_links=False): checks
      again now (the only tool that may use the network).
    - describe_checks(): what each check looks for.

    Every tool is read-only. Answers that checked the files again say so
    (`rechecked`, `changes`). Problems (no usable course, a path outside it)
    are tool errors whose message says what to do.

    Args:
        watches (session.watch.Watches): The courses.

    Returns:
        FastMCP: The server, not yet running.
    """
    server = FastMCP("birdwatcher", instructions=INSTRUCTIONS, log_level="WARNING")
    default = watches.default_course()
    check_id = Literal[tuple(check.id for check in watches.checks)]
    severity = Literal[tuple(level.value for level in Severity)]
    course_param = Annotated[
        str | None,
        Field(
            description="The course folder (an absolute path); "
            + (f"default {default}." if default else "no default is set.")
        ),
    ]

    async def answer(tool, arguments, work):
        _log.info("MCP %s %s", tool, arguments)
        try:
            data = await anyio.to_thread.run_sync(work)
        except CourseError as error:
            raise ToolError(str(error)) from error
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        return CallToolResult(
            content=[TextContent(type="text", text=text)], structuredContent=data
        )

    @server.tool(annotations=READ)
    async def course_summary(course: course_param = None) -> CallToolResult:
        """What Birdwatcher finds in the course: open findings by severity and
        by check, how many have a fix ready, how many are ignored, the pages
        with the most to fix, checks that failed, the files and folders not
        checked at all (not_checked), and when it was checked."""

        def work():
            return _summary(*watches.get(course).current())

        return await answer("course_summary", {"course": course}, work)

    @server.tool(annotations=READ)
    async def list_findings(
        course: course_param = None,
        path: Annotated[
            str | None,
            Field(
                description="Only findings in this file or folder (relative or absolute)."
            ),
        ] = None,
        check: Annotated[
            check_id | None, Field(description="Only this check's.")
        ] = None,
        min_severity: Annotated[
            severity, Field(description="The least severe to list.")
        ] = Severity.WARNING.value,
        fixable_only: Annotated[
            bool, Field(description="Only findings with edits.")
        ] = False,
        include_ignored: Annotated[
            bool, Field(description="Also findings the instructor ignored.")
        ] = False,
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    ) -> CallToolResult:
        """Findings in file and line order: id, check, severity, path, line and
        message, and for a fixable one its `edits` (exact replacements, ready
        for an edit tool) and `fix_source`. Paged by offset and limit."""
        arguments = {
            "course": course,
            "path": path,
            "check": check,
            "min_severity": min_severity,
            "fixable_only": fixable_only,
            "include_ignored": include_ignored,
            "offset": offset,
            "limit": limit,
        }

        def work():
            snapshot, changes = watches.get(course).current()
            chosen = select(
                snapshot,
                path=path,
                check=check,
                min_severity=Severity(min_severity),
                fixable_only=fixable_only,
                include_ignored=include_ignored,
            )
            end = offset + limit
            data = {
                "course_dir": str(snapshot.course_dir),
                "total": len(chosen),
                "items": [_item(snapshot, item) for item in chosen[offset:end]],
                "next_offset": end if end < len(chosen) else None,
            }
            return _with_freshness(data, changes)

        return await answer("list_findings", arguments, work)

    @server.tool(annotations=READ)
    async def show_findings(
        ids: Annotated[
            list[str],
            Field(min_length=1, max_length=MAX_SHOWN, description="Finding ids."),
        ],
        context_lines: Annotated[
            int, Field(ge=0, le=MAX_CONTEXT, description="Lines around each.")
        ] = 3,
        course: course_param = None,
    ) -> CallToolResult:
        """Findings in full: the absolute file path, the line's text, numbered
        lines around it, the fix (edits, its raw form, where a fixed link
        leads), the AI's verdict on a spelling error, the ignore, and the
        published page's address. An unknown id gets an error of its own."""

        def work():
            snapshot, changes = watches.get(course).current()
            shown = []
            for key in ids:
                found = snapshot.find(key)
                shown.append(
                    {"id": key, "error": GONE}
                    if found is None
                    else _detail(detail(snapshot, found, context_lines))
                )
            data = {"course_dir": str(snapshot.course_dir), "findings": shown}
            return _with_freshness(data, changes)

        return await answer("show_findings", {"ids": ids, "course": course}, work)

    @server.tool(annotations=READ_ONLINE)
    async def recheck(
        course: course_param = None,
        checks: Annotated[
            list[check_id] | None, Field(description="Only these checks.")
        ] = None,
        network: Annotated[
            bool, Field(description="Ask web sites about links to other sites.")
        ] = True,
        fresh_links: Annotated[
            bool, Field(description="Ask every site again, not the day's answers.")
        ] = False,
    ) -> CallToolResult:
        """Check the course again now, even if nothing changed, asking web
        sites about links to other sites too; answers as course_summary,
        with what changed."""
        arguments = {"course": course, "checks": checks, "network": network}

        def work():
            watch = watches.get(course)
            only = None if checks is None else set(checks)
            return _summary(
                *watch.current(
                    recheck=True, network=network, fresh_links=fresh_links, only=only
                )
            )

        return await answer("recheck", arguments, work)

    @server.tool(annotations=READ)
    async def describe_checks() -> CallToolResult:
        """What each check looks for, and whether it uses the network."""

        def work():
            return {
                "checks": [
                    {
                        "id": check.id,
                        "title": check.title,
                        "description": check.description,
                        "network": check.network,
                    }
                    for check in watches.checks
                ]
            }

        return await answer("describe_checks", {}, work)

    return server


def _summary(snapshot, changes):
    summary = overview(snapshot)
    open_findings = [item for item in snapshot.findings if item.ignore is None]
    data = {
        "course_dir": str(snapshot.course_dir),
        "site_url": snapshot.site_url,
        "checked_at": _time(snapshot.checked_at),
        "network_checked_at": _time(snapshot.network_checked_at),
        "stale_network": snapshot.stale_network,
        "open": {level.value: summary.counts[level] for level in Severity},
        "fixable": sum(1 for item in open_findings if item.finding.fix is not None),
        "ignored": sum(1 for item in snapshot.findings if item.ignore is not None),
        "checks": [
            {
                "id": check.id,
                "title": check.title,
                **{level.value: check.counts[level] for level in Severity},
                "fixable": len(check.fixable),
            }
            for check in summary.checks
        ],
        "pages": [
            {"path": page.path, "errors": page.errors, "warnings": page.warnings}
            for page in summary.pages
        ],
        "failed_checks": [
            {"id": id_, "error": error} for id_, error in snapshot.failed
        ],
        "not_checked": [
            {"path": ignore.path, "reason": ignore.reason}
            for ignore in snapshot.path_ignores
        ],
    }
    return _with_freshness(data, changes)


def _with_freshness(data, changes):
    """The answer, saying whether this call checked again and what changed."""
    data["rechecked"] = changes is not None
    if changes is not None:
        data["changes"] = {
            "resolved": len(changes.resolved),
            "new": len(changes.new),
            "resolved_ids": [item.key for item in changes.resolved],
            "new_items": [_brief(item) for item in changes.new[:CHANGES_LISTED]],
        }
    return data


def _brief(item):
    finding = item.finding
    return {
        "id": item.key,
        "check": finding.check,
        "severity": finding.severity.value,
        "path": finding.path,
        "line": finding.line,
        "message": finding.message,
    }


def _item(snapshot, item):
    data = _brief(item)
    if item.finding.fix is not None:
        edits = detail(snapshot, item, context_lines=0).edits
        if edits:
            data["edits"] = _edits(edits)
            data["fix_source"] = item.fix_source
    if item.ignore is not None:
        data["ignored_reason"] = item.ignore.reason
    return data


def _edits(edits):
    return [{"old": edit.old, "new": edit.new} for edit in edits]


def _detail(shown):
    item = shown.watched
    finding = item.finding
    data = _brief(item) | {
        "file": str(shown.file),
        "line_text": shown.line_text,
        "context": "\n".join(f"{number}\t{text}" for number, text in shown.context),
        "span": list(shown.span) if shown.span else None,
        "page_url": shown.page_url,
        "fix": None,
        "verdict": None,
        "ignored": None,
    }
    fix = finding.fix
    if fix is not None:
        where = fix.destination
        data["fix"] = {
            "source": item.fix_source,
            "edits": _edits(shown.edits) if shown.edits else None,
            "line": fix.line,
            "before": fix.before,
            "after": fix.after,
            "also": [
                {"line": edit.line, "before": edit.before, "after": edit.after}
                for edit in fix.also
            ],
            "destination": None
            if where is None
            else {"path": where.path, "line": where.line, "url": where.url},
        }
    if item.verdict is not None:
        verdict = item.verdict
        data["verdict"] = {
            "kind": verdict.kind,
            "correction": verdict.correction,
            "reason": verdict.reason,
            "model": verdict.model,
        }
    if item.ignore is not None:
        data["ignored"] = {
            "reason": item.ignore.reason,
            "ignored_at": _time(item.ignore.ignored_at),
        }
    return data


def _time(moment):
    return None if moment is None else moment.isoformat()


def serve_mcp(config_path, course_dir=None):
    """
    Serve the MCP server over standard input and output until the client
    disconnects. Nothing else may write to standard output (it carries the
    protocol): Python's warnings and errors go to standard error.

    Args:
        config_path (Path): Birdwatcher's settings (see session.watch.Watches).
        course_dir (Path | None): The course meant when a tool names none;
            None means the working folder when it is a course, else the
            saved course.
    """
    # A handler on the root logger first, so the SDK adds none of its own (it
    # would repeat every Birdwatcher line); only warnings and errors show.
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(logging.WARNING)
    logging.getLogger().addHandler(handler)
    watches = Watches(config_path, course_dir=course_dir, cwd=Path.cwd())
    build_server(watches).run(transport="stdio")
