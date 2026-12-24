"use strict";
// Drop-down menus that look like T3 Code's. The <select> stays, hidden, and keeps the value: the page
// reads and sets that as always, and gets its "change" event. With "multiple", more than one can be chosen.
(() => {
  /** With this many options or more, the menu has a search box. */
  const SEARCH_FROM = 9;
  /** Pixels. */
  const MAX_HEIGHT = 320;
  const MIN_HEIGHT = 96;
  const GAP = 4;
  const EDGE = 8;
  /** Letters typed within this many milliseconds are one word. */
  const TYPING_PAUSE = 700;

  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

  function make(tag, className, properties = {}, attributes = {}) {
    const element = Object.assign(document.createElement(tag), { className, ...properties });
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    return element;
  }

  /** The elements of one menu: a button with the value in it, and a popup with a search box and the options. */
  function build(id, select, name) {
    name.id ||= `${id}-name`;
    const value = make("span", "value", { id: `${id}-value` });
    const popup = make("div", "menu", { id, popover: "auto" });
    const trigger = make(
      "button",
      "trigger",
      { type: "button", popoverTargetElement: popup },
      { "aria-haspopup": "listbox", "aria-expanded": "false", "aria-labelledby": `${name.id} ${value.id}` },
    );
    const list = make(
      "div",
      "options",
      { id: `${id}-list`, tabIndex: -1 },
      { role: "listbox", "aria-labelledby": name.id },
    );
    if (select.multiple) list.setAttribute("aria-multiselectable", "true");
    const search = make(
      "input",
      "search",
      { placeholder: "Search", autocomplete: "off", spellcheck: false },
      { role: "combobox", "aria-expanded": "true", "aria-controls": list.id, "aria-label": "Search" },
    );
    trigger.append(value);
    popup.append(search, list);
    select.before(trigger);
    select.hidden = true;
    document.body.append(popup);
    return { trigger, value, popup, search, list };
  }

  function upgrade(select, number) {
    const id = `menu-${number + 1}`;
    const row = select.closest(".row");
    const { trigger, value, popup, search, list } = build(id, select, row.querySelector(".name"));
    /** The option that Enter chooses. */
    let active = null;
    let typed = "";
    let typedAt = 0;

    const isOpen = () => popup.matches(":popover-open");
    const items = () => [...list.querySelectorAll('[role="option"]')];
    const itemAt = (event) => event.target.closest('[role="option"]');
    /** What has the focus while the menu is open. */
    const focused = () => (search.hidden ? list : search);

    // -------------------------------------------------------------- drawing

    function showValue() {
      const chosen = [...select.selectedOptions].map((option) => option.text);
      const several = chosen.length > 1;
      value.textContent = several ? `${chosen.length} chosen` : (chosen[0] ?? select.dataset.none ?? "");
      trigger.title = several ? chosen.join(", ") : "";
      trigger.classList.toggle("empty", select.multiple ? !chosen.length : !select.value);
      trigger.disabled = select.disabled;
    }

    function showChosen() {
      for (const item of items()) {
        item.setAttribute("aria-selected", String(select.options[item.dataset.index].selected));
      }
    }

    function setActive(item, scroll = true) {
      active?.classList.remove("active");
      active = item ?? null;
      if (!active) {
        focused().removeAttribute("aria-activedescendant");
        return;
      }
      active.classList.add("active");
      focused().setAttribute("aria-activedescendant", active.id);
      if (scroll) active.scrollIntoView({ block: "nearest" });
    }

    function drawItem(option) {
      const item = make("div", "option", { id: `${id}-${option.index}` }, { role: "option" });
      item.dataset.index = option.index;
      item.append(make("span", "", { textContent: option.text }));
      return item;
    }

    function draw() {
      const activeIndex = active?.dataset.index;
      const words = search.hidden ? [] : search.value.toLowerCase().split(/\s+/).filter(Boolean);
      const found = [...select.options].filter((option) =>
        words.every((word) => option.text.toLowerCase().includes(word)),
      );
      list.replaceChildren(...found.map(drawItem));
      if (!found.length) {
        const textContent = words.length ? "Nothing found" : "Nothing to choose from";
        list.append(make("p", "none", { textContent }));
      }
      showChosen();

      const all = items();
      const same = all.find((item) => item.dataset.index === activeIndex);
      const chosen = words.length ? null : all.find((item) => item.ariaSelected === "true");
      setActive(same ?? chosen ?? all[0]);
    }

    /** Below the button, or above it when there is more room. */
    function place() {
      const box = trigger.getBoundingClientRect();
      const below = innerHeight - box.bottom - GAP - EDGE;
      const above = box.top - GAP - EDGE;
      popup.style.minWidth = `${box.width}px`;
      popup.style.maxHeight = `${MAX_HEIGHT}px`; // First, as the height is measured with it.
      const goesUp = popup.offsetHeight > below && above > below;
      popup.style.maxHeight = `${clamp(goesUp ? above : below, MIN_HEIGHT, MAX_HEIGHT)}px`;
      popup.style.left = `${Math.max(EDGE, Math.min(box.left, innerWidth - popup.offsetWidth - EDGE))}px`;
      popup.style.top = `${goesUp ? box.top - GAP - popup.offsetHeight : box.bottom + GAP}px`;
    }

    // -------------------------------------------------------------- choosing

    function close() {
      popup.hidePopover();
      trigger.focus();
    }

    function choose(item) {
      if (!item) return;
      const option = select.options[item.dataset.index];
      const changes = select.multiple || !option.selected;
      if (select.multiple) {
        option.selected = !option.selected;
      } else {
        select.selectedIndex = option.index;
        close();
      }
      showChosen();
      showValue();
      if (changes) select.dispatchEvent(new Event("change", { bubbles: true }));
    }

    /** Without a search box, typing goes to the first option that starts with it. */
    function typeAhead(letter, time) {
      typed = (time - typedAt < TYPING_PAUSE ? typed : "") + letter.toLowerCase();
      typedAt = time;
      setActive(items().find((item) => item.textContent.toLowerCase().startsWith(typed)) ?? active);
    }

    /** Whether the key was for the menu. If not, the browser does with it what it always does. */
    function handleKey({ key }) {
      const all = items();
      const at = all.indexOf(active);
      const go = (index) => setActive(all[clamp(index, 0, all.length - 1)]);
      if (key === "ArrowDown") go(at + 1);
      else if (key === "ArrowUp") go(at - 1);
      else if (key === "Enter") choose(active);
      else if (key === "Escape" || key === "Tab") close();
      else if (!search.hidden) return false;
      else if (key === "Home") go(0);
      else if (key === "End") go(all.length - 1);
      else if (key === " ") choose(active);
      else return false;
      return true;
    }

    // ---------------------------------------------------------------- events

    popup.addEventListener("beforetoggle", (event) => {
      if (event.newState !== "open") return;
      search.hidden = select.options.length < SEARCH_FROM;
      search.value = "";
      active = null;
      typed = "";
      draw();
    });
    popup.addEventListener("toggle", () => {
      trigger.setAttribute("aria-expanded", String(isOpen()));
      if (!isOpen()) return;
      place();
      focused().focus({ preventScroll: true });
      setActive(active);
    });
    popup.addEventListener("keydown", (event) => {
      event.stopPropagation(); // Escape closes this menu, not the settings.
      if (handleKey(event)) {
        event.preventDefault();
      } else if (search.hidden && event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
        typeAhead(event.key, event.timeStamp);
      }
    });
    search.addEventListener("input", () => {
      active = null;
      draw();
    });
    list.addEventListener("click", (event) => choose(itemAt(event)));
    list.addEventListener("pointermove", (event) => {
      const item = itemAt(event);
      if (item && item !== active) setActive(item, false);
    });
    // Keep the letters going to the search box after a click in the list.
    list.addEventListener("mousedown", (event) => event.preventDefault());
    trigger.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      event.preventDefault();
      popup.showPopover();
    });
    // A click on the text beside it only goes to the menu, like it does for a <select>.
    row.addEventListener("click", (event) => {
      if (!event.target.closest("label") || trigger.contains(event.target)) return;
      event.preventDefault();
      trigger.focus();
    });
    const follow = (event) => {
      if (!isOpen() || popup.contains(event.target)) return;
      const box = trigger.getBoundingClientRect();
      if (box.bottom < 0 || box.top > innerHeight) popup.hidePopover();
      else place();
    };
    addEventListener("scroll", follow, true);
    addEventListener("resize", () => {
      if (isOpen()) place();
    });

    // The page sets the value and the options without an event, so notice that here.
    const own = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
    Object.defineProperty(select, "value", {
      get() {
        return own.get.call(this);
      },
      set(to) {
        own.set.call(this, to);
        showValue();
        if (isOpen()) showChosen();
      },
    });
    new MutationObserver(() => {
      showValue();
      if (isOpen()) draw();
    }).observe(select, { childList: true, attributes: true, attributeFilter: ["disabled"] });

    showValue();
  }

  document.querySelectorAll(".select select").forEach(upgrade);
})();
