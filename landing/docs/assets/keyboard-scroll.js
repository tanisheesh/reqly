// Long code blocks scroll sideways on small screens: tabindex lets keyboard users scroll them too
// (WCAG 2.1.1). document$ is the theme's page-change stream, so instant navigation is covered.
function focusableCode() {
  document.querySelectorAll(".md-typeset pre > code").forEach((el) => {
    if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "0");
  });
}
if (typeof document$ !== "undefined") document$.subscribe(focusableCode);
else document.addEventListener("DOMContentLoaded", focusableCode);
