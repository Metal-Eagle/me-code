"use strict";
// Drop-down menus that look like T3 Code's. The <select> stays, hidden, and keeps the value: the page
// reads and sets that as always, and gets its "change" event. With "multiple", more than one can be chosen.
(() => {
  const SEARCH_FROM = 9;
  const make = (tag, className, more = {}) => Object.assign(document.createElement(tag), { className, ...more });
  let count = 0;

  function upgrade(select) {
    const id = `menu-${++count}`, many = select.multiple, row = select.closest(".row"), name = row.querySelector(".name");
    const trigger = make("button", "trigger", { type: "button" }), value = make("span", "value", { id: `${id}-value` });
    const popup = make("div", "menu", { popover: "auto", id }), list = make("div", "options", { id: `${id}-list`, tabIndex: -1 });
    const search = make("input", "search", { placeholder: "Search", autocomplete: "off", spellcheck: false });
    let active = null, typed = "", typedAt = 0;
    name.id ||= `${id}-name`;
    trigger.append(value);
    trigger.popoverTargetElement = popup;
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-labelledby", `${name.id} ${value.id}`);
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-labelledby", name.id);
    if (many) list.setAttribute("aria-multiselectable", "true");
    search.setAttribute("role", "combobox");
    search.setAttribute("aria-expanded", "true");
    search.setAttribute("aria-controls", list.id);
    search.setAttribute("aria-label", "Search");
    popup.append(search, list);
    select.before(trigger);
    select.hidden = true;
    document.body.append(popup);

    const open = () => popup.matches(":popover-open");
    const field = () => (search.hidden ? list : search);
    const items = () => [...list.querySelectorAll('[role="option"]')];

    function label() {
      const chosen = [...select.selectedOptions].map((option) => option.text);
      value.textContent = chosen.length > 1 ? `${chosen.length} chosen` : chosen[0] ?? select.dataset.none ?? "";
      trigger.title = chosen.length > 1 ? chosen.join(", ") : "";
      trigger.classList.toggle("empty", many ? !chosen.length : !select.value);
      trigger.disabled = select.disabled;
    }

    function point(item, scroll = true) {
      active?.classList.remove("active");
      active = item ?? null;
      active?.classList.add("active");
      if (active) field().setAttribute("aria-activedescendant", active.id); else field().removeAttribute("aria-activedescendant");
      if (scroll) active?.scrollIntoView({ block: "nearest" });
    }

    function marks() {
      for (const item of items()) item.setAttribute("aria-selected", String(select.options[item.dataset.index].selected));
    }

    function draw() {
      const at = active?.dataset.index, words = search.hidden ? [] : search.value.toLowerCase().split(/\s+/).filter(Boolean);
      const found = [...select.options].filter((option) => words.every((word) => option.text.toLowerCase().includes(word)));
      list.replaceChildren(...found.map((option) => {
        const item = make("div", "option", { id: `${id}-${option.index}` });
        item.setAttribute("role", "option");
        item.dataset.index = option.index;
        item.append(make("span", "", { textContent: option.text }));
        return item;
      }));
      if (!found.length) list.append(make("p", "none", { textContent: words.length ? "Nothing found" : "Nothing to choose from" }));
      marks();
      point(items().find((item) => item.dataset.index === at) ?? (words.length ? items()[0] : items().find((item) => item.ariaSelected === "true") ?? items()[0]));
    }

    function place() {
      const box = trigger.getBoundingClientRect(), gap = 4, edge = 8;
      popup.style.minWidth = `${box.width}px`;
      const below = innerHeight - box.bottom - gap - edge, above = box.top - gap - edge;
      popup.style.maxHeight = "320px";
      const up = popup.offsetHeight > below && above > below;
      popup.style.maxHeight = `${Math.max(96, Math.min(320, up ? above : below))}px`;
      popup.style.left = `${Math.max(edge, Math.min(box.left, innerWidth - popup.offsetWidth - edge))}px`;
      popup.style.top = `${up ? box.top - gap - popup.offsetHeight : box.bottom + gap}px`;
    }

    function choose(item) {
      if (!item) return;
      const option = select.options[item.dataset.index];
      const same = !many && option.selected;
      if (many) option.selected = !option.selected; else { select.selectedIndex = option.index; popup.hidePopover(); trigger.focus(); }
      marks();
      label();
      if (!same) select.dispatchEvent(new Event("change", { bubbles: true }));
    }

    popup.addEventListener("beforetoggle", (event) => {
      if (event.newState !== "open") return;
      search.hidden = select.options.length < SEARCH_FROM;
      search.value = ""; active = null; typed = "";
      draw();
    });
    popup.addEventListener("toggle", () => {
      trigger.setAttribute("aria-expanded", String(open()));
      if (!open()) return;
      place();
      field().focus({ preventScroll: true });
      point(active);
    });
    search.addEventListener("input", () => { active = null; draw(); });
    list.addEventListener("click", (event) => choose(event.target.closest('[role="option"]')));
    list.addEventListener("pointermove", (event) => { const item = event.target.closest('[role="option"]'); if (item && item !== active) point(item, false); });
    // Keep the letters going to the search box after a click in the list.
    list.addEventListener("mousedown", (event) => event.preventDefault());
    trigger.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); popup.showPopover(); }
    });
    popup.addEventListener("keydown", (event) => {
      const all = items(), at = all.indexOf(active), key = event.key, searching = !search.hidden;
      event.stopPropagation(); // Escape closes this menu, not the settings.
      const go = (index) => { event.preventDefault(); point(all[Math.max(0, Math.min(all.length - 1, index))]); };
      if (key === "ArrowDown") go(at + 1);
      else if (key === "ArrowUp") go(at - 1);
      else if (key === "Home" && !searching) go(0);
      else if (key === "End" && !searching) go(all.length - 1);
      else if (key === "Enter" || (key === " " && !searching)) { event.preventDefault(); choose(active); }
      else if (key === "Escape" || key === "Tab") { event.preventDefault(); popup.hidePopover(); trigger.focus(); }
      else if (!searching && key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
        typed = (event.timeStamp - typedAt < 700 ? typed : "") + key.toLowerCase(); typedAt = event.timeStamp;
        point(all.find((item) => item.textContent.toLowerCase().startsWith(typed)) ?? active);
      }
    });
    // A click on the text beside it only goes to the menu, like it does for a <select>.
    row.addEventListener("click", (event) => { if (event.target.closest("label") && !trigger.contains(event.target)) { event.preventDefault(); trigger.focus(); } });
    addEventListener("scroll", (event) => {
      if (!open() || popup.contains(event.target)) return;
      const box = trigger.getBoundingClientRect();
      if (box.bottom < 0 || box.top > innerHeight) popup.hidePopover(); else place();
    }, true);
    addEventListener("resize", () => { if (open()) place(); });

    // The page sets the value and the options without an event.
    const own = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
    Object.defineProperty(select, "value", { get() { return own.get.call(this); }, set(to) { own.set.call(this, to); label(); if (open()) marks(); } });
    new MutationObserver(() => { label(); if (open()) draw(); }).observe(select, { childList: true, attributes: true, attributeFilter: ["disabled"] });
    label();
  }

  for (const select of document.querySelectorAll(".select select")) upgrade(select);
})();
