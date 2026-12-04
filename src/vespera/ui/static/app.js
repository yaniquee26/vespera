// Every request htmx sends carries Studio's per-process token (docs/adr/0004).
document.addEventListener("htmx:configRequest", (event) => {
  const token = document.querySelector('meta[name="csrf-token"]');
  if (token) {
    event.detail.headers["X-CSRF-Token"] = token.content;
  }
});

// A Copy button on every command snippet, so a command shown in Studio goes into a terminal or CI
// file without selecting it by hand. Added here, not in the pages: Studio has no inline scripts.
function addCopyButtons(root) {
  root.querySelectorAll("code.snippet").forEach((snippet) => {
    if (snippet.parentElement.classList.contains("snippet-wrap")) {
      return;
    }
    const wrap = document.createElement("div");
    wrap.className = "snippet-wrap";
    snippet.replaceWith(wrap);
    wrap.appendChild(snippet);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "copy";
    button.textContent = "Copy";
    button.setAttribute("aria-label", "Copy the command");
    button.dataset.testid = "copy";
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(snippet.textContent.trim());
        button.textContent = "Copied";
        button.classList.add("done");
      } catch {
        window.getSelection().selectAllChildren(snippet); // no clipboard access: select it instead
        button.textContent = "Press Ctrl+C";
      }
      setTimeout(() => {
        button.textContent = "Copy";
        button.classList.remove("done");
      }, 1600);
    });
    wrap.appendChild(button);
  });
}

document.addEventListener("DOMContentLoaded", () => addCopyButtons(document));
document.addEventListener("htmx:afterSettle", (event) => addCopyButtons(event.detail.elt));
