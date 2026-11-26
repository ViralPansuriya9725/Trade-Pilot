"use client";

import { useEffect, useState } from "react";

export type Theme = "light" | "dark";
const KEY = "tp_theme";
const EVENT = "tp-theme";

/** The theme now on the page (set before first paint by the script in layout.tsx). */
export function currentTheme(): Theme {
  if (typeof document === "undefined") return "light";
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

export function setTheme(t: Theme) {
  document.documentElement.classList.toggle("dark", t === "dark");
  try {
    window.localStorage.setItem(KEY, t);
  } catch {}
  window.dispatchEvent(new Event(EVENT));
}

/** Current theme, re-rendering whenever it is switched. */
export function useTheme(): Theme {
  const [t, setT] = useState<Theme>("light");
  useEffect(() => {
    const on = () => setT(currentTheme());
    on();
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  return t;
}

/** lightweight-charts colours for each theme. */
export function chartTheme(t: Theme) {
  return t === "dark"
    ? { layout: { background: { color: "#131722" }, textColor: "#d1d4dc" },
        grid: { vertLines: { color: "#1e222d" }, horzLines: { color: "#1e222d" } },
        timeScale: { borderColor: "#2a2e39" }, rightPriceScale: { borderColor: "#2a2e39" } }
    : { layout: { background: { color: "#ffffff" }, textColor: "#131722" },
        grid: { vertLines: { color: "#f0f3fa" }, horzLines: { color: "#f0f3fa" } },
        timeScale: { borderColor: "#e0e3eb" }, rightPriceScale: { borderColor: "#e0e3eb" } };
}

/** Inline script for <head>: applies the saved theme before the page paints (light by default). */
export const THEME_BOOT = `try{if(localStorage.getItem("${KEY}")==="dark")document.documentElement.classList.add("dark")}catch(e){}`;
