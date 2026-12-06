// Page behaviours: tabs and dialogs, the theme shown as it is chosen, Files'
// reader and tree, the Activity page's chips, and the keyboard shortcuts.

// Tabs, dialogs, the theme

function showTab(name) {
  const tab = document.querySelector(`[data-tab="${name}"]`);
  if (!tab) return;
  document.querySelectorAll("[data-tab]").forEach((other) => {
    other.setAttribute("aria-selected", String(other === tab));
  });
  document.querySelectorAll("[data-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.panel !== name;
  });
}

// /setup/#ai opens the AI MODEL tab.
document.addEventListener("DOMContentLoaded", () => {
  if (location.hash.length > 1) showTab(location.hash.slice(1));
});

document.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-tab]");
  if (tab) {
    showTab(tab.dataset.tab);
    history.replaceState(null, "", `#${tab.dataset.tab}`);
    return;
  }
  const opener = event.target.closest("[data-open-dialog]");
  if (opener) {
    const dialog = document.getElementById(opener.dataset.openDialog);
    dialog?.showModal();
    dialog?.querySelector("input:not([type=hidden])")?.focus();
    return;
  }
  const closer = event.target.closest("[data-close-dialog]");
  if (closer) closer.closest("dialog")?.close();
});

document.addEventListener("change", (event) => {
  if (event.target.id === "theme") {
    const value = event.target.value;
    if (value === "light" || value === "dark") {
      document.documentElement.dataset.theme = value;
    } else {
      delete document.documentElement.dataset.theme;
    }
  }
});

// The AI MODEL tab: picking a model from the provider's list, filtering it,
// and Enter in the test chat sending the message (not saving the page).

document.addEventListener("click", (event) => {
  const choice = event.target.closest("[data-model]");
  if (!choice) return;
  const box = document.getElementById("ai-model");
  if (box) {
    box.value = choice.dataset.model;
    box.dispatchEvent(new Event("change", { bubbles: true })); // shows any warning
  }
  choice.closest("dialog")?.close();
});

document.addEventListener("input", (event) => {
  if (event.target.id !== "model-filter") return;
  const words = event.target.value.toLowerCase().split(/\s+/).filter(Boolean);
  document.querySelectorAll("#models-list [data-model]").forEach((choice) => {
    const about = choice.textContent.toLowerCase();
    choice.parentElement.hidden = !words.every((word) => about.includes(word));
  });
});

document.addEventListener("keydown", (event) => {
  const target = event.target.dataset?.enterClicks;
  if (target && event.key === "Enter") {
    event.preventDefault();
    document.getElementById(target)?.click();
  } else if (event.target.id === "model-filter" && event.key === "Enter") {
    event.preventDefault();
    [...document.querySelectorAll("#models-list [data-model]")]
      .find((choice) => !choice.parentElement.hidden)
      ?.click();
  }
});

// Notices leave the page once they have faded.
document.addEventListener("animationend", (event) => {
  if (event.target.classList?.contains("notice")) event.target.remove();
});

// The keyboard

function press(names) {
  for (const name of names) {
    const button = document.querySelector(`[data-act="${name}"]`);
    if (button && !button.disabled) {
      button.click();
      return true;
    }
  }
  return false;
}

// Files: the tree's filter, notes lighting their block, landing on a line

function centerIn(pane, element) {
  // Scroll the pane itself: scrollIntoView would scroll every ancestor too.
  const top = element.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop;
  pane.scrollTop = top - pane.clientHeight / 2 + element.clientHeight / 2;
}

function blockFor(line) {
  return [...document.querySelectorAll(".block")].find(
    (block) => line >= +block.dataset.start && line <= +block.dataset.end,
  );
}

function landOnPage() {
  const tree = document.getElementById("tree");
  const current = tree?.querySelector("a.active");
  if (current) centerIn(tree, current);
  landOnLine();
}

function landOnLine() {
  const reader = document.getElementById("reader");
  const line = Number(reader?.dataset.line);
  const block = line && blockFor(line);
  if (block) {
    centerIn(reader, block);
    block.classList.add("lit");
    const first = block.closest(".block-row")?.querySelector(".note");
    if (first) markNote(readerNotes().indexOf(first), false);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  landOnPage();
  drawMinimap();
  drawDiagrams();
});

