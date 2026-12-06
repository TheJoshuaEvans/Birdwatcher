// Page behaviours: tabs and dialogs, the theme shown as it is chosen, choosing
// a finding or group in the list, and the keyboard shortcuts.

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
  if (closer) {
    closer.closest("dialog")?.close();
    return;
  }
  const choice = event.target.closest("[data-select]");
  if (choice && !event.target.closest(".caret")) {
    event.preventDefault(); // a group's label selects it; its caret folds it
    select(choice.dataset.select, true);
  }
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

// Choosing a finding or a group

function filtersForm() {
  return document.getElementById("filters");
}

function remember(value) {
  const form = filtersForm();
  if (!form) return null;
  const isGroup = value.startsWith("g:");
  form.elements.f.value = isGroup ? "" : value;
  form.elements.g.value = isGroup ? value.slice(2) : "";
  return form;
}

function select(value, fetchDetail) {
  const form = remember(value);
  if (!form) return;
  document.querySelectorAll("#tree .selected").forEach((element) => {
    element.classList.remove("selected");
  });
  const chosen = document.querySelector(`[data-select="${CSS.escape(value)}"]`);
  chosen?.classList.add("selected");
  chosen?.scrollIntoView({ block: "nearest" });
  const params = new URLSearchParams(new FormData(form)).toString();
  history.replaceState(null, "", `/?${params}`);
  if (fetchDetail) {
    htmx.ajax("GET", `/detail/?${params}`, { target: "#detail", swap: "innerHTML" });
  }
}

// An action's answer may name what to show next (a fix lands on its FIXED
// row). Listening while the event goes down, before htmx's own listeners
// fetch the list and the detail again, so they fetch the new selection.
document.addEventListener(
  "findings-changed",
  (event) => {
    const value = event.detail?.select;
    if (value) remember(value);
  },
  true,
);

function visibleChoices() {
  return [...document.querySelectorAll("#tree [data-select]")].filter(
    (element) => element.offsetParent !== null,
  );
}

function step(by) {
  const choices = visibleChoices();
  if (!choices.length) return;
  const at = choices.findIndex((element) => element.classList.contains("selected"));
  const next = choices[Math.max(0, Math.min(choices.length - 1, at + by))];
  select(next.dataset.select, true);
}

// The keyboard

const ACTION_KEYS = {
  f: ["fix", "fix-all"],
  o: ["open"],
  i: ["ignore", "unignore"],
  u: ["undo"],
  c: ["clear"],
  e: ["view-editor"],
  w: ["view-site"],
  a: ["add-word"],
  m: ["ask", "ask-group"],
  x: ["stop"],
};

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

// Review: skipping, going back, and its keys

const trail = []; // what Back undoes: "undo:KEY", "unignore:KEY" or "unskip:ID"

function reviewState() {
  return document.getElementById("review-state");
}

function refreshReview() {
  htmx.trigger(document.body, "findings-changed", {});
}

function skip(id) {
  const state = reviewState();
  if (!state || !id) return;
  const skipped = state.elements.skip.value.split(",").filter(Boolean);
  if (!skipped.includes(id)) skipped.push(id);
  state.elements.skip.value = skipped.join(",");
  trail.push(`unskip:${id}`);
  refreshReview();
}

function back() {
  const step = trail.pop();
  if (!step) return;
  const [what, value] = [step.slice(0, step.indexOf(":")), step.slice(step.indexOf(":") + 1)];
  if (what === "unskip") {
    const state = reviewState();
    state.elements.skip.value = state.elements.skip.value.split(",").filter((id) => id && id !== value).join(",");
    refreshReview();
  } else {
    htmx.ajax("POST", `/act/${what}/`, { values: { f: value }, swap: "none", source: document.body });
  }
}

document.addEventListener("click", (event) => {
  const reviewButton = event.target.closest("[data-review]");
  if (reviewButton) {
    if (reviewButton.dataset.review === "skip") skip(reviewButton.dataset.id);
    else back();
    return;
  }
  const recorded = event.target.closest("button[data-trail]");
  if (recorded) trail.push(recorded.dataset.trail);
});

document.addEventListener("submit", (event) => {
  const recorded = event.target.closest("form[data-trail]");
  if (recorded) trail.push(recorded.dataset.trail);
});

const REVIEW_KEYS = {
  f: ["fix"],
  a: ["add-word"],
  m: ["ask"],
  i: ["ignore"],
  o: ["open"],
  p: ["see-page"],
};

function reviewKey(event) {
  const card = document.querySelector("[data-card]");
  if (!reviewState()) return false;
  const key = event.key;
  if ((key === "s" || key === "ArrowRight") && card) skip(card.dataset.id);
  else if (key === "ArrowLeft") back();
  else if (key in REVIEW_KEYS) return press(REVIEW_KEYS[key]);
  else return false;
  return true;
}

// Pages: the tree's filter, notes lighting their block, landing on a line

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
  const reader = document.getElementById("reader");
  const line = Number(reader?.dataset.line);
  const block = line && blockFor(line);
  if (block) {
    centerIn(reader, block);
    block.classList.add("lit");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  landOnPage();
  drawMinimap();
  drawDiagrams();
});

