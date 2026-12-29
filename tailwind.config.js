// Tells Tailwind which files to scan for class names (it only keeps the classes you use).
// The colours have names for what they mean. Why they are what they are: DESIGN.md.
module.exports = {
  content: ["./templates/**/*.html", "./apps/**/*.py"],
  theme: {
    extend: {
      colors: {
        brand: "var(--brand)",   // the company's colour, or the default in input.css
        ink: "#1c2624",          // text
        muted: "#53605c",        // less important text, still easy to read
        page: "#f2f5f3",         // behind everything
        line: "#d6dcd9",         // borders between things
        field: "#7f8b87",        // borders of what you can type in or press
        good: { DEFAULT: "#1d6338", soft: "#e2f1e6" },
        warn: { DEFAULT: "#744600", soft: "#fbedcb" },
        bad: { DEFAULT: "#a01d1d", soft: "#fbe7e5" },
      },
      borderColor: { DEFAULT: "#d6dcd9" },
      borderRadius: { DEFAULT: "4px" },
      fontFamily: { sans: ["Public Sans", "Segoe UI", "system-ui", "sans-serif"] },
    },
  },
  plugins: [],
};
