// Shared art and input for the eternalos-os mockups (settings applet, quick overlay). Our own icons; no Nintendo assets.
const ICON = "data:image/png;base64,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";
const ICON24 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAABmJLR0QA/wD/AP+gvaeTAAADHklEQVQ4je2UT2hcVRSHv3PfvJlJJpOExvypTWyLGk2TtjZW0GpbWgJFKbQghC4sIkgWtVA3BUXqVldSLbqydSEURF24KELBSFsVW8e21FSaNDFJTSYmnZnk+eZNJtP37nGRSKgERMjS3+pyOL/vnMPlHFGrrIZiqqsGWhXOqoJWezR/Wv+couxpIk1No9S3yYqGuQkNcloJSNZKTTPpJlnuqDjDYL8tjN7XWu1aHutx6luXI7MTDPdHxTzGIEbEqHGoe1A27JCaB5DpkfDyJ9G98grFHZfuQ6apXYCZQb3+hbURxkEMxhExS283SdcBI58fr5R9BWIJ1m8n3SRBgfGMVoIl1p6jBvj2Q6sWY0imWbdVUmsI8vrHLVlEJ1IiHx1aAFIN8vxxiSfwJzXVLMQ4/54t/A6QbgTwcxiHhjZ6jhkickPa1Em5JN+doVJSYzC+J74n3S9SVcfUgN6+wMRV3CR7jkio4nuSHZbssPieRCq7+iSeYvB7vjnDnRvUNPD4Xg18CYpifI+iT9sW+k/qL19rblJvXbDn37XJNHuPEPj4Hr5HyWd3H26VXjmt1Sl95hUqBc18als6KAWUisTmi4hBLXN5SnN//2Uctahlvoi1AMYhvEe4IDczPBqnex8Xf5DcOF0HqZTA4DxZfyIMae3QHS/he/x2VR7axv43tDjLx0el5BNFRBFRyEiGbS/o072UC2Q+Y/M+nj3M7R8ZuiyqOE/UvB2FMnqNLT2sacWqdOzWWFxOv2ZmxiQKpa5Z4tUSzEq4IGPXpWOnOlVkx0z7c/h5zp00lXmxkcixzRXvrgDxKp46QPNGLUxy5SspeQBunNfPWuDUYSMObkJrG82mnba2icIUoxkJQwGqa1UGLpU/eNlZtP1DbpJXT9nOXQrcvChn3xQxJlGlbpKYi4AiqupWS++JUGbvlrNDfPmO+fXSfcu1YSu9b9mN3ct7M/KznHtfZrPiJognsCAqLe22p8+ufRgpzMwv5t0ZkPEb5CekrkXbNvHI9pWvwvBPZIdMkJO6Fruuk/VdS2mSn55f0fBf9f+p/Xf9BTfDdAz9FOkjAAAAAElFTkSuQmCC";

// ---- our own line icons (simple geometric SVG, 24x24) ----
const G = (c, d) => `<svg viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const IC = {
  updates: c => G(c, '<path d="M12 3v11M7 9l5 5 5-5"/><rect x="4" y="16" width="16" height="5" rx="2"/>'),
  overlay: c => G(c, '<rect x="3" y="4" width="18" height="13" rx="2"/><rect x="11" y="8" width="7" height="6" rx="1.2" fill="' + c + '"/><path d="M8 21h8"/>'),
  ra: c => G(c, '<path d="M7 4h10v5a5 5 0 0 1-10 0z"/><path d="M7 6H4a3 3 0 0 0 3 4M17 6h3a3 3 0 0 1-3 4M12 14v4M8 21h8"/>'),
  screen: c => G(c, '<rect x="3" y="3" width="18" height="8" rx="1.5"/><rect x="6" y="14" width="12" height="7" rx="1.5"/>'),
  res: c => G(c, '<rect x="3" y="3" width="8" height="8"/><rect x="13" y="3" width="8" height="8"/><rect x="3" y="13" width="8" height="8"/><rect x="13" y="13" width="8" height="8"/>'),
  report: c => G(c, '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>'),
  about: c => G(c, '<circle cx="12" cy="12" r="9"/><path d="M12 11v6"/><circle cx="12" cy="7.5" r=".8" fill="' + c + '"/>'),
  settings: c => G(c, '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>'),
};
const COL = { updates: "#2E9FC8", overlay: "#7A5CD6", ra: "#E2A11C", screen: "#3DAE6B", res: "#D7604E", report: "#E2861C", about: "#7D8A96" };

const esc = t => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;");
const br = t => esc(t).replace(/\n/g, "<br>");
const ev = x => typeof x === "function" ? x() : x;
const STATUS = `<div class="status"><span class="sig"><i style="height:4px"></i><i style="height:7px"></i><i style="height:10px"></i><i style="height:13px"></i></span>
    <span class="time">12/15 (Tue)&nbsp;&nbsp;10:42</span><span class="bat"></span></div>`;
// Same input everywhere: tap the lower screen, Enter = A, Backspace/Escape = B, arrows = D-pad.
function bindInput(h) {
  document.getElementById("bot").addEventListener("pointerdown", e => {
    const t = e.target.closest("[data-tab]"); if (t) return t.dataset.tab === "A" ? h.A() : h.B();
    const b = e.target.closest("[data-i]"); if (b) h.A(+b.dataset.i);
  });
  addEventListener("keydown", e => {
    const m = { Enter: () => h.A(), Backspace: () => h.B(), Escape: () => h.B(), ArrowUp: () => h.move(0, -1), ArrowDown: () => h.move(0, 1), ArrowLeft: () => h.move(-1, 0), ArrowRight: () => h.move(1, 0) }[e.key];
    if (m) { e.preventDefault(); m(); }
  });
  const z = document.getElementById("zoom");
  if (z) z.onclick = () => { const s = getComputedStyle(document.documentElement).getPropertyValue("--s").trim() === "2" ? 1 : 2;
    document.documentElement.style.setProperty("--s", s); z.textContent = s === 2 ? "1x" : "2x"; };
}
