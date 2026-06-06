/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Financial-terminal dark palette (方向 A): deep charcoal, cool grays,
        // green/red for up/down, a restrained cyan accent.
        term: {
          bg: "#0a0c0f",        // near-black base
          panel: "#11151b",     // panels / sidebar
          panel2: "#171c24",    // raised surfaces
          border: "#222a35",
          text: "#dfe5ec",
          muted: "#7d8896",
          faint: "#4a5562",
          accent: "#3ba3ff",    // links / focus
          up: "#26d07c",        // 涨 / bullish
          down: "#f6465d",      // 跌 / bearish
          flat: "#9aa4b2",      // 平 / neutral
          warn: "#e8b339",
        },
      },
      fontFamily: {
        // Distinctive but professional: grotesk display + monospace numerals.
        sans: ['"Space Grotesk"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