// Files: Mermaid diagrams, drawn as the course's site draws them

function drawDiagrams() {
  const diagrams = [...document.querySelectorAll("#reader pre.mermaid:not([data-processed])")];
  if (!diagrams.length || !window.mermaid) return;
  // The site's default theme, light or dark here: diagrams set their own
  // light fills, which the dark theme's white text would vanish against.
  window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "default" });
  window.mermaid.run({ nodes: diagrams }).finally(drawMinimap); // diagrams change the page's height
}

// Links within a page (the table of contents, footnotes, the course's own
// section links) scroll the reader to their target.
document.addEventListener("click", (event) => {
  const link = event.target.closest('#reader a[href^="#"]');
  if (!link) return;
  const target = document.getElementById(decodeURIComponent(link.getAttribute("href").slice(1)));
  const reader = document.getElementById("reader");
  if (!target || !reader) return;
  event.preventDefault();
  centerIn(reader, target);
  const block = target.closest(".block") || target;
  document.querySelectorAll(".block.lit").forEach((lit) => lit.classList.remove("lit"));
  block.classList.add("lit");
});

// Files: the minimap and the note buttons

function notedBlocks() {
  return [...document.querySelectorAll("#reader .block[data-tone]")];
}

function topIn(pane, element) {
  return element.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop;
}

function drawMinimap() {
  const reader = document.getElementById("reader");
  const map = document.getElementById("minimap");
  if (!reader || !map) return;
  map.querySelectorAll(".tick").forEach((tick) => tick.remove());
  const total = reader.scrollHeight || 1;
  const height = map.clientHeight;
  notedBlocks().forEach((block) => {
    const tick = document.createElement("span");
    tick.className = `tick tone-${block.dataset.tone}`;
    tick.style.top = `${(topIn(reader, block) / total) * height}px`;
    tick.style.height = `${(block.offsetHeight / total) * height}px`;
    map.append(tick);
  });
  followReader();
  countNotes();
}

function followReader() {
  const reader = document.getElementById("reader");
  const map = document.getElementById("minimap");
  if (!reader || !map) return;
  const total = reader.scrollHeight || 1;
  const view = map.querySelector(".minimap-view");
  view.style.top = `${(reader.scrollTop / total) * map.clientHeight}px`;
  view.style.height = `${(reader.clientHeight / total) * map.clientHeight}px`;
}

// Files: the note buttons (and n, p) step from note to note, then on to the
// file with notes before or after this one in the tree (the reader names
// them), stopping at the course's ends. A clicked note becomes the current
// one, so stepping goes on from there.

let noteAt = -1; // the current note's place among the reader's notes; -1 for none

function readerNotes() {
  return [...document.querySelectorAll("#reader .note")];
}

function neighbour(side) {
  return document.getElementById("note-neighbours")?.dataset[side] || "";
}

function litCurrent() {
  const note = readerNotes()[noteAt];
  note?.closest(".block-row")?.querySelector(".block")?.classList.add("lit");
}

function markNote(index, scroll) {
  const notes = readerNotes();
  noteAt = notes.length ? Math.max(0, Math.min(notes.length - 1, index)) : -1;
  document.querySelectorAll("#reader .note.current").forEach((note) => note.classList.remove("current"));
  document.querySelectorAll(".block.lit").forEach((block) => block.classList.remove("lit"));
  const note = notes[noteAt];
  if (note) {
    note.classList.add("current");
    litCurrent();
    const reader = document.getElementById("reader");
    if (scroll && reader) centerIn(reader, note.closest(".block-row") || note);
  }
  countNotes();
}

function countNotes() {
  const nav = document.querySelector(".note-nav");
  if (!nav) return;
  const total = readerNotes().length;
  const previous = neighbour("previous");
  const next = neighbour("next");
  nav.hidden = !total && !previous && !next;
  const counter = document.getElementById("note-at");
  if (counter) counter.textContent = `${noteAt >= 0 ? noteAt + 1 : "–"} / ${total}`;
  const back = nav.querySelector('[data-nav="previous"]');
  const on = nav.querySelector('[data-nav="next"]');
  back.disabled = noteAt <= 0 && !previous && !(noteAt < 0 && total);
  on.disabled = noteAt >= total - 1 && !next;
  back.title = noteAt <= 0 && previous ? `Previous note, in ${previous} (p)` : "Previous note (p)";
  on.title = noteAt >= total - 1 && next ? `Next note, in ${next} (n)` : "Next note (n)";
}

