// A record head owns its controls. Package data selects keys, never executable code.
var shellShortcuts = (function () {
  const icons = {
    web: "M10 3 12.5 10 19 12.5 12.5 15 10 22 7.5 15 1 12.5 7.5 10Z M19 1 20 4 23 5 20 6 19 9 18 6 15 5 18 4Z",
    more: "M4 12h.2M12 12h.2M20 12h.2",
    link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2",
    industry: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM3 12h18M12 3q-8 9 0 18 8-9 0-18Z",
    configure: "M3 7h3m5 0h10M3 17h10m5 0h3M6 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M13 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0"
  };
  function render({doc, el, glyph, words, items, commands}) {
    const host = el("div", "shell-shortcuts");
    const group = host.appendChild(el("div", "shell-shortcut-group"));
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", words.shortcut_group);
    const menu = el("div", "shell-shortcut-menu");
    menu.popover = "auto";
    const status = host.appendChild(el("span", "shell-shortcut-status"));
    status.setAttribute("role", "status");
    const controls = [];
    function button(key, expanded) {
      const label = words["shortcut_" + key];
      const b = el("button", "shell-shortcut");
      b.type = "button";
      b.setAttribute("aria-label", label);
      b.title = label;
      const icon = glyph([icons[key]], 24);
      icon.setAttribute("stroke-width", key === "more" ? "3.5" : "1.7");
      b.appendChild(icon);
      if (expanded) b.appendChild(el("span", null, label));
      return b;
    }
    const seen = new Set();
    for (const {key, place} of items) {
      if (!Object.hasOwn(commands,key) || seen.has(key) || !["primary","more"].includes(place)) continue;
      seen.add(key);
      const cmd = commands[key], b = button(key, place === "more");
      if (cmd.hint) b.title += " · " + cmd.hint;
      if (cmd.scope) {
        b.appendChild(el("span", null, cmd.scope));
        b.setAttribute("aria-label", b.title);
      }
      b.onclick = () => {
        if (menu.matches(":popover-open")) menu.hidePopover();
        cmd.run();
      };
      if (cmd.async) controls.push(b);
      (place === "more" ? menu : group).appendChild(b);
    }
    if (!seen.size) return null;
    if (menu.childElementCount) {
      const more = group.appendChild(button("more"));
      more.popoverTargetElement = menu;
      group.appendChild(menu);
      menu.addEventListener("beforetoggle", event => {
        if (event.newState !== "open") return;
        const r = more.getBoundingClientRect(), win = doc.defaultView;
        menu.style.left = Math.max(8,Math.min(win.innerWidth-256,r.left))+"px";
        menu.style.top = Math.max(8,Math.min(win.innerHeight-188,r.bottom+6))+"px";
      });
    }
    return {host, status, busy(on) {
      for (const b of controls) b.disabled = on;
      group.setAttribute("aria-busy", String(on));
    }};
  }
  return {render};
})();
