// "Are you sure?" for risky buttons. Put data-confirm="Your question" on a <form>
// or on one <button> inside it. Cancel in the dialog and nothing is sent.
// (Forms that use hx-post use htmx's own hx-confirm instead.)
document.addEventListener("submit", function (event) {
  var button = event.submitter;
  var question = (button && button.dataset.confirm) || event.target.dataset.confirm;
  if (question && !window.confirm(question)) {
    event.preventDefault();
  }
});
