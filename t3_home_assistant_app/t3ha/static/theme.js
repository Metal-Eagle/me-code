"use strict";
// Takes over the colours and letters of T3 Code when the settings page is shown inside it.
(() => {
  const VARIABLES = [
    "background",
    "foreground",
    "card",
    "muted",
    "muted-foreground",
    "border",
    "input",
    "primary",
    "primary-foreground",
    "accent",
    "destructive",
    "ring",
    "popover",
    "font-sans",
  ];

  /** T3 Code's page around this one, or null when this page is shown on its own. */
  function findT3Code() {
    try {
      return window.parent !== window && window.parent.__t3 ? window.parent.document : null;
    } catch {
      return null; // The page around it is from somewhere else.
    }
  }

  const t3 = findT3Code();
  if (!t3) return;

  function takeColours() {
    const from = window.parent.getComputedStyle(t3.documentElement);
    const to = document.documentElement.style;
    for (const name of VARIABLES) {
      const value = from.getPropertyValue(`--${name}`).trim();
      if (value) to.setProperty(`--${name}`, value);
    }
    to.colorScheme = t3.documentElement.classList.contains("dark") ? "dark" : "light";
  }

  function takeFonts() {
    const fonts = [];
    for (const sheet of t3.styleSheets) {
      try {
        for (const rule of sheet.cssRules) {
          if (rule instanceof window.parent.CSSFontFaceRule) fonts.push(rule.cssText);
        }
      } catch {
        // A style sheet from somewhere else can't be read.
      }
    }
    const own = new CSSStyleSheet();
    own.replaceSync(fonts.join("\n"));
    document.adoptedStyleSheets = [own];
  }

  takeColours();
  new MutationObserver(takeColours).observe(t3.documentElement, {
    attributes: true,
    attributeFilter: ["class", "style", "data-theme"],
  });
  takeFonts();
})();
