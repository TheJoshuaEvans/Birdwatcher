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
  r: ["rerun"],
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

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (document.querySelector("dialog[open]")) return;
  const typing = event.target.closest?.("input, select, textarea");
  if (typing) {
    if (event.key === "Escape") event.target.blur();
    return;
  }
  if (!filtersForm()) return; // the shortcuts belong to the findings page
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
