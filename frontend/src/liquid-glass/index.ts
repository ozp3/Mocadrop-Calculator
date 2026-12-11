/**
 * Liquid Glass for plain DOM elements.
 *
 * The SVG filter chain (per-channel displacement for chromatic aberration,
 * edge-masked composite), the masked gradient border layers and the elastic
 * pointer response are ported from liquid-glass-react
 * (https://github.com/rdev/liquid-glass-react, src/index.tsx, MIT,
 * Copyright 2025 Max Rovensky). See THIRD_PARTY_NOTICES.md.
 *
 * Usage: add `class="lg"` and `data-lg="pill" | "card"` to an element.
 * Refraction (SVG displacement of the backdrop) only renders in Chromium;
 * Safari and Firefox get blur + saturation glass, and browsers without
 * backdrop-filter get a solid translucent fill (handled in CSS).
 */
import { createDisplacementMap } from "./displacement";

export type GlassKind = "pill" | "card";

export interface GlassOptions {
  displacementScale: number;
  aberration: number;
  blurPx: number;
  saturation: number;
  elasticity: number;
}

export const PRESETS: Readonly<Record<GlassKind, GlassOptions>> = {
  pill: { displacementScale: 56, aberration: 2, blurPx: 6, saturation: 160, elasticity: 0.16 },
  card: { displacementScale: 26, aberration: 1.2, blurPx: 18, saturation: 150, elasticity: 0 },
};

const SVG_NS = "http://www.w3.org/2000/svg";
const ACTIVATION_ZONE = 200;

interface GlassItem {
  el: HTMLElement;
  opts: GlassOptions;
  filterId: string;
  feImage: SVGFEImageElement | null;
  width: number;
  height: number;
}

/** Chromium is the only engine that renders SVG filters on backdrop content. */
export function supportsRefraction(): boolean {
  const uaData = (navigator as Navigator & { userAgentData?: { brands: { brand: string }[] } }).userAgentData;
  return Boolean(uaData?.brands.some((b) => /Chromium/i.test(b.brand)));
}

const prefersReducedMotion = (): boolean => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const finePointer = (): boolean => window.matchMedia("(hover: hover) and (pointer: fine)").matches;

function svgEl<K extends keyof SVGElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | number>,
): SVGElementTagNameMap[K] {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  return node;
}

function channelMatrix(r: number, g: number, b: number): string {
  return `${r} 0 0 0 0  0 ${g} 0 0 0  0 0 ${b} 0 0  0 0 0 1 0`;
}

function buildFilter(id: string, o: GlassOptions): { filter: SVGFilterElement; feImage: SVGFEImageElement } {
  const filter = svgEl("filter", {
    id,
    x: "-35%",
    y: "-35%",
    width: "170%",
    height: "170%",
    "color-interpolation-filters": "sRGB",
  });
  const feImage = svgEl("feImage", { x: 0, y: 0, width: 1, height: 1, result: "MAP", preserveAspectRatio: "none" });
  filter.append(feImage);

  filter.append(
    svgEl("feColorMatrix", {
      in: "MAP",
      type: "matrix",
      values: "0.3 0.3 0.3 0 0  0.3 0.3 0.3 0 0  0.3 0.3 0.3 0 0  0 0 0 1 0",
      result: "EDGE_INTENSITY",
    }),
  );
  const edgeMask = svgEl("feComponentTransfer", { in: "EDGE_INTENSITY", result: "EDGE_MASK" });
  edgeMask.append(svgEl("feFuncA", { type: "discrete", tableValues: `0 ${o.aberration * 0.05} 1` }));
  filter.append(edgeMask);
  filter.append(svgEl("feOffset", { in: "SourceGraphic", dx: 0, dy: 0, result: "CENTER" }));

  const channels: [string, number, [number, number, number]][] = [
    ["RED", 1, [1, 0, 0]],
    ["GREEN", 1 - o.aberration * 0.05, [0, 1, 0]],
    ["BLUE", 1 - o.aberration * 0.1, [0, 0, 1]],
  ];
  for (const [name, factor, [r, g, b]] of channels) {
    filter.append(
      svgEl("feDisplacementMap", {
        in: "SourceGraphic",
        in2: "MAP",
        scale: o.displacementScale * factor,
        xChannelSelector: "R",
        yChannelSelector: "B",
        result: `${name}_D`,
      }),
      svgEl("feColorMatrix", { in: `${name}_D`, type: "matrix", values: channelMatrix(r, g, b), result: `${name}_C` }),
    );
  }
  filter.append(
    svgEl("feBlend", { in: "GREEN_C", in2: "BLUE_C", mode: "screen", result: "GB" }),
    svgEl("feBlend", { in: "RED_C", in2: "GB", mode: "screen", result: "RGB" }),
    svgEl("feGaussianBlur", { in: "RGB", stdDeviation: Math.max(0.1, 0.5 - o.aberration * 0.1), result: "RGB_SOFT" }),
    svgEl("feComposite", { in: "RGB_SOFT", in2: "EDGE_MASK", operator: "in", result: "EDGE_AB" }),
  );
  const inverted = svgEl("feComponentTransfer", { in: "EDGE_MASK", result: "INV_MASK" });
  inverted.append(svgEl("feFuncA", { type: "table", tableValues: "1 0" }));
  filter.append(
    inverted,
    svgEl("feComposite", { in: "CENTER", in2: "INV_MASK", operator: "in", result: "CENTER_CLEAN" }),
    svgEl("feComposite", { in: "EDGE_AB", in2: "CENTER_CLEAN", operator: "over" }),
  );
  return { filter, feImage };
}

