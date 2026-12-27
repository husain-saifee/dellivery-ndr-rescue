/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          "DM Sans",
          "Noto Sans Devanagari",
          "Noto Sans Tamil",
          "system-ui",
          "sans-serif",
        ],
        display: [
          "Bricolage Grotesque",
          "Noto Sans Devanagari",
          "Noto Sans Tamil",
          "system-ui",
          "sans-serif",
        ],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        canopy: {
          DEFAULT: "#0f3328",
          mid: "#1a4d3d",
          hover: "#143f32",
          soft: "#e4efe9",
          ink: "#0d241c",
        },
        marigold: {
          DEFAULT: "#c47606",
          bright: "#f5b041",
          dark: "#9c5b04",
          soft: "#fef5e3",
          border: "#f3d08a",
        },
        ops: {
          DEFAULT: "#0f3328",
          dark: "#0a241c",
          soft: "#e4efe9",
        },
        rescue: {
          DEFAULT: "#0c5e42",
          dot: "#17b279",
          soft: "#e6f6ef",
          border: "#9fdcc2",
        },
        amberwarn: {
          DEFAULT: "#945207",
          dot: "#f0a429",
          soft: "#fef6e4",
          border: "#f2cf88",
        },
        crimson: {
          DEFAULT: "#9e2a2b",
          dot: "#dc4a4a",
          soft: "#fdeeee",
          border: "#f4b8b8",
        },
      },
    },
  },
  plugins: [],
};