function stepNote(by) {
  if (readerLoading) return; // the next file is on its way: wait for it
  const total = readerNotes().length;
  const to = noteAt < 0 && by > 0 ? 0 : noteAt + by;
  if (to >= 0 && to < total) {
    markNote(to, true);
    return;
  }
  const page = neighbour(by > 0 ? "next" : "previous");
  if (page) openFile(page, by > 0 ? "first" : "last");
}

function openFile(page, land) {
  const address = new URL(location.href);
  address.searchParams.set("page", page);
  address.searchParams.delete("line");
  history.pushState(null, "", address);
  markCurrent(page);
  showInReader(address).then(() => {
    markNote(land === "last" ? readerNotes().length - 1 : 0, true);
  });
}

document.addEventListener("click", (event) => {
  const note = event.target.closest("#reader .note");
  if (note) markNote(readerNotes().indexOf(note), false);
});

document.addEventListener("click", (event) => {
  const nav = event.target.closest("[data-nav]");
  if (nav) stepNote(nav.dataset.nav === "next" ? 1 : -1);
});

// The minimap is the reader's scrollbar (it covers the native one): drag its
// view box to scroll; press elsewhere on it to jump there and keep dragging.
let mapDrag = null; // {startY, startTop, scale} while the pointer is down

document.addEventListener("pointerdown", (event) => {
  const map = event.target.closest("#minimap");
  const reader = document.getElementById("reader");
  if (!map || !reader || event.button !== 0) return;
  const box = map.getBoundingClientRect();
  const view = map.querySelector(".minimap-view").getBoundingClientRect();
  const scale = reader.scrollHeight / box.height;
  if (event.clientY < view.top || event.clientY > view.bottom) {
    reader.scrollTop = (event.clientY - box.top) * scale - reader.clientHeight / 2;
  }
  mapDrag = { startY: event.clientY, startTop: reader.scrollTop, scale };
  map.setPointerCapture(event.pointerId);
  map.classList.add("dragging");
  event.preventDefault(); // no text selection while dragging
});

document.addEventListener("pointermove", (event) => {
  if (!mapDrag) return;
  const reader = document.getElementById("reader");
  reader.scrollTop = mapDrag.startTop + (event.clientY - mapDrag.startY) * mapDrag.scale;
});

function endMapDrag() {
  mapDrag = null;
  document.getElementById("minimap")?.classList.remove("dragging");
}
document.addEventListener("pointerup", endMapDrag);
document.addEventListener("pointercancel", endMapDrag);

document.addEventListener("scroll", (event) => {
  if (event.target.id === "reader") followReader();
}, true);

window.addEventListener("resize", drawMinimap);

document.addEventListener("htmx:afterSwap", (event) => {
  if (event.target.id === "reader") {
    // Fetched again after an action: the same place, without scrolling.
    if (noteAt >= 0) markNote(noteAt, false);
    drawMinimap();
    drawDiagrams();
    const title = event.target.querySelector(".reader-head h1");
    if (title) document.title = `${title.textContent} · Birdwatcher`;
  }
});

// Files: choosing a file or folder of the open course shows it in the reader
// and leaves the tree as it is, as an IDE does. The address follows, so Back,
// Forward, reload and opening in a new tab all work. Other courses' links
// load the whole page (they open that course).

function shownPage() {
  return document.getElementById("note-neighbours")?.dataset.page || "";
}

function markCurrent(page) {
  const tree = document.getElementById("course-tree");
  if (!tree) return;
  tree.querySelectorAll("a.active").forEach((link) => link.classList.remove("active"));
  const current = [...tree.querySelectorAll("a[data-page], a[data-folder]")].find(
    (link) => (link.dataset.page ?? link.dataset.folder) === page,
  );
  if (!current) return;
  current.classList.add("active");
  // Unfold the way to it (a folder unfolds itself); the toggle listener
  // below remembers each as unfolded.
  for (let fold = current.closest("details"); fold; fold = fold.parentElement.closest("details")) {
    fold.open = true;
  }
}

