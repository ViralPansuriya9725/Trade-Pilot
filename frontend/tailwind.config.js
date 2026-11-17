/** @type {import('tailwindcss').Config} */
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
        background: "#0d0f15",
        surface: "#131722",
        surfaceBorder: "#2a2e39",
        surfaceHover: "#1e222d",
        bullish: "#089981",
        bullishLight: "rgba(8, 153, 129, 0.15)",
        bearish: "#f23645",
        bearishLight: "rgba(242, 54, 69, 0.15)",
        warning: "#f59e0b",
        mutedText: "#787b86",
        lightText: "#d1d4dc",
      },
      fontFamily: {
        mono: ["var(--font-geist-mono)", "Menlo", "Consolas", "Courier New", "monospace"],
      },
    },
  },
  plugins: [],
};
