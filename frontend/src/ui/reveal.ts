/** Staggered fade-in-up for `.reveal` elements as they enter the viewport. */
export function initReveal(): void {
  const items = Array.from(document.querySelectorAll<HTMLElement>(".reveal"));
  items.forEach((el, i) => el.style.setProperty("--i", String(Math.min(i, 8))));

  if (!("IntersectionObserver" in window)) {
    items.forEach((el) => el.classList.add("is-visible"));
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
}