let readerLoading = false; // a file is being fetched into the reader

function showInReader(address) {
  const reader = document.getElementById("reader");
  noteAt = -1; // another file: no note is current until one is chosen
  readerLoading = true;
  return htmx
    .ajax("GET", `/files/reader/${address.search}`, { source: document.body, target: reader, swap: "innerHTML" })
    .then(() => {
      reader.scrollTop = 0;
      reader.dataset.line = address.searchParams.get("line") || "";
      landOnLine();
      // A link to a section: its heading, in the reader's own scrolling.
      const section = address.hash && document.getElementById(decodeURIComponent(address.hash.slice(1)));
      if (section && reader.contains(section)) {
        reader.scrollTop += section.getBoundingClientRect().top - reader.getBoundingClientRect().top - 12;
      }
    })
    .finally(() => {
      readerLoading = false;
    });
}

document.addEventListener("click", (event) => {
  // The tree's links, and a page's links to the course's other pages.
  const link = event.target.closest('#course-tree a[href], #reader a[href^="/files/?page="]:not([data-goto-line])');
  if (!link || !document.getElementById("reader")) return;
  if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault(); // inside a folder's line, this also keeps it from folding
  const address = new URL(link.href, location.href);
  history.pushState(null, "", address);
  markCurrent(address.searchParams.get("page") || "");
  showInReader(address);
});

window.addEventListener("popstate", () => {
  if (!document.getElementById("reader")) return;
  const address = new URL(location.href);
  markCurrent(address.searchParams.get("page") || "");
  showInReader(address);
});

// The reader and the tree fetch themselves again when the findings change:
// for the file shown now, which may not be the one the page was loaded with.
// They take the filters from the address bar, which a filter change updates
// in place after their own hx-get was written.
const FILTER_PARAMS = ["filters", "sev", "fixed", "ignored", "hide", "check", "known"];

function withShownFilters(path) {
  const shown = new URLSearchParams(location.search);
  if (!shown.get("filters")) return path; // the filters the page was loaded with
  const address = new URL(path, location.href);
  FILTER_PARAMS.forEach((name) => address.searchParams.delete(name));
  FILTER_PARAMS.forEach((name) => shown.getAll(name).forEach((value) => address.searchParams.append(name, value)));
  return address.pathname + address.search;
}

document.addEventListener("htmx:configRequest", (event) => {
  const id = event.detail.elt.id;
  if (id !== "reader" && id !== "course-tree" && id !== "other-courses") return;
  event.detail.path = withShownFilters(event.detail.path);
  if (id !== "other-courses" && !event.detail.path.includes("page=")) {
    const page = shownPage();
    if (page) event.detail.parameters.page = page;
  }
});

// Changing a filter chip on Files shows everything again with the new filters,
// in place: the address takes them, then the reader and the trees refresh.
document.addEventListener("change", (event) => {
  // .form: the More filters row's boxes belong to the filters by form=.
  const form = event.target.form?.matches("[data-autosubmit]") ? event.target.form : null;
  if (!form) return;
  const address = new URL(location.href);
  FILTER_PARAMS.forEach((name) => address.searchParams.delete(name));
  for (const [name, value] of new FormData(form)) {
    if (FILTER_PARAMS.includes(name)) address.searchParams.append(name, value);
  }
  if (shownPage()) address.searchParams.set("page", shownPage());
  history.replaceState(null, "", address);
  htmx.trigger(document.body, "findings-changed");
  const others = document.getElementById("other-courses");
  if (others) htmx.ajax("GET", "/files/courses/", { source: others, target: others, swap: "outerHTML" });
});

document.addEventListener("mouseover", (event) => {
  const note = event.target.closest(".note[data-line]");
  document.querySelectorAll(".block.lit").forEach((block) => block.classList.remove("lit"));
  litCurrent();
  if (note && note.dataset.line) blockFor(Number(note.dataset.line))?.classList.add("lit");
});

