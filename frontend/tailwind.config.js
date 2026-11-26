/** @type {import('tailwindcss').Config} */
// Colours come from CSS variables (src/app/globals.css) so the light / dark switch only swaps
// the variables. `white` is the strongest text colour (near-black in light mode); `onAccent`
// is always white, for text on solid red / green buttons.
const v = (name) => `rgb(var(--c-${name}) / <alpha-value>)`;
module.exports = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        white: v("strong"),
        onAccent: "#ffffff",
        background: v("background"),
        surface: v("surface"),
        surfaceBorder: v("border"),
        surfaceHover: v("hover"),
        bullish: v("bullish"),
        bullishLight: "rgb(var(--c-bullish) / 0.15)",
        bearish: v("bearish"),
        bearishLight: "rgb(var(--c-bearish) / 0.15)",
        warning: v("warning"),
        mutedText: v("muted"),
        lightText: v("text"),
      },
      fontFamily: {
        mono: ["var(--font-geist-mono)", "Menlo", "Consolas", "Courier New", "monospace"],
      },
    },
  },
  plugins: [],
};
