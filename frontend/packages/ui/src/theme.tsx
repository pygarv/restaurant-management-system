import { useEffect, useSyncExternalStore } from "react";
import { Moon, Sun } from "lucide-react";

export type Theme = "light" | "dark";

const KEY = "rms.theme";
const listeners = new Set<() => void>();
const query = (q: string) => (typeof window !== "undefined" && typeof window.matchMedia === "function" ? window.matchMedia(q) : null);
const media = () => query("(prefers-color-scheme: dark)");

function saved(): Theme | null {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch {
    return null;
  }
}

/** The theme in force: the saved choice, otherwise the system setting. */
export function currentTheme(): Theme {
  return saved() ?? (media()?.matches ? "dark" : "light");
}

function apply(theme: Theme) {
  const root = document.documentElement;
  root.dataset.theme = theme;
  const meta = document.querySelector('meta[name="theme-color"]');
  // The browser bar takes the page colour.
  if (meta) meta.setAttribute("content", getComputedStyle(root).getPropertyValue("--color-paper").trim() || "");
  listeners.forEach((l) => l());
}

export function setTheme(theme: Theme) {
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    /* private mode: the choice lasts for this page only */
  }
  apply(theme);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Current theme, kept in step with the system while the user has not chosen one. */
export function useTheme(): [Theme, (t: Theme) => void] {
  const theme = useSyncExternalStore(subscribe, currentTheme, () => "light" as Theme);
  useEffect(() => {
    const m = media();
    if (!m) return;
    const onChange = () => { if (!saved()) apply(currentTheme()); };
    m.addEventListener("change", onChange);
    return () => m.removeEventListener("change", onChange);
  }, []);
  return [theme, setTheme];
}

export function ThemeToggle({ className = "" }: { className?: string }) {
  const [theme, set] = useTheme();
  const next = theme === "dark" ? "light" : "dark";
  const Icon = theme === "dark" ? Sun : Moon;
  return (
    <button type="button" className={`btn btn--ghost btn--sm icon-btn theme-toggle ${className}`} aria-label={`Switch to ${next} theme`} title={`Switch to ${next} theme`} onClick={() => set(next)}>
      <Icon aria-hidden="true" />
    </button>
  );
}

/* Displacement map for the liquid glass lens. Red moves pixels sideways, green up and down;
 * the neutral centre (128, 128) leaves the middle untouched so only the rim bends. */
const MAP = `data:image/svg+xml,${encodeURIComponent(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" preserveAspectRatio="none">
    <defs>
      <linearGradient id="r" x1="0" x2="1" y1="0" y2="0"><stop offset="0" stop-color="#000"/><stop offset="1" stop-color="#f00"/></linearGradient>
      <linearGradient id="g" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#000"/><stop offset="1" stop-color="#0f0"/></linearGradient>
      <filter id="b" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="5"/></filter>
    </defs>
    <rect width="100" height="100" fill="url(#r)"/>
    <rect width="100" height="100" fill="url(#g)" style="mix-blend-mode:screen"/>
    <rect x="9" y="12" width="82" height="76" rx="14" fill="rgb(128,128,0)" filter="url(#b)"/>
  </svg>`,
)}`;

function supportsRefraction(): boolean {
  // Only Chromium applies SVG filters inside backdrop-filter; other engines keep the frosted look.
  const brands = (navigator as Navigator & { userAgentData?: { brands: { brand: string }[] } }).userAgentData?.brands ?? [];
  return brands.some((b) => b.brand === "Chromium") && !query("(prefers-reduced-transparency: reduce)")?.matches;
}

/** Defines the refraction filter once. Refraction is switched on only after the filter is in the page,
 * which avoids a flash of transparent glass on load. */
export function GlassFilter() {
  useEffect(() => {
    if (supportsRefraction()) document.documentElement.dataset.refract = "";
    return () => { delete document.documentElement.dataset.refract; };
  }, []);
  return (
    <svg className="glass-defs" aria-hidden="true" focusable="false">
      <filter id="rms-liquid" x="0" y="0" width="1" height="1" primitiveUnits="objectBoundingBox" colorInterpolationFilters="sRGB">
        <feImage href={MAP} x="0" y="0" width="1" height="1" preserveAspectRatio="none" result="map" />
        <feDisplacementMap in="SourceGraphic" in2="map" scale="0.06" xChannelSelector="R" yChannelSelector="G" />
      </filter>
    </svg>
  );
}