document.addEventListener("input", (event) => {
  if (event.target.id !== "page-filter") return;
  const words = event.target.value.toLowerCase().split(/\s+/).filter(Boolean);
  document.querySelectorAll("#tree a[data-page]").forEach((link) => {
    link.hidden = !words.every((word) => link.dataset.page.toLowerCase().includes(word));
  });
  if (words.length) document.querySelectorAll("#tree details").forEach((folder) => (folder.open = true));
});

// Getting around: h home, f files, t activity, s setup; r checks again, x
// stops what runs.
const VIEW_KEYS = { h: "/", f: "/files/", t: "/activity/", s: "/setup/" };

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (document.querySelector("dialog[open]")) return;
  const typing = event.target.closest?.("input, select, textarea");
  if (typing) {
    if (event.key === "Escape") event.target.blur();
    return;
  }
  const key = event.key;
  if (document.getElementById("minimap") && (key === "n" || key === "p")) {
    stepNote(key === "n" ? 1 : -1);
  } else if (document.getElementById("minimap") && key === "w") {
    press(["view-site"]);
  } else if (document.getElementById("minimap") && key === "e") {
    press(["open-file"]);
  } else if (key in VIEW_KEYS) {
    window.location.href = VIEW_KEYS[key];
  } else if (key === "r") {
    press(["rerun"]);
  } else if (key === "x") {
    press(["stop"]);
  } else {
    return;
  }
  event.preventDefault();
});

// The Activity page: a chip per kind shows or hides its events, and counts
// them, new events included.

function refreshActivity() {
  const rows = document.getElementById("activity-rows");
  if (!rows) return;
  const chips = [...document.querySelectorAll("#activity-chips input")];
  const hidden = new Set(chips.filter((chip) => !chip.checked).map((chip) => chip.value));
  const counts = {};
  rows.querySelectorAll(".event").forEach((row) => {
    counts[row.dataset.kind] = (counts[row.dataset.kind] || 0) + 1;
    row.hidden = hidden.has(row.dataset.kind);
  });
  chips.forEach((chip) => {
    const label = chip.closest(".chip");
    const count = counts[chip.value] || 0;
    label.querySelector(".chip-count").textContent = count;
    label.classList.toggle("none", count === 0);
  });
}

document.addEventListener("change", (event) => {
  if (event.target.closest("#activity-chips")) refreshActivity();
});
document.addEventListener("htmx:oobAfterSwap", refreshActivity);
document.addEventListener("DOMContentLoaded", refreshActivity);

// The setup page's theme applies as soon as it is chosen (it is saved too).
document.addEventListener("change", (event) => {
  if (event.target.id !== "theme") return;
  const theme = event.target.value;
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
});

// Files: courses and folders keep the folding the reader chose while the
// tree is fetched again (as findings arrive and other courses are checked).
// Until chosen, a fold stays as the server drew it.

document.addEventListener(
  "toggle",
  (event) => {
    const fold = event.target.dataset?.fold;
    // Finding a page unfolds everything: that is not the reader's choice.
    if (!fold || document.getElementById("page-filter")?.value.trim()) return;
    sessionStorage.setItem(`fold:${fold}`, event.target.open ? "1" : "0");
  },
  true,
);

function restoreFolds() {
  if (document.getElementById("page-filter")?.value.trim()) return;
  document.querySelectorAll("details[data-fold]").forEach((details) => {
    // The way to what is shown stays unfolded, whatever was chosen before.
    if (details.querySelector("a.active")) return;
    const chosen = sessionStorage.getItem(`fold:${details.dataset.fold}`);
    if (chosen !== null) details.open = chosen === "1";
  });
}
document.addEventListener("DOMContentLoaded", restoreFolds);
// Right after the swap, before the browser paints: on settle alone (20 ms
// later) the tree shows a frame or two with the server's folding.
document.addEventListener("htmx:afterSwap", restoreFolds);
document.addEventListener("htmx:afterSettle", restoreFolds);

// Files: the tree's right edge drags to change its width (180 px up to all
// but 360 px of the view), arrow keys nudge it, a double-click restores the
// usual width. The width is kept in a cookie, which the server reads so the
// next page opens at it.

