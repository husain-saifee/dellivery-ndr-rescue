/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          '"Plus Jakarta Sans"',
          '"Noto Sans Devanagari"',
          '"Noto Sans Tamil"',
          "system-ui",
          "sans-serif",
        ],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        canvas: "#F7F5F0",
        surface: "#FFFFFF",
        ink: "#161B22",
        muted: "#5A6572",
        hairline: "#E4DFD6",
        ops: {
          DEFAULT: "#1F4E5F",
          dark: "#163A47",
          soft: "#EAF2F4",
        },
        rescue: {
          DEFAULT: "#1B6B4A",
          soft: "#E9F6EF",
        },
        amberwarn: {
          DEFAULT: "#B85D19",
          soft: "#FDF1E6",
        },
        crimson: {
          DEFAULT: "#B42318",
          soft: "#FDECEC",
        },
        wa: {
          header: "#005C4B",
          headerDark: "#075E54",
          bg: "#EFEAE2",
          out: "#D9FDD3",
          teal: "#008069",
          canvas: "#111B21",
          panel: "#202C33",
        },
      },
    },
  },
  plugins: [],
};
