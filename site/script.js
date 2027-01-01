// Copy controls are an enhancement; the commands remain selectable without JS.
if (window.isSecureContext && navigator.clipboard?.writeText) {
  const status = document.getElementById("copy-status");
  document.querySelectorAll("[data-copy]").forEach((button) => {
    const target = document.getElementById(button.dataset.copy);
    if (!target) return;
    button.hidden = false;
    let resetTimer;
    button.addEventListener("click", async () => {
      clearTimeout(resetTimer);
      try {
        await navigator.clipboard.writeText(target.textContent);
        button.textContent = "Copied!";
        status.textContent = "Copied to clipboard.";
      } catch {
        button.textContent = "Select text";
        status.textContent = "Clipboard access is unavailable. Select the command text to copy it.";
      }
      resetTimer = setTimeout(() => {
        button.textContent = "Copy";
        status.textContent = "";
      }, 3000);
    });
  });
}

// Scrollable code samples can also be reached with the keyboard when they overflow.
function updateCodeFocus() {
  document.querySelectorAll("pre").forEach((block) => {
    if (block.scrollWidth > block.clientWidth) {
      block.tabIndex = 0;
      block.setAttribute("aria-label", "Code sample; scroll horizontally to read more");
    } else {
      block.removeAttribute("tabindex");
      block.removeAttribute("aria-label");
    }
  });
}
updateCodeFocus();
window.addEventListener("resize", updateCodeFocus);

// Gentle, once-per-element entrance motion. No content gets an initial hidden
// state: if JS, IntersectionObserver, or animation support is unavailable,
// the landing page is immediately readable and fully interactive.
if (
  "IntersectionObserver" in window &&
  "matchMedia" in window &&
  !window.matchMedia("(prefers-reduced-motion: reduce)").matches
) {
  const revealObserver = new IntersectionObserver((entries, observer) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const element = entry.target;
      element.classList.add("dwork-reveal");
      const finish = () => element.classList.remove("dwork-reveal");
      element.addEventListener("animationend", finish, { once: true });
      element.addEventListener("animationcancel", finish, { once: true });
      observer.unobserve(element);
    }
  }, { threshold: 0.12 });

  document.querySelectorAll(
    ".hero-copy, .hero-terminal, .section-heading, .workflow-grid article, " +
    ".setup-step, .download-heading, .download-group-heading, .download-card, " +
    ".config-copy, .config-code, .docs-heading, .doc-link"
  ).forEach((element) => {
    // Small sibling stagger, capped to 60 ms; no long reveal chains.
    const peers = Array.from(element.parentElement.children);
    element.style.setProperty("--reveal-delay", `${Math.min(peers.indexOf(element) % 3, 2) * 30}ms`);
    revealObserver.observe(element);
  });
}