const TREE_COOKIE = "tree_width";
let treeDrag = null; // {left} of the view while the edge is dragged

function setTreeWidth(view, width, keep) {
  const most = Math.max(180, view.clientWidth - 360);
  const shown = Math.round(Math.min(most, Math.max(180, width)));
  view.style.setProperty("--tree-width", `${shown}px`);
  if (keep) document.cookie = `${TREE_COOKIE}=${shown}; path=/; max-age=31536000; samesite=lax`;
}

document.addEventListener("pointerdown", (event) => {
  const edge = event.target.closest("#tree-edge");
  if (!edge || event.button !== 0) return;
  treeDrag = { left: edge.parentElement.getBoundingClientRect().left };
  edge.setPointerCapture(event.pointerId);
  edge.classList.add("dragging");
  document.body.classList.add("resizing-tree");
  event.preventDefault();
});

document.addEventListener("pointermove", (event) => {
  if (!treeDrag) return;
  setTreeWidth(document.querySelector(".pages-view"), event.clientX - treeDrag.left, false);
});

function endTreeDrag() {
  if (!treeDrag) return;
  treeDrag = null;
  const view = document.querySelector(".pages-view");
  document.getElementById("tree-edge")?.classList.remove("dragging");
  document.body.classList.remove("resizing-tree");
  setTreeWidth(view, document.getElementById("tree").getBoundingClientRect().width, true);
  drawMinimap(); // the reader's width, and so its height, changed
}
document.addEventListener("pointerup", endTreeDrag);
document.addEventListener("pointercancel", endTreeDrag);

document.addEventListener("dblclick", (event) => {
  if (!event.target.closest("#tree-edge")) return;
  document.querySelector(".pages-view").style.removeProperty("--tree-width");
  document.cookie = `${TREE_COOKIE}=; path=/; max-age=0`;
  drawMinimap();
});

document.addEventListener("keydown", (event) => {
  if (event.target.id !== "tree-edge" || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
  event.preventDefault();
  const tree = document.getElementById("tree");
  const step = event.key === "ArrowRight" ? 24 : -24;
  setTreeWidth(document.querySelector(".pages-view"), tree.getBoundingClientRect().width + step, true);
  drawMinimap();
});

// Files: a note's "N times in this file (lines ...)" links go to the note on
// that line in place, making it the current note (as the note buttons do).
document.addEventListener("click", (event) => {
  const link = event.target.closest("#reader a[data-goto-line]");
  if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const at = readerNotes().findIndex((note) => note.dataset.line === link.dataset.gotoLine);
  if (at < 0) return; // not shown here (filtered out): follow the link
  event.preventDefault();
  event.stopPropagation(); // the click is not on this note: keep the other current
  markNote(at, true);
});

// A finished run's card (stopped early, or failed) stays until dismissed; the
// next run brings a new one.
document.addEventListener("click", (event) => {
  const dismiss = event.target.closest("[data-dismiss]");
  if (dismiss) dismiss.closest(".status").hidden = true;
});

// Files: More filters opens a row of chips, one per check, under the top bar;
// it stays open or closed as left. The server reads the cookie and renders it
// that way, so a filter change's page load never shows it closed for a frame.
function showMoreFilters(open) {
  const row = document.getElementById("more-filters");
  const pill = document.querySelector("[data-more-filters]");
  if (!row || !pill) return;
  row.hidden = !open;
  pill.setAttribute("aria-expanded", String(open));
  pill.classList.toggle("open", open);
  document.cookie = `more_filters=${open ? 1 : 0}; path=/; max-age=31536000; samesite=lax`;
}

document.addEventListener("click", (event) => {
  if (!event.target.closest("[data-more-filters]")) return;
  showMoreFilters(document.getElementById("more-filters")?.hidden);
});

// Select all / Deselect all: every check's box at once, then one refresh.
document.addEventListener("click", (event) => {
  const choice = event.target.closest("[data-checks]");
  if (!choice) return;
  const boxes = [...document.querySelectorAll('#more-filters input[name="check"]')];
  boxes.forEach((box) => (box.checked = choice.dataset.checks === "all"));
  boxes[0]?.dispatchEvent(new Event("change", { bubbles: true }));
});
