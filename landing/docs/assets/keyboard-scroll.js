// Long code blocks and wide tables scroll sideways on small screens: tabindex lets keyboard users
// scroll them too (WCAG 2.1.1). Tables get it only while they overflow, so they add no tab stop
// on a wide screen.
function focusableScrollers() {
  document.querySelectorAll(".md-typeset pre > code").forEach((el) => {
    if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "0");
  });
  document.querySelectorAll(".md-typeset table").forEach((el) => {
    if (el.scrollWidth > el.clientWidth) el.setAttribute("tabindex", "0");
    else el.removeAttribute("tabindex");
  });
}
// After the next paint, when the theme has wrapped the tables and laid them out.
function schedule() {
  requestAnimationFrame(() => setTimeout(focusableScrollers));
}
// document$ is the theme's page-change stream, so instant navigation is covered.
if (typeof document$ !== "undefined") document$.subscribe(schedule);
else document.addEventListener("DOMContentLoaded", schedule);
window.addEventListener("resize", schedule);
