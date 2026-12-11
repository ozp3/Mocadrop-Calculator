/** Sliding glass indicator behind the active / hovered nav link. */
export function initNavIndicator(): void {
  const nav = document.querySelector<HTMLElement>(".nav");
  const indicator = nav?.querySelector<HTMLElement>(".nav-indicator");
  if (!nav || !indicator) return;
  const links = Array.from(nav.querySelectorAll<HTMLAnchorElement>(".nav-link"));
  const active = links.find((a) => a.classList.contains("is-active"));

  const moveTo = (link: HTMLElement | undefined): void => {
    if (!link) {
      indicator.style.opacity = "0";
      return;
    }
    indicator.style.opacity = "1";
    indicator.style.width = `${link.offsetWidth}px`;
    indicator.style.height = `${link.offsetHeight}px`;
    indicator.style.transform = `translate(${link.offsetLeft}px, ${link.offsetTop}px)`;
  };

  links.forEach((link) => {
    link.addEventListener("pointerenter", () => moveTo(link));
    link.addEventListener("focus", () => moveTo(link));
  });
  nav.addEventListener("pointerleave", () => moveTo(active));
  nav.addEventListener("focusout", () => moveTo(active));
  window.addEventListener("resize", () => moveTo(active));
  // Wait one frame so fonts/layout settle before measuring.
  requestAnimationFrame(() => {
    indicator.classList.add("no-anim");
    moveTo(active);
    requestAnimationFrame(() => indicator.classList.remove("no-anim"));
  });
}
