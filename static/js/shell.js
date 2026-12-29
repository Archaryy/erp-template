// The menu button on a phone, and the row of pages under the tabs.
document.addEventListener("DOMContentLoaded", function () {
  var button = document.getElementById("nav-toggle");
  var menu = document.getElementById("nav-menu");
  function show(open) {
    menu.classList.toggle("hidden", !open);
    button.setAttribute("aria-expanded", open);
  }
  if (button) {
    button.addEventListener("click", function () { show(menu.classList.contains("hidden")); });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && button.getAttribute("aria-expanded") === "true") { show(false); button.focus(); }
    });
  }
  // On a phone the row can be wider than the screen: start with the open page in view.
  var row = document.querySelector(".subnav");
  var here = row && row.querySelector("[aria-current]");
  if (here) row.scrollLeft = here.offsetLeft - row.offsetLeft - 24;
});
