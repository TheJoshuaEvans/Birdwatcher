# Working on Birdwatcher

Rules for anyone changing this repository, people and coding agents alike. The README explains what Birdwatcher does and how to use it.

## Layout and layers

```
birdwatcher/
  __init__.py, __main__.py   entry points (`birdwatcher`, `python -m birdwatcher`)
  cli.py                     arguments -> the web app, or `check`
  core/                      findings, the check interface, running checks,
                             the course folder, settings, the activity log
                             and its events (activity.py)
  checks/                    one module per check, and the ALL_CHECKS registry
  session/                   the application without a user interface:
                             CourseSession (course.py), the views of its
                             findings (view.py, rows.py, pages.py),
                             AI settings (ai.py), AppState (app.py), a course
                             watched read-only (watch.py)
  ui/                        console output for `check`, desktop integrations
    web/                     the Django app: site.py (settings in code),
                             server.py, launch.py, terminal.py, one views
                             module per area, templates/web/, static/web/
    mcp/                     the MCP server (server.py), read-only
```

Dependencies point inward: `core <- checks <- session <- ui <- cli`.

- `core` imports nothing else from Birdwatcher and no UI library (no Rich, no Django).
- `checks` imports `core` and `checks` only.
- `session` imports `core`, `checks` and `session`, and no UI library (Rich, Django, MCP). Anything the app does (checking in the background, fixing, ignoring, asking the AI, choosing a course) lives here, so a view only calls it and shows the result.
- `ui` imports anything but `cli`.
- Imports are absolute: `from birdwatcher.core.run import run_checks`.

`birdwatcher/architecture_test.py` enforces these rules. If it fails, move the code to the right layer; never loosen the test to fit.

## Test-first

1. Stub the new function or class with its full docstring (Google style: Args, Returns, Raises).
2. Write contract tests next to the module, named `<module>_test.py`, and see each new test fail for the right reason (not an import error).
3. Implement until the tests pass.

Tests lock in inputs, outputs and side effects, never internals. Anything the user's desktop does (opening an editor, the folder picker, the browser, the network, the keyring) is passed in as a function, so tests use fakes. Never weaken or delete a test just to make it pass.

- Session tests use the fakes in `session/course_test.py` (`Checks`, with a gate for slow runs; `FakeChat`, `GatedChat`) and `session/app_test.py` (`FakeDemo`, `FakeEditor`, `make_state`).
- Web tests drive the views with Django's test client on a fresh `AppState`: `views_test.web(tmp_path, **make_state_options)` returns the client, the state and its desktop fakes. Requests name `127.0.0.1` as their host.
- `core/activity_test.collecting()` collects the activity events a block of code produces, for tests of what an action records.

## Common changes

