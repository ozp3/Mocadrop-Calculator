/** Soft cursor glow (desktop only) and a ripple on button presses. */
export function initPointerFx(): void {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const fine = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  const glow = document.querySelector<HTMLElement>(".cursor-glow");

  if (glow && fine && !reduce) {
    let x = 0;
    let y = 0;
    let frame = 0;
    window.addEventListener(
      "pointermove",
      (e) => {
        x = e.clientX;
        y = e.clientY;
        if (frame) return;
        frame = requestAnimationFrame(() => {
          frame = 0;
          glow.style.transform = `translate3d(${x}px, ${y}px, 0)`;
          glow.classList.add("is-on");
        });
      },
      { passive: true },
    );
    document.addEventListener("pointerleave", () => glow.classList.remove("is-on"));
  }

  if (reduce) return;
  document.addEventListener("pointerdown", (e) => {
    const target = e.target instanceof Element ? e.target.closest<HTMLElement>(".btn") : null;
    if (!target) return;
    const rect = target.getBoundingClientRect();
    const ripple = document.createElement("span");
    ripple.className = "ripple";
    ripple.setAttribute("aria-hidden", "true");
    ripple.style.left = `${e.clientX - rect.left}px`;
    ripple.style.top = `${e.clientY - rect.top}px`;
    target.append(ripple);
    ripple.addEventListener("animationend", () => ripple.remove(), { once: true });
  });
}