// Pages: Mermaid diagrams, drawn as the course's site draws them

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

// Pages: the minimap and the note buttons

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
  const nav = document.querySelector(".note-nav");
  if (nav) nav.hidden = notedBlocks().length === 0;
  followReader();
}

function followReader() {
  const reader = document.getElementById("reader");
  const map = document.getElementById("minimap");
  if (!reader || !map) return;
  const total = reader.scrollHeight || 1;
  const view = map.querySelector(".minimap-view");
  view.style.top = `${(reader.scrollTop / total) * map.clientHeight}px`;
  view.style.height = `${(reader.clientHeight / total) * map.clientHeight}px`;
  const blocks = notedBlocks();
  const middle = reader.scrollTop + reader.clientHeight / 2;
  const passed = blocks.filter((block) => topIn(reader, block) <= middle).length;
  const counter = document.getElementById("note-at");
  if (counter) counter.textContent = blocks.length ? `${Math.max(passed, 1)} / ${blocks.length}` : "";
}

function stepNote(by) {
  const reader = document.getElementById("reader");
  const blocks = notedBlocks();
  if (!reader || !blocks.length) return;
  const middle = reader.scrollTop + reader.clientHeight / 2;
  const tops = blocks.map((block) => topIn(reader, block) + block.offsetHeight / 2);
  const target = by > 0
    ? blocks.find((_, i) => tops[i] > middle + 4) || blocks[blocks.length - 1]
    : [...blocks].reverse().find((block) => topIn(reader, block) + block.offsetHeight / 2 < middle - 4) || blocks[0];
  centerIn(reader, target);
  document.querySelectorAll(".block.lit").forEach((block) => block.classList.remove("lit"));
  target.classList.add("lit");
  followReader();
}

document.addEventListener("click", (event) => {
  const nav = event.target.closest("[data-nav]");
  if (nav) {
    stepNote(nav.dataset.nav === "next" ? 1 : -1);
    return;
  }
  const map = event.target.closest("#minimap");
  if (map) {
    const reader = document.getElementById("reader");
    const share = (event.clientY - map.getBoundingClientRect().top) / map.clientHeight;
    reader.scrollTop = share * reader.scrollHeight - reader.clientHeight / 2;
  }
});

document.addEventListener("scroll", (event) => {
  if (event.target.id === "reader") followReader();
}, true);

window.addEventListener("resize", drawMinimap);

document.addEventListener("htmx:afterSwap", (event) => {
  if (event.target.id === "reader") {
    drawMinimap();
    drawDiagrams();
  }
});

// Changing a filter chip on Pages shows the page again with the new filters.
document.addEventListener("change", (event) => {
  event.target.closest("form[data-autosubmit]")?.submit();
});

document.addEventListener("mouseover", (event) => {
  const note = event.target.closest(".note[data-line]");
  document.querySelectorAll(".block.lit").forEach((block) => block.classList.remove("lit"));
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

// Getting around: h home, v review, g pages, l all findings, r check again,
// s setup (on Review, s skips).
const VIEW_KEYS = { h: "/", v: "/review/", g: "/pages/", l: "/findings/", t: "/activity/" };

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (document.querySelector("dialog[open]")) return;
  const typing = event.target.closest?.("input, select, textarea");
  if (typing) {
    if (event.key === "Escape") event.target.blur();
    return;
  }
  if (reviewKey(event)) {
    event.preventDefault();
    return;
  }
  const key = event.key;
  if (document.getElementById("minimap") && (key === "n" || key === "p")) {
    stepNote(key === "n" ? 1 : -1);
  } else if (document.getElementById("minimap") && key === "w") {
    press(["view-site"]);
  } else if (key in VIEW_KEYS) {
    window.location.href = VIEW_KEYS[key];
  } else if (key === "r") {
    press(["rerun"]);
  } else if (key === "s" && !filtersForm()) {
    window.location.href = "/setup/";
  } else {
    return;
  }
  event.preventDefault();
});

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (document.querySelector("dialog[open]")) return;
  const typing = event.target.closest?.("input, select, textarea");
  if (typing) return;
  if (!filtersForm()) return; // the list page's own keys
  const key = event.key;
  if (key === "j" || key === "n" || key === "ArrowDown") {
    step(1);
  } else if (key === "k" || key === "p" || key === "ArrowUp") {
    step(-1);
  } else if (key === "/") {
    document.getElementById("q")?.focus();
  } else if (key === "s") {
    window.location.href = "/setup/";
  } else if (key === "Enter") {
    press(["open"]);
  } else if (!(key in ACTION_KEYS && press(ACTION_KEYS[key]))) {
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

// Pages: courses and folders keep the folding the reader chose while the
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
    const chosen = sessionStorage.getItem(`fold:${details.dataset.fold}`);
    if (chosen !== null) details.open = chosen === "1";
  });
}
document.addEventListener("DOMContentLoaded", restoreFolds);
document.addEventListener("htmx:afterSettle", restoreFolds);
