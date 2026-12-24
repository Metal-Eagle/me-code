// Takes over the colours and letters of T3 Code when this page is shown inside it.
(() => {
  let host;
  try { host = window.parent !== window && window.parent.__t3 ? window.parent.document : null; } catch { host = null; }
  if (!host) return;
  const NAMES = ["background", "foreground", "card", "muted", "muted-foreground", "border", "input", "primary", "primary-foreground", "accent", "destructive", "ring", "popover", "font-sans"];
  const root = document.documentElement, from = host.documentElement;
  const take = () => {
    const style = window.parent.getComputedStyle(from);
    for (const name of NAMES) { const value = style.getPropertyValue(`--${name}`).trim(); if (value) root.style.setProperty(`--${name}`, value); }
    root.style.colorScheme = from.classList.contains("dark") ? "dark" : "light";
  };
  take();
  new MutationObserver(take).observe(from, { attributes: true, attributeFilter: ["class", "style", "data-theme"] });
  const fonts = [];
  for (const sheet of host.styleSheets) {
    try { for (const rule of sheet.cssRules) if (rule instanceof window.parent.CSSFontFaceRule) fonts.push(rule.cssText); } catch { /* Not T3 Code's own. */ }
  }
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(fonts.join("\n"));
  document.adoptedStyleSheets = [sheet];
})();