function addLayer(el: HTMLElement, className: string): HTMLSpanElement {
  const span = document.createElement("span");
  span.className = `lg-layer ${className}`;
  span.setAttribute("aria-hidden", "true");
  el.prepend(span);
  return span;
}

export class LiquidGlass {
  private readonly items: GlassItem[] = [];
  private readonly defs: SVGDefsElement;
  private readonly refraction = supportsRefraction();
  private pointer: Vec | null = null;
  private frame = 0;
  private counter = 0;

  constructor() {
    const svg = svgEl("svg", { width: 0, height: 0, "aria-hidden": "true", focusable: "false" });
    svg.classList.add("lg-defs");
    this.defs = svgEl("defs", {});
    svg.append(this.defs);
    document.body.append(svg);
    document.documentElement.classList.toggle("lg-refraction", this.refraction);

    const ro =
      "ResizeObserver" in window
        ? new ResizeObserver((entries) => {
            for (const entry of entries) {
              const item = this.items.find((it) => it.el === entry.target);
              if (item) this.resize(item);
            }
          })
        : null;
    if (!ro) window.addEventListener("resize", () => this.items.forEach((it) => this.resize(it)));
    document.querySelectorAll<HTMLElement>("[data-lg]").forEach((el) => {
      const item = this.mount(el);
      ro?.observe(el);
      this.resize(item);
    });

    if (finePointer() && !prefersReducedMotion()) {
      window.addEventListener(
        "pointermove",
        (e) => {
          this.pointer = { x: e.clientX, y: e.clientY };
          this.schedule();
        },
        { passive: true },
      );
      document.addEventListener("pointerleave", () => {
        this.pointer = null;
        this.schedule();
      });
    }
  }

  private mount(el: HTMLElement): GlassItem {
    const kind: GlassKind = el.dataset["lg"] === "card" ? "card" : "pill";
    const opts = PRESETS[kind];
    const filterId = `lg-filter-${++this.counter}`;
    el.classList.add("lg", `lg--${kind}`);
    el.style.setProperty("--lg-blur", `${opts.blurPx}px`);
    el.style.setProperty("--lg-sat", `${opts.saturation}%`);

    // Bare text nodes cannot be stacked above the glass layers; wrap them.
    for (const node of Array.from(el.childNodes)) {
      if (node.nodeType === Node.TEXT_NODE && node.textContent?.trim()) {
        const span = document.createElement("span");
        span.className = "lg-text";
        node.replaceWith(span);
        span.append(node);
      }
    }

    // Layers are prepended, so add them in reverse visual order.
    if (kind === "pill") addLayer(el, "lg-sheen");
    addLayer(el, "lg-edge lg-edge--overlay");
    addLayer(el, "lg-edge lg-edge--screen");
    const warp = addLayer(el, "lg-warp");

    let feImage: SVGFEImageElement | null = null;
    if (this.refraction) {
      const built = buildFilter(filterId, opts);
      this.defs.append(built.filter);
      feImage = built.feImage;
      warp.style.setProperty("--lg-filter", `url(#${filterId})`);
    }
    const item: GlassItem = { el, opts, filterId, feImage, width: 0, height: 0 };
    this.items.push(item);
    return item;
  }

