/** Shows/hides an info panel and keeps the trigger's aria-expanded in sync. */
export function toggleInfo(id: string): void {
  const content = document.getElementById(id);
  if (!content) return;
  const open = content.classList.toggle("show");
  document.querySelectorAll<HTMLElement>(`[data-toggle-info="${CSS.escape(id)}"]`).forEach((btn) => {
    btn.setAttribute("aria-expanded", String(open));
  });
}

export function initAccordions(): void {
  document.querySelectorAll<HTMLElement>("[data-toggle-info]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset["toggleInfo"];
      if (id) toggleInfo(id);
    });
  });
}
