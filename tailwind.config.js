// Tells Tailwind which files to scan for class names (it only keeps the classes you use).
module.exports = {
  content: ["./templates/**/*.html", "./apps/**/*.py"],
  theme: { extend: {} },
  plugins: [],
};
