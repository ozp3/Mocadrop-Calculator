import "./styles/main.css";
import { LiquidGlass } from "./liquid-glass";
import { initAccordions } from "./ui/accordion";
import { initReveal } from "./ui/reveal";
import { initNavIndicator } from "./ui/nav";
import { initPointerFx } from "./ui/pointer-fx";

/** Runs one feature; a failure is logged and never blocks the others. */
function safely(name: string, init: () => void): void {
  try {
    init();
  } catch (error) {
    console.error(`[mocaverse-tools] ${name} failed`, error);
  }
}

function boot(): void {
  // Keep the page at the top on reload, as before.
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";

  // Reveal first: content is hidden until it runs (see .js .reveal in CSS).
  safely("reveal", initReveal);
  safely("liquid glass", () => new LiquidGlass());
  safely("accordions", initAccordions);
  safely("nav indicator", initNavIndicator);
  safely("pointer effects", initPointerFx);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot, { once: true });
} else {
  boot();
}
