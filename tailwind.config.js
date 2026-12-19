/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./templates/**/*.html",
    "./static/js/**/*.js",
    "./campuscomp/**/*.py"
  ],
  theme: {
    extend: {
      colors: {
        canvas: "#F4F7F2",
        ink: "#18251F",
        moss: {
          50: "#F1F7F2",
          100: "#E0EFE2",
          200: "#C3DFC8",
          300: "#9BC8A4",
          400: "#6DAD7C",
          500: "#4B8F5C",
          600: "#35764A",
          700: "#2A603C",
          800: "#244D33",
          900: "#1E3F2B"
        },
        sand: {
          50: "#FCF8F1",
          100: "#F7EFDF",
          200: "#EADABD",
          300: "#DBC396",
          400: "#C8A76A",
          500: "#B68A49",
          600: "#9D7138"
        }
      },
      fontFamily: {
        sans: [
          '"Noto Sans SC"',
          '"PingFang SC"',
          '"Microsoft YaHei"',
          "system-ui",
          "sans-serif"
        ],
        mono: [
          '"JetBrains Mono"',
          '"Cascadia Code"',
          "Consolas",
          "monospace"
        ]
      }
    }
  },
  plugins: []
};
