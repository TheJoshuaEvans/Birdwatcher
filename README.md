# Birdwatcher

Watches Brian Bird's course materials at Lane Community College (CS 212, AI Programming 1, and his other courses) for consistency problems and blind spots.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)

![Birdwatcher's Home page: the open course's errors, warnings and info as a coloured bar, the pages with the most to fix, and cards for the other courses](docs/home.png)

## Quick start

1. Install [uv](https://docs.astral.sh/uv/) if you don't have it (it brings its own Python):
   - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
   - macOS or Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
2. Run Birdwatcher (the first run takes a minute to download it):

   ```powershell
   uvx --from git+https://github.com/TheJoshuaEvans/Birdwatcher@v1.0.0 birdwatcher
   ```

3. It opens in your browser. Press **Try the demo**: it downloads the CS 212 course materials (about 34 MB) and checks them.
4. Things to try:
   - **Home** shows what was found. Press **Open in Files** to see the course's pages with notes beside the lines that need a look.
   - Step from note to note with the arrow buttons at the bottom right (or `n` and `p`).
   - Press **Fix** on a spelling note, then **Undo**. Press **Ignore** on another.
   - Use the chips in the top bar, and **More filters**, to show or hide kinds of findings.
5. Press **Ctrl+C** in the terminal to stop it.

Nothing needs an account or a key; only **Ask AI** does (see [AI model](#ai-model)). The demo is a copy, so fixes there change nothing real.

## What it does

Birdwatcher runs static checks over a local clone of one of Brian Bird's course repositories, such as [lcc-cit/CS212-CourseMaterials](https://github.com/lcc-cit/CS212-CourseMaterials), and shows what it finds in a web app in your browser: the course's files as readers see them, with notes beside the lines that need a look, and every course on your list at a glance. Step through the notes one at a time, apply a suggested fix or set a finding aside, or open the exact file and line in your editor; Birdwatcher checks again to confirm the change.

A course's site is published by GitHub Pages either from its `docs/` folder (CS 212, CIS 195, CS 112) or from the repository's top folder (CS 133JS, CS 233JS, CS 246, CS 297); Birdwatcher checks `docs/` when there is one, and the whole repository otherwise, leaving out what Jekyll leaves out (`node_modules/`, `vendor/`, folders starting with `_` or `.`) and saved copies of other sites' pages (a page saved with its `Page_files/` or `Page.fld/` folder).

Some of the courses already check that their links resolve, using [lychee](https://lychee.cli.rs/) in GitHub Actions. Birdwatcher checks links too, inside the site and out, in every course, and looks for what a link checker can't see: links to sections that don't exist, files left over from renumbering, accessibility problems, spelling, and code that breaks the course's own style rules.

**Status:** version [`v1.0.0`](https://github.com/TheJoshuaEvans/Birdwatcher/releases/tag/v1.0.0) is the CS 212 term project: all ten checks below, with fixing, ignoring, filtering and a demo mode, an AI model that judges the spelling errors the dictionary cannot settle (see [Asking the AI](#asking-the-ai)), the web app, and a read-only MCP server for AI assistants (see [Using Birdwatcher from an AI assistant](#using-birdwatcher-from-an-ai-assistant)). Earlier versions ran in the terminal: [`v0.1.0`](https://github.com/TheJoshuaEvans/Birdwatcher/releases/tag/v0.1.0) is the Lab 6 submission, and [`v0.2.1`](https://github.com/TheJoshuaEvans/Birdwatcher/releases/tag/v0.2.1) the Lab 7 production version, with the changes from its code review.

## Running Birdwatcher

With [uv](https://docs.astral.sh/uv/) installed, one command runs Birdwatcher straight from this repository, with nothing to download or install by hand:

```powershell
uvx --from git+https://github.com/TheJoshuaEvans/Birdwatcher birdwatcher
```

Birdwatcher starts on your computer, prints its address (`http://127.0.0.1:8212/`) and opens it in your browser. Only this computer can reach it. The terminal it runs in shows what Birdwatcher does as it does it (see [Activity](#activity)); **Ctrl+C** in that terminal stops it. Running it again while it runs opens the one already running.

Add `@` and a tag, branch or commit to run that version instead of the latest, for example `...Birdwatcher@v1.0.0` (the term project), `...Birdwatcher@v0.2.1` (Lab 7) or `...Birdwatcher@main`. Anything after `birdwatcher` is passed on, so `... birdwatcher check --list-checks` works too. To keep it installed as a `birdwatcher` command, use `uv tool install git+https://github.com/TheJoshuaEvans/Birdwatcher`.

## Usage

```powershell
uv run birdwatcher                    # start the web app and open it in the browser
uv run birdwatcher --no-browser       # ... and only print its address
uv run birdwatcher --port 8300        # ... on another port (a free one is used when it is taken)
uv run birdwatcher check              # check once and print a summary
uv run birdwatcher check --verbose    # ... with progress and every finding
uv run birdwatcher check --course-dir C:\path\to\CS212-CourseMaterials
uv run birdwatcher check --list-checks
uv run birdwatcher mcp                # serve an AI assistant (see Using Birdwatcher from an AI assistant)
```

The rail on the left of every page leads to the views: **Home** (`h`) and **Files** (`f`) at the top, **Activity** (`t`) and **Setup** (`s`) at the bottom. The bar along the top names the course (with DEMO for the demo), shows a check or an AI question while it runs, with its progress and a **Stop** button (`x`), and has **Check again** (`r`) and **Ask sites afresh**, which checks again asking every web site anew instead of reusing the day's answers. Findings appear as each check finishes, so the quick checks show at once while a slow one is still running; when checking again, each check's previous findings stay until its new results arrive. Light and dark follow your system unless the setup page says otherwise.

### Setup

The first time Birdwatcher opens, it asks for the folder of your local clone of a course repository (the folder that holds its pages, in `docs/` or at the top) and remembers it. Type or paste the path into **New course folder**, or press **Browse…** to pick it in your system's folder picker, then **Save** beside it: Birdwatcher adds the course, opens it, and stays on the setup page. To add several courses at once, choose the folder they sit in: Birdwatcher finds each course in it (each folder that is the top of a repository with Markdown pages), adds them all and opens the first. The **Course** tab lists your **Added courses**, so switching between them is one click (**Remove** takes one off the list; its folder stays as it is), and chooses the editor that opens files (see [Editors](#editors)) and the theme, each saved as soon as you choose it. The **AI model** tab chooses the model Birdwatcher asks (see [AI model](#ai-model)). `birdwatcher check` uses the same folder unless `--course-dir` names another.

**Try the demo** looks around without a clone of your own: Birdwatcher downloads the CS 212 course materials (about 34 MB) into its cache folder, with the course's word list, and opens them with DEMO in the title. The demo is a fixed snapshot of the course (one commit, from November 2026), so it keeps its findings however the real course improves. It is saved like any course, with everything else on the setup page (the AI model included), and appears in the recent courses as DEMO. It is not a git clone, so fixes made in it go no further: it is for trying Birdwatcher out, and your own clone is for real edits. Later demos open the downloaded copy at once, and **Refresh the demo** downloads a clean copy again (after trying out fixes in it, say).

Under **Your data**, **Delete the log** deletes the activity log, and **Reset settings…** forgets what Birdwatcher keeps (all but its activity log; see [What Birdwatcher keeps](#what-birdwatcher-keeps)), after asking, and starts again as on a first run; course folders are not touched.

### Home

Every course on the list at a glance. The open course comes first: its errors, warnings and info, how many findings have a fix ready, and the five pages with the most to fix, each opening in Files; **Open in Files** (`f`) starts at the course's first note, in the tree's order: where stepping through the notes begins. Below it, a card for each other course shows its own counts (or that it is still being checked); choosing one opens that course.

### Files

The course as its readers see it. Pick a file from the tree on the left (the box above it finds a file by name; each shows how many findings it has). The tree holds the site's Markdown pages, by name, and every other file with findings (code, HTML, styles, notebooks), by its full name in a quieter colour; a folder's name opens the folder (its triangle folds it), with its findings about itself (a renumbering leftover, say), which also show as a count on its line. A page is shown as the published site shows it: headings, tables of contents for a `[TOC]` line, footnotes linked both ways, and Mermaid diagrams. Every block with a finding is coloured by its worst one, with its notes in the margin beside it: each note has the buttons for what can be done with it (**Fix**, **Undo**, **Clear**, **Ignore**, **Stop ignoring**, **Add word**, **Ask AI**, **Open**). Other text files are shown as source, every line with its number, with their notes beside them the same way; a notebook, a picture or a file too long to read in the page shows its notes only. Notes about a whole file sit above it, across the page. A page's links to the course's other pages open them here, at the section they name; links to its other files open the files, and links to other sites are marked as such. **Open in editor ↗** (`e`) opens the file at its top (a folder in your file browser). Drag the tree's edge to make it wider or narrower (a double-click restores it). The other courses on your list are in the tree too, below the open one, checked in the background; a page of another course opens that course.

The **chips** in the top bar show or hide errors, warnings and info (each with how many; Birdwatcher remembers the choice, and starts with errors and warnings) and fixed and ignored findings, in every file. **More filters** opens a row with a chip per check, counting its findings at the severities shown, to show or hide each check's findings, with **Select all** and **Deselect all**; the pill says how many checks are hidden, and Birdwatcher remembers them too. A minimap beside the page marks where its notes are and is the page's scrollbar (click or drag it), and the arrow buttons, or `n` and `p`, step from note to note, outlining the one you are on (clicking a note makes it that one); past the last note they go on to the next file with notes, in the tree's order and as the chips filter them, and before the first to the previous one's last note, stopping at the ends of the course. Together they work through every finding in the course, one at a time. **View on site** (`w`) opens the page on the published site. When the page has spelling errors the AI has not judged yet, **Ask AI about N spelling errors** asks about them all at once, after showing what it would take.

### Fixing

When a check knows the fix, the finding shows it as a before and after. Fixing edits the lines shown and nothing else (usually one; moving a language label onto its code block changes two, all or nothing), then checks again. Fixed findings stay on their page, marked FIXED with the change (the **Fixed** chip shows them), so you can confirm each fix in your editor or on the site and undo it if it is wrong; **Open** on a fixed note opens the fixed line. Birdwatcher remembers fixed findings per course folder, in `fixes.json` next to its settings, until you clear them. Birdwatcher never commits; `git diff` shows every change it made.

### Ignoring

Any finding can be ignored, with an optional reason ("kept for last term's students"). Ignored findings leave their page (the **Ignored** chip shows them again, with their reasons) and can be brought back. Ignores are remembered per course folder in `ignored.json` next to the settings. An ignore matches a finding by its check, file, message and the text of its line rather than the line's number, so it still applies after lines are added or removed above it. When the same finding is in a file more than once, **Ignore** sets aside just that one, and **Ignore all** sets aside every one in the file, along with any more that turn up later.

A whole file or folder can be ignored too: **Ignore file…** or **Ignore folder…** in its header, with an optional reason ("jQuery 3.2.1, not ours"). This is for code that is not the course's own, such as a library copied in to run a page, or a stylesheet another tool wrote. Birdwatcher stops reading it altogether: nothing in it is reported, here or to an AI assistant, and checking gets faster (ignoring the Ace editor's 175 files in CIS 195 takes away about 7,000 findings and two thirds of the checking time). Links to it still count as working. Ignored files and folders leave the tree; the **Ignored** chip shows them again, and an ignored one's page says why, with **Stop ignoring**, which checks it again. They are remembered per course folder in `ignored-paths.json` next to the settings.

### Asking the AI

**You decide when the AI model is used.** Birdwatcher never sends anything to a model on its own: checking a course, opening a finding and fixing all work without one. A model is asked only when you press **Ask AI**.

The spelling check knows its dictionaries, not your course: it flags names, terms and code words. When it has exactly one suggestion (a warning) or the word is British (info), it offers the fix itself. The rest are **errors**: words with several suggestions or none, which only judgement can settle. The AI is asked about those errors only, never about a finding that already has a fix. Asking sends the flagged word, with the line it is on, to the model chosen on the **AI model** tab, which answers with a verdict:

- **typo**, with the correction. In prose, the correction becomes the finding's fix, shown as a before and after like any other (**AI fix**): Fix applies it, and Undo takes it back. In code, or inside a longer name, the fix corrects that one spot (`myFunciton` becomes `myFunction`), so check that the rest of the code uses the same name.
- **keep**: the word is spelled as meant (a name, a technical term, a word from code), and **Add to dictionary** adds it to the course's `cspell.json`.

Each verdict shows its reason and the model that gave it. A verdict belongs to a word in its line, not to the word: the same misspelling can mean different things in different places, so each line gets its own verdict, and editing a line clears its verdict (ask again about the new wording). For a whole page, **Ask AI about N spelling errors** first shows what asking will cost: how many errors (each is asked about, even when the same line appears in several places), in how many requests (40 each), and roughly how many tokens. Models that think before they answer use several times more; the notice afterwards gives the real count. Only errors without a verdict are asked about, so asking twice never pays twice. Verdicts are remembered per course folder, in `spelling-verdicts.json` next to the settings; asking about a single finding again gives a second opinion.

While the model is asked, the top bar says so: the model, the request being waited for ("request 2 of 3") and a running clock. A request can take a minute or more with a thinking model. **Stop** (`x`) stops asking after the request already sent. When a model fails on its own (it answers without text, the provider has an error, or it takes too long), that request is sent once more, since a router may pick another model; failing again, it is skipped and asking carries on. A refused key, a rate limit or an unreachable provider stops asking. Afterwards the group's summary keeps the outcome: verdicts on how many words, the tokens and time, anything skipped or stopped, and how many words still have no verdict.

The default model, `openrouter/free`, sends each request to whichever free model is available, often a small one, so verdicts can differ between requests and between runs. The **AI model** tab and the cost question say so; for steadier verdicts, choose a model with **Pick…**.

### Editors

Files open in the editor chosen on the setup page:

- **VS Code** opens at the exact line. It needs its `code` command on the PATH: the Windows installer adds it; on a Mac, run VS Code's command **Shell Command: Install 'code' command in PATH** once.
- **Typora** opens the file at the top, and Birdwatcher says which line to look at. It is found wherever its installer or the Microsoft Store put it (and in `/Applications` on a Mac).
- **The file's default app** opens it with whatever your system uses for that file type.

### AI model

The setup page's **AI model** tab chooses the chat completion API that Birdwatcher's AI features use. Every provider is reached with the `openai` Python SDK, as in the CS 212 notes on calling a chat completion API, so any model a provider offers works:

| Provider | Key | Notes |
|---|---|---|
| **OpenRouter** (the default) | `OPENROUTER_API_KEY` | One key for models from every company. The default model, `openrouter/free`, routes to whichever free model is available. |
| **Gemini** | `GEMINI_API_KEY` | Google's models, through Google's OpenAI-compatible address. |
| **OpenAI** | `OPENAI_API_KEY` | OpenAI's own models. |
| **Local** | none | Ollama on this computer (`http://localhost:11434/v1`). |
| **Custom URL** | optional | Any other address that speaks OpenAI's format, such as LM Studio (`http://localhost:1234/v1`). |

The key comes from one of three places, in this order:

1. **Save key**, which keeps it in your system's keyring (Credential Manager on Windows, Keychain on a Mac), never in Birdwatcher's settings file; **Forget the saved key** removes it.
2. The provider's environment variable, set as the course notes describe.
3. A `.env` file in the folder you start Birdwatcher from, as the course notes use one: a line such as `OPENROUTER_API_KEY=...`. Birdwatcher reads it again whenever it needs the key, so an edit takes effect without a restart. Keep `.env` files out of git.

The tab says which one is in use, without showing the key.

**Pick…** lists the provider's models to choose from, with a filter (type `free`, `claude`, `gemma`...) and, on OpenRouter, each model's price per million tokens and context length. **Try it** sends messages to the chosen model, saved or not, keeping the conversation, and shows each answer with the model that wrote it (a router names the model it chose), the tokens it read and wrote, and how long it took. **Clear** starts a new conversation. Changes on the tab are saved with **Save**, like the rest of the setup page.

### Activity

The terminal Birdwatcher runs in shows what it does, a line at a time: its time, a symbol and the kind of thing, and what happened.

```
  20:03:18  ● check    checking C:\...\CS212-CourseMaterials
  20:03:31  ● check    checked C:\...\CS212-CourseMaterials: 383 findings
  20:04:01  ✎ fix      fixed docs/LectureNotes/CS212-MidtermStudyGuide.md line 205: ...
  20:05:20  ✦ ai       request to OpenRouter, model openrouter/free at https://openrouter.ai/api/v1: 1 messages
  20:05:25  ✦ ai       answer from recursive/flint-v1.1:free in 4.6 s: 6 tokens read, 172 written
```

It covers whatever touches your files, the network or the AI: checking (its start and its result), fixes, undos, ignores, words added, AI questions and answers, downloads, keys saved or forgotten (never the key), files and pages opened, settings saved, and every warning and error. The **Activity** page shows the same events for this run, newest first and updating as they happen, with a chip per kind to show or hide it; an event with more to it (the prompt sent to the AI, its answer, an error's traceback) opens to show it.

## Using Birdwatcher from an AI assistant

Birdwatcher can also answer a coding agent, such as Claude Code or GitHub Copilot in VS Code, through the [Model Context Protocol](https://modelcontextprotocol.io/) (MCP). Ask your assistant what Birdwatcher finds in a page, and it gets the same deterministic findings as the web app, with each suggested fix ready for its own edit tool.

**Birdwatcher stays read-only here.** It never edits a file, never ignores a finding and never asks its own AI: your assistant makes the edits, Birdwatcher checks again to confirm them, and you review everything in `git diff` before you commit, as always. Findings you ignored in the web app stay out of the assistant's way.

**Claude Code**, once, for every project:

```powershell
claude mcp add --scope user birdwatcher -- uvx --from git+https://github.com/TheJoshuaEvans/Birdwatcher birdwatcher mcp
```

**VS Code** (1.143 or later, with Copilot): a `.mcp.json` file in the folder you open:

```json
{
  "mcpServers": {
    "birdwatcher": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/TheJoshuaEvans/Birdwatcher", "birdwatcher", "mcp"]
    }
  }
}
```

The course is the folder your assistant works in, when that is a course; otherwise the course saved in Birdwatcher, or the one `birdwatcher mcp --course-dir DIR` names. Any tool can also name a course folder.

| Tool | Gives the assistant |
|---|---|
| `course_summary` | Open findings by severity and by check, how many have a fix ready, how many are ignored, the pages with the most to fix, and the files and folders not checked |
| `list_findings` | Findings in file and line order, by file or folder, check or severity, each fixable one with its exact edits |
| `show_findings` | One or more findings in full: the file, the line and the lines around it, the fix, the AI's verdict on a spelling error, the published page |
| `recheck` | A new check, including the links to other sites (the only tool that uses the network) |
| `describe_checks` | What each check looks for |

Every answer checks the course again first when its files changed (in a second or two), and says which findings an edit resolved. A fix that comes from an AI verdict is marked as such, so your assistant can say so. The MCP server writes its own activity log, `birdwatcher-mcp.log`, next to the settings.

## How it works

### The course folder

Birdwatcher reads the course from a local clone, so it sees edits before they are committed: fix a problem, check again, and the finding is gone. The chosen folder is saved in `config.json` in your user config folder (on Windows, under `%LOCALAPPDATA%\birdwatcher`).

Pages sometimes link to their own sections with the published site's full address (`https://lcc-cit.github.io/...`). Birdwatcher works out that address from the clone's `origin` remote on GitHub, reading the git config directly, so git itself is not needed. Submodule checkouts work too, and the demo's copy (which has no git folder) names its repository in a small `.birdwatcher-repo` file.

### What Birdwatcher keeps

Everything Birdwatcher keeps is in its own folders, never in a course (except the words you add to a course's `cspell.json`):

| What | Where |
|---|---|
| Settings: the course folder, the courses on the list, editor, theme, shown severities, hidden checks, AI provider and model | `config.json` in your user config folder (on Windows, `%LOCALAPPDATA%\birdwatcher`) |
| API keys saved with **Save key**, one per provider | The system keyring, under the service name `birdwatcher` |
| Fixed findings, per course folder | `fixes.json`, next to the settings |
| Ignored findings and their reasons, per course folder | `ignored.json`, next to the settings |
| Ignored files and folders and their reasons, per course folder | `ignored-paths.json`, next to the settings |
| Answers from web sites, for a day (failures for an hour) | `links.json`, next to the settings |
| The AI's spelling verdicts, per course folder | `spelling-verdicts.json`, next to the settings |
| The activity log (see below) | `birdwatcher.log`, next to the settings, with up to two older copies (`.1`, `.2`) |
| The MCP server's activity log | `birdwatcher-mcp.log`, next to the settings, likewise |
| The downloaded demo course | `demo/` in your user cache folder (on Windows, `%LOCALAPPDATA%\birdwatcher\Cache`) |

**Reset settings…** on the setup page deletes all of these except the activity log. API keys in environment variables are yours, and stay.

### Activity log

Birdwatcher writes what it does to `birdwatcher.log`, one event per line with the time to the millisecond, so a session can be followed afterwards (when something looks wrong, the log says what happened): its start (version, Python, system), every action taken in the web app, each check (its time and how many findings), every fix, undo, ignore and added word, every setting saved, and any crash with its traceback. Requests to the AI model are logged in full: the model, the prompt, the answer, the time taken and the tokens used, or the error. The terminal and the Activity page show a selection of the same events.

API keys are never logged: a saved key is logged only as "a key was saved", what is typed into forms is not logged (only which action was taken), and other libraries' logs, which can carry request headers, are left out. The log can hold course text (the lines sent to the model); it stays on your computer.

When the log reaches about 1 MB it is renamed `birdwatcher.log.1` and a new one begins, so it never grows past about 3 MB. The setup page shows where it is and how large; **Delete the log** deletes it and its copies. `birdwatcher check` writes to the same log.

### Findings

Checks produce findings as plain data: the check, the severity, the file and line, a message, and a fix when the check knows one. The web app and `birdwatcher check` are two views of the same findings. The web app is built with [Django](https://www.djangoproject.com/) and [htmx](https://htmx.org/), and serves only this computer: it answers only to `127.0.0.1` and `localhost`, and every change it makes is posted with a CSRF token. Course pages are shown through the [nh3](https://github.com/messense/nh3) HTML sanitizer. `birdwatcher check` prints with [Rich](https://rich.readthedocs.io/); in `birdwatcher check --verbose`, each file and line number is a `vscode://` link that opens it in VS Code.

## Checks

- [x] **Broken section links:** links to a `#section` that doesn't exist on the target page. Section ids follow the site generator's rules, which turn "Architect & Planner" into `architect--planner`; tables of contents generated by other tools often expect `architect-planner`. Fixable when a section with a close id exists.
- [x] **Renumbering leftovers:** files named for a different lab or group than the folder they are in (warnings), and lab folders that share a number (info). Opening a folder finding shows it in your file browser.
- [x] **Stray language labels:** a line reading only "Python" (or "Bash", "PowerShell"...) directly above a code block, left over from pasting code out of an editor or a chat assistant. Fixable: the label moves onto the code block's opening fence (```` ``` ```` becomes ```` ```python ````), so the block gets syntax highlighting; when the fence already names a language, the label is just removed.
- [x] **Skipped heading levels:** a heading more than one level below the previous one, which breaks navigation for screen-reader users. Markdown headings are fixable (moved up to one level below the previous heading).
- [x] **Images without alt text:** images that screen readers cannot describe. An HTML `alt=""` (a decorative image) is fine.
- [x] **Incomplete front matter:** published pages missing a `title`, `description` or `author` (README files are skipped; the site doesn't publish them). Only for a site set up for Jekyll pages (with a `_config.yml`).
- [x] **Dead links:** links and images, in Markdown and HTML pages, that lead to nothing on the published site: missing pages and files (with a "did you mean" when a file has a close name), paths outside the published site, and paths whose letter case only works on Windows and macOS, because the site's server tells `Images/` and `images/` apart (fixable: the path is spelled as the file is).
- [x] **Spelling:** words in the pages (prose and code) and the course's code files (`.py`, `.js`, `.css`) that are not in the dictionary, leaving out minified code (`.min.js`, or any line over 1,000 characters) and whatever the course's `cspell.json` lists in `ignorePaths` (such as a library the course ships), with identifiers split into their words as VS Code's Code Spell Checker does (`maxLength` and `max_length` are checked as "max" and "length"); links, HTML, file names and words with letters outside English are left out. A word with one obvious correction (a known typo, or the only word one letter away) is a warning, with a fix that corrects that one spot, in prose or in code (inside a name only the misspelled part changes, in its own case: `myFunciton` becomes `myFunction`; renaming one use of a name can break code that uses it elsewhere, so check the rest). When the same misspelling is in a file more than once, each note says where else, with **Fix all** to fix every one in the file at once; a word with none or several is an error; a British spelling is info, fixable to the American one. Code and software words (Python, JavaScript, HTML, CSS, data science, companies' names) are built in, from the MIT-licensed dictionaries Code Spell Checker itself uses, plus two lists of Birdwatcher's own: rare words and jargon, and the names (people, places, products, sites) the courses use (see `birdwatcher/checks/words/`). A list entry may be a compound, a CamelCase word or words joined by hyphens (`FileZilla`, `Berners-Lee`), which quiets its parts only where they appear together: "Zilla" on its own is still checked. A course's own words (people's names, its terms and variable names) live in its `cspell.json`, the file Code Spell Checker reads too; **Add to dictionary** adds a word to it.
- [x] **Dead links to other sites:** asked about over the network, in the background with its progress in the top bar (**Stop** stops it). Errors: pages that are gone (404, 410), server errors (5xx), and addresses nothing answers. Info: sites that turn automated checks away (401, 403, 429, other 4xx; open them in a browser to be sure), and pages that moved permanently to a different address (fixable: the link gets the new address; moves that only add `https`, `www.` or a trailing `/` are skipped). Addresses in the course's `.lycheeignore` or `lychee.toml` `exclude` list are skipped, as are `localhost` addresses. Birdwatcher asks each server about at most two pages at a time, identifies itself as a link checker, and keeps answers for a day in `links.json` next to its settings; server errors and addresses nothing answered are kept for an hour, so checking again after a fix never waits on a dead site (**Ask sites afresh** asks every one again).
- [x] **Python style:** [Ruff](https://docs.astral.sh/ruff/) over the `.py` files and Jupyter notebooks in the published site, with the course's own rules (`GradingAssistant/ruff.toml`, the ones the labs are graded on; otherwise a `ruff.toml` at the repository root, or whatever settings Ruff finds near the files). Unused imports, undefined names and syntax errors are warnings; the rest is style (info). Notebook findings name the cell. Fixable when Ruff's own fix is safe and changes one line of a `.py` file (on CS 212 today: stray whitespace). Ruff comes with Birdwatcher, and leaves no cache in the course folder.

### Ideas for later

- Simulated students who work through the labs using only the published materials, and leave notes where they get stuck (missing setup steps, unclear wording, links that lead nowhere), shown in Files beside the lines they are about.
- A word list for each course.
- Python code blocks that don't parse, ignoring `>>>` prompts and deliberate placeholders such as `???`.
- Lab self-numbering: page titles and main headings that name a different lab than their folder.
- Lab completeness: every lab has its instructions, code review form and rubric, and none of them only as a draft.
- License notices on pages that agree with each other and with the repository's `LICENSE` file.

## Development

Requires [uv](https://docs.astral.sh/uv/), which installs Python 3.12 itself: `uv sync` sets up the project and its development tools.

| Command | Does |
|---|---|
| `uv run pytest` | Runs the tests. Tests sit next to their module, named `*_test.py`. |
| `uv run ruff check` | Lints with the course style rules (configured in `pyproject.toml`). |
| `uv run ruff format` | Formats the code. |
| `uv run birdwatcher --dev` | Runs the web app in developer mode, on port 8212 only: it restarts when a Python file changes (a few seconds), and open pages reload themselves when a template, a static file or the server changes. Django's error pages show tracebacks. The activity log names each changed file. |
| `uv run python -m birdwatcher` | Runs Birdwatcher from the source, the same as `uv run birdwatcher`. |
| `uv run python tools/update_word_lists.py` | Refreshes the built-in spelling word lists from Code Spell Checker's dictionaries on npm. |

### Project layout

| Folder | Holds |
|---|---|
| `birdwatcher/core/` | Findings and fixes, the check interface, running checks over a course folder, the saved settings, a course's word list, asking web sites about links, the demo download, talking to chat completion APIs (`core/ai.py`), the activity log and its events. No user interface code. |
| `birdwatcher/checks/` | One module per check, and the registry of all checks; `checks/words/` holds the built-in spelling word lists. |
| `birdwatcher/session/` | The application without a user interface: a course's findings and what is done with them (checking in the background, fixing, ignoring, asking the AI), the views of them (filters, the overview, pages in blocks), the settings around them, and a course watched read-only as its files change (`session/watch.py`, for the MCP server). |
| `birdwatcher/ui/` | The web app (`ui/web/`: Django configured in code, views, templates, static files, the server and its terminal), the MCP server (`ui/mcp/`), console output for `birdwatcher check`, and desktop integrations (the editors, the folder picker, the keyring). |
| `tools/` | Development scripts, such as refreshing the built-in word lists. |

Dependencies point inward, from `ui` to `session` to `checks` to `core`, and a test enforces it. [AGENTS.md](AGENTS.md) has the full working rules: the layers, test-first development, and where new checks, pages and settings go.

## Course materials

The course materials belong to Brian Bird and carry their own license notices. Birdwatcher reads them, and changes a file only when you fix a finding.
