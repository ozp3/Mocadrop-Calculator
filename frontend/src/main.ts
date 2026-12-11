import "./styles/main.css";
import { LiquidGlass } from "./liquid-glass";
import { initAccordions } from "./ui/accordion";
import { initReveal } from "./ui/reveal";
import { initNavIndicator } from "./ui/nav";
import { initPointerFx } from "./ui/pointer-fx";

function boot(): void {
  // Keep the page at the top on reload, as before.
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";

  new LiquidGlass();
  initAccordions();
  initReveal();
  initNavIndicator();
  initPointerFx();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot, { once: true });
} else {
  boot();
}