  private resize(item: GlassItem): void {
    const { offsetWidth: w, offsetHeight: h } = item.el;
    if (w === item.width && h === item.height) return;
    item.width = w;
    item.height = h;
    if (!item.feImage || w === 0 || h === 0) return;
    item.feImage.setAttribute("width", String(w));
    item.feImage.setAttribute("height", String(h));
    const url = createDisplacementMap(w, h);
    item.feImage.setAttribute("href", url);
    item.feImage.setAttributeNS("http://www.w3.org/1999/xlink", "xlink:href", url);
  }

  private schedule(): void {
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      this.update();
    });
  }

  /** Pointer-driven highlight angle and (for pills) elastic stretch. */
  private update(): void {
    const p = this.pointer;
    for (const item of this.items) {
      const { el, opts } = item;
      const rect = el.getBoundingClientRect();
      if (!p || rect.bottom < 0 || rect.top > window.innerHeight) {
        this.reset(el);
        continue;
      }
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const dx = p.x - cx;
      const dy = p.y - cy;
      const ex = Math.max(0, Math.abs(dx) - rect.width / 2);
      const ey = Math.max(0, Math.abs(dy) - rect.height / 2);
      const edgeDistance = Math.hypot(ex, ey);
      const fade = edgeDistance > ACTIVATION_ZONE ? 0 : 1 - edgeDistance / ACTIVATION_ZONE;

      const mx = Math.max(-100, Math.min(100, (dx / rect.width) * 100));
      const my = Math.max(-100, Math.min(100, (dy / rect.height) * 100));
      el.style.setProperty("--lg-angle", `${135 + mx * 1.2 * fade}deg`);
      el.style.setProperty("--lg-a1", (0.12 + Math.abs(mx) * 0.008 * fade).toFixed(3));
      el.style.setProperty("--lg-a2", (0.4 + Math.abs(mx) * 0.012 * fade).toFixed(3));
      el.style.setProperty("--lg-p1", `${Math.max(10, 33 + my * 0.3 * fade)}%`);
      el.style.setProperty("--lg-p2", `${Math.min(90, 66 + my * 0.4 * fade)}%`);
      el.style.setProperty("--lg-hx", `${((p.x - rect.left) / rect.width) * 100}%`);
      el.style.setProperty("--lg-hy", `${((p.y - rect.top) / rect.height) * 100}%`);

      if (opts.elasticity > 0 && fade > 0) {
        const dist = Math.hypot(dx, dy) || 1;
        const nx = dx / dist;
        const ny = dy / dist;
        const stretch = Math.min(dist / 300, 1) * opts.elasticity * fade;
        const sx = Math.max(0.8, 1 + Math.abs(nx) * stretch * 0.3 - Math.abs(ny) * stretch * 0.15);
        const sy = Math.max(0.8, 1 + Math.abs(ny) * stretch * 0.3 - Math.abs(nx) * stretch * 0.15);
        el.style.setProperty("--lg-tx", `${(dx * opts.elasticity * 0.1 * fade).toFixed(2)}px`);
        el.style.setProperty("--lg-ty", `${(dy * opts.elasticity * 0.1 * fade).toFixed(2)}px`);
        el.style.setProperty("--lg-sx", sx.toFixed(4));
        el.style.setProperty("--lg-sy", sy.toFixed(4));
      } else if (opts.elasticity > 0) {
        this.reset(el);
      }
    }
  }

  private reset(el: HTMLElement): void {
    for (const prop of [
      "--lg-tx",
      "--lg-ty",
      "--lg-sx",
      "--lg-sy",
      "--lg-angle",
      "--lg-a1",
      "--lg-a2",
      "--lg-p1",
      "--lg-p2",
    ]) {
      el.style.removeProperty(prop);
    }
  }
}

interface Vec {
  x: number;
  y: number;
}
