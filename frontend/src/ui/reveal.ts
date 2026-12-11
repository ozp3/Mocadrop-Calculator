/** Staggered fade-in-up for `.reveal` elements as they enter the viewport. */
/** The CSS failsafe shows hidden content after ~2 s if this never runs. */
const FAILSAFE_MS = 1800;

export function initReveal(): void {
  const root = document.documentElement;
  const items = Array.from(document.querySelectorAll<HTMLElement>(".reveal"));
  items.forEach((el, i) => el.style.setProperty("--i", String(Math.min(i, 8))));

  // Script arrived late (slow network) or no IntersectionObserver: content is
  // already shown by the failsafe, so do not hide and re-animate it.
  if (performance.now() > FAILSAFE_MS || !("IntersectionObserver" in window)) {
    root.classList.add("reveal-instant", "reveal-ready");
    return;
  }
  const io = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          io.unobserve(entry.target);
        }
      }
    },
    { rootMargin: "0px 0px -5% 0px" },
  );
  items.forEach((el) => io.observe(el));
  root.classList.add("reveal-ready");
}
