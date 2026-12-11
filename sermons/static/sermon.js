const base = window.SITE_BASE || "/";
const audio = document.getElementById("audio");
const paragraphs = [...document.querySelectorAll(".transcript p[data-t]")];

function paragraphAt(seconds) {
  let found = paragraphs[0];
  for (const p of paragraphs) {
    if (Number(p.dataset.t) <= seconds) found = p;
    else break;
  }
  return found;
}

function seek(seconds, { play = true, scroll = false } = {}) {
  audio.currentTime = seconds;
  if (play) audio.play().catch(() => {});
  if (scroll) {
    const p = paragraphAt(seconds);
    if (p) {
      p.scrollIntoView({ block: "center" });
      p.classList.add("flash");
      setTimeout(() => p.classList.remove("flash"), 2500);
    }
  }
}

document.addEventListener("click", (event) => {
  const target = event.target.closest("button[data-t]");
  if (!target) return;
  seek(Number(target.dataset.t), { scroll: target.classList.contains("chip") });
});

// Follow along: mark the paragraph being spoken.
let active;
audio.addEventListener("timeupdate", () => {
  const p = paragraphAt(audio.currentTime);
  if (p !== active) {
    active?.classList.remove("playing");
    p?.classList.add("playing");
    active = p;
  }
});

const params = new URLSearchParams(location.search);

// ?t=123 from the scripture index: cue the audio and show the spot.
if (params.has("t")) {
  const t = Number(params.get("t")) || 0;
  // Browsers block autoplay, so cue the position and let the listener press play.
  audio.addEventListener("loadedmetadata", () => (audio.currentTime = t), { once: true });
  audio.preload = "metadata";
  requestAnimationFrame(() => seek(t, { play: false, scroll: true }));
}

// ?highlight=term from search: highlight matches and step through them.
if (params.has("highlight")) {
  try {
    await import(`${base}pagefind/pagefind-highlight.js`);
    new window.PagefindHighlight({ highlightParam: "highlight" });
  } catch (err) {
    /* highlight is a nicety; the page works without it */
  }
  const marks = [...document.querySelectorAll(".transcript mark")];
  if (marks.length) {
    const nav = document.getElementById("match-nav");
    const count = document.getElementById("match-count");
    let index = 0;
    const go = (i) => {
      marks[index].classList.remove("current");
      index = (i + marks.length) % marks.length;
      marks[index].classList.add("current");
      marks[index].scrollIntoView({ block: "center" });
      count.textContent = `${index + 1} of ${marks.length} matches`;
    };
    document.getElementById("match-prev").addEventListener("click", () => go(index - 1));
    document.getElementById("match-next").addEventListener("click", () => go(index + 1));
    nav.hidden = false;
    go(0);
  }
}

// Scripture popover: click a reference to read the passage (BSB).
const pop = document.getElementById("verse-pop");
const chapterCache = new Map();

function loadChapter(book, chapter) {
  const key = `${book}/${chapter}`;
  if (!chapterCache.has(key)) {
    chapterCache.set(key, fetch(`${base}bible/${key}.json`).then((r) => (r.ok ? r.json() : [])));
  }
  return chapterCache.get(key);
}

async function passage(book, c, v, ec, ev) {
  const out = [];
  if (!c) return out;
  const lastChapter = ec || c;
  for (let ch = c; ch <= lastChapter && out.length < 40; ch++) {
    const verses = await loadChapter(book, ch);
    verses.forEach((text, i) => {
      const n = i + 1;
      if (v) {
        if (ch === c && n < v) return;
        const end = ev || (ec ? 0 : v);
        if (ch === lastChapter && end && n > end) return;
      }
      if (text) out.push({ n: lastChapter > c ? `${ch}:${n}` : n, text });
    });
  }
  return out;
}

function placePop(anchor) {
  pop.style.left = pop.style.top = "";
  if (window.innerWidth < 640) return; // bottom sheet on phones (CSS)
  const rect = anchor.getBoundingClientRect();
  const width = pop.offsetWidth;
  const left = Math.max(12, Math.min(rect.left, document.documentElement.clientWidth - width - 12));
  let top = rect.bottom + 8;
  if (top + pop.offsetHeight > window.innerHeight - 12) top = Math.max(12, rect.top - pop.offsetHeight - 8);
  pop.style.left = `${left + window.scrollX}px`;
  pop.style.top = `${top + window.scrollY}px`;
}

async function openPop(anchor) {
  const [book, c, v, ec, ev] = anchor.dataset.r.split("|").map((x, i) => (i ? Number(x) || 0 : x));
  const label = anchor.dataset.label;
  document.getElementById("verse-pop-title").textContent = label;
  document.getElementById("verse-pop-sermons").href = anchor.href;
  document.getElementById("verse-pop-esv").href = `https://www.esv.org/${label.replace(/ /g, "+")}/`;
  const body = document.getElementById("verse-pop-body");
  body.textContent = "Loading…";
  pop.hidden = false;
  placePop(anchor);
  const verses = await passage(book, c, v, ec, ev);
  body.replaceChildren();
  if (!verses.length) body.textContent = "Open the ESV link below to read this passage.";
  for (const verse of verses.slice(0, 40)) {
    const sup = document.createElement("sup");
    sup.textContent = verse.n;
    body.append(sup, `${verse.text} `);
  }
  if (verses.length > 40) body.append("…");
  body.scrollTop = 0;
  placePop(anchor);
}

if (pop) {
  document.addEventListener("click", (event) => {
    const anchor = event.target.closest("a[data-r]");
    if (anchor && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
      event.preventDefault();
      openPop(anchor);
    } else if (!event.target.closest("#verse-pop") || event.target.id === "verse-pop-close") {
      pop.hidden = true;
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") pop.hidden = true;
  });
}

// Save as PDF: the browser's print window does the work, and the print styles in
// style.css lay the page out as a plain document. The summary sits in a closed fold,
// which would print closed, so open it for the printout and put it back afterwards.
const about = document.querySelector("details.about");
let aboutWasOpen = null;
window.addEventListener("beforeprint", () => {
  if (about && aboutWasOpen === null) {
    aboutWasOpen = about.open;
    about.open = true;
  }
});
window.addEventListener("afterprint", () => {
  if (about && aboutWasOpen !== null) about.open = aboutWasOpen;
  aboutWasOpen = null;
});
document.getElementById("save-pdf")?.addEventListener("click", () => window.print());