- **A new check:** a module in `checks/` with a `CHECK` id and a function returning a list of `core.findings.Finding`; an entry in `checks.ALL_CHECKS`; a line in the README's checklist. It leaves ignored files and folders unread: find pages with `checks.pages.site_pages(..., skip=context.skips)`, or test each path with `context.skips` (a tool run on the folder gets `context.skipped` to exclude). `checks/skipping_test.py` holds every registered check to this, so give the new check something to find in its fixture. Checks run again after every fix, undo and ignore, so the costly ones keep results between runs, keyed by a file's content and everything else the result depends on (`spelling.check_spelling` per file, `pages.page_links` per text): when you make a result depend on something new, put it in the key, with a test that fails without it.
- **A fixable check:** give the finding a `core.findings.Fix`, a one-line replacement (line, exact text before, text after). Only offer a fix that is right whenever it applies; anything needing judgement stays a message. A fix to a link also names its `Destination`, so the app can show where the link now leads. The session applies, records, undoes and clears fixes; checks never write files.
- **A new page or action in the web app:** the behaviour in `session/` (with its tests), then a view in the `ui/web` module for its area, its URL in `ui/web/urls.py`, its template in `templates/web/` (fragments start with `_`), and its styles in `static/web/app.css`. A link in the rail goes in `templates/web/base.html`, with a key in `app.js`'s `VIEW_KEYS`.
- **A new setting:** a field on `core.config.Config`, read and written by `load_config` and `save_config`; settings the code no longer knows are left out when loading.
- **Anything the app does** (an action's effect, a file written, a request sent) gets a line in the activity log: `_log = logging.getLogger(__name__)` in the module, `_log.info(...)` at the point it happens, `_log.debug(...)` for bulky detail such as a prompt. Never log an API key or what is typed into a form; see `core/log.py`. When it touches the user's files, the network or the AI, mark it as an activity event too, so the terminal and the Activity page show it: `_log.info("fixed %s", where, extra=activity(FIX))`, with `details=` for what the Activity page can open (a prompt, an answer). Warnings and errors are events without marking.

## The web app

- **Django is configured in code** (`ui/web/site.py`): no database, a new secret key each launch, requests only for `127.0.0.1` and `localhost` (which keeps other sites' pages out through DNS tricks), a CSRF token on every POST. `site.django_settings(dev)` holds both modes; tests check that the shipped one has no debug mode.
- **htmx, no build step.** htmx and Mermaid are vendored in `static/web/` (with Mermaid's licence beside it), so the app works offline. An action answers with out-of-band notices and an `HX-Trigger` event (`findings-changed` or `status-changed`); the parts of the page that depend on it listen for the event and fetch themselves again. The status strip polls only while a check or an AI question runs.
- **Files moves like an IDE.** A click in the open course's tree fetches only the reader (`/files/reader/`) and swaps it in (`app.js`, `showInReader`); the tree stays, its current item is marked and the way to it unfolded, and the address follows with `pushState` (Back, Forward and reload work). The reader and the tree fetch themselves again for the file the reader shows (`htmx:configRequest` adds `page=`), so their own addresses carry no page. The reader part builds no tree: keep it that way, it is what a click waits for.
- **Course text is never trusted.** Templates escape everything by default; never mark course text `|safe`. Course pages shown as HTML (Files) are rendered by `ui/web/render.py` and cleaned by nh3, and other files are shown as escaped source (`render.render_source`), never as HTML; which drops `id` attributes (they could clobber the page's own elements); headings get kramdown's ids from `checks.anchors.heading_id`.
- **API keys are never rendered**, not even masked; tests read the raw HTML for them.
- **Developer mode** (`uv run birdwatcher --dev`) restarts the server when Python changes and reloads open pages when a template or static file does. Without it, WhiteNoise indexes the static files when the server starts: restart after editing CSS or JavaScript.

Traps, as measured:

- A context processor must not take notices: a fragment would swallow notices meant for the page. Views that show notices take them (`context.take_notices()`).
- `scrollIntoView` scrolls every scrolling ancestor, the window included; scroll the pane itself (`centerIn` in `app.js`).
- Class names are global: before adding one, search `app.css` and the templates for it (`.note`, `.count`, `.where` and `.empty` already have rules), or scope the new rule under its page's class.
- Grid columns that hold long text need `minmax(0, 1fr)`, or they grow past the window.
- On Windows a second server can bind a port already in use when `SO_REUSEADDR` is set: the server leaves it off there (`server._ThreadingServer`).
- tkinter's folder picker needs a main thread, which a request's thread is not: it runs in its own process (`ui/pick_folder.py`).

## The MCP server

`birdwatcher mcp` serves Birdwatcher's findings to a coding agent over standard input and output (`ui/mcp/server.py`, on `session/watch.py`).

- **Read-only by construction.** The agent makes every edit; the server never writes a course or Birdwatcher's records (ignores, verdicts and the fix log are read, never written). `session/watch_test.py` checks that `watch.py` imports no function that writes; keep it that way, and keep every tool's `readOnlyHint`.
- **Answers follow the files.** `CourseWatch.current()` re-runs the offline checks when the course's fingerprint changed and says what changed; the network check runs only from `recheck`. Findings are keyed without their line (`stable_keys`), so an agent's ids survive its own edits.
- **Fixes go out as exact-search edits** (`core.fixes.edit_strings`): each `old` occurs once in the file, ready for an agent's edit tool.
- **Standard output carries the protocol.** Nothing may print there: no `print`, no console, and subprocesses get `stdin=subprocess.DEVNULL` and captured output. Warnings go to standard error, and the server writes its own `birdwatcher-mcp.log`, so it never holds the web app's log open.
- **A new tool:** the behaviour in `session/watch.py` (with its tests), the tool in `build_server` as an `async` function that does its work through `answer()` (on a worker thread; a check takes seconds), with `READ` annotations, enum types for fixed choices, and a description an agent can act on. Test it through the SDK's in-memory client (`ui/mcp/server_test.py`).
- Answers are compact JSON text with the same data as structured content: agents pay for every character.

## Style

- Ruff, configured in `pyproject.toml`, mirrors the course's style checklist. Run `uv run ruff check` and `uv run ruff format` before committing. Add a `noqa` only for a rule Ruff reports, with the reason.
- **The look is a clean, calm tool**, light or dark to match the system unless the setup page says otherwise. All colours are CSS variables in `app.css`, set for both themes.
- **One colour per tone**, everywhere: red error, amber warning, blue info, green fixed, grey ignored. A block or a page takes the tone of its worst finding. The activity feed's kinds follow the same families (`terminal.LOOKS` and the `.k-*` rules agree).
- Severity is always shown as a word, never by colour alone.
- Docstrings describe the contract in present tense. Inline comments only explain something surprising.

## Commits

Commit messages describe what changed and why. Commits written with an AI assistant end with its attribution trailer, for example:

```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```
