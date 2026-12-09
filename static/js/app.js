
document.addEventListener("DOMContentLoaded", () => {
  const backdrop = document.querySelector("[data-modal-backdrop]");
  if (backdrop) {
    const firstField = backdrop.querySelector("select, input");
    if (firstField) firstField.focus({ preventScroll: true });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        const closeLink = backdrop.querySelector(".modal-close");
        if (closeLink) window.location.assign(closeLink.href);
      }
    });
    backdrop.addEventListener("click", (event) => {
      if (event.target === backdrop) {
        const closeLink = backdrop.querySelector(".modal-close");
        if (closeLink) window.location.assign(closeLink.href);
      }
    });
  }

  document.querySelectorAll(".flash").forEach((message) => {
    window.setTimeout(() => {
      message.style.transition = "opacity .3s ease, transform .3s ease";
      message.style.opacity = "0";
      message.style.transform = "translateY(-5px)";
      window.setTimeout(() => message.remove(), 320);
    }, 4500);
  });

  document.querySelectorAll(".check-row input[type='checkbox']").forEach((input, index) => {
    const key = `coursespace-reminder-${index}`;
    input.checked = localStorage.getItem(key) === "done";
    input.addEventListener("change", () => {
      localStorage.setItem(key, input.checked ? "done" : "todo");
    });
  });
});
