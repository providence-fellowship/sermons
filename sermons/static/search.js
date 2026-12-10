const base = window.SITE_BASE || "/";
const PAGE = 15;

const $ = (id) => document.getElementById(id);
const input = $("q");
const selects = { speaker: $("f-speaker"), book: $("f-book"), year: $("f-year") };
const sortSelect = $("f-sort");
const resultsEl = $("results");
const listEl = $("result-list");
const countEl = $("result-count");
const moreBtn = $("more");
const recentEl = $("recent");

let pagefind;
let current = [];
let shown = 0;
let token = 0;

const BOOK_ORDER = [
  "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua", "Judges", "Ruth",
  "1 Samuel", "2 Samuel", "1 Kings", "2 Kings", "1 Chronicles", "2 Chronicles", "Ezra",
  "Nehemiah", "Esther", "Job", "Psalms", "Proverbs", "Ecclesiastes", "Song of Solomon",
  "Isaiah", "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel", "Amos",
  "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah", "Haggai", "Zechariah",
  "Malachi", "Matthew", "Mark", "Luke", "John", "Acts", "Romans", "1 Corinthians",
  "2 Corinthians", "Galatians", "Ephesians", "Philippians", "Colossians", "1 Thessalonians",
  "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus", "Philemon", "Hebrews", "James",
  "1 Peter", "2 Peter", "1 John", "2 John", "3 John", "Jude", "Revelation",
];

function fillSelect(select, values, order) {
  const names = Object.keys(values || {});
  names.sort(order);
  for (const name of names) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = `${name} (${values[name]})`;
    select.append(opt);
  }
}

function readState() {
  const p = new URLSearchParams(location.search);
  input.value = p.get("q") || "";
  for (const [key, el] of Object.entries(selects)) el.value = p.get(key) || "";
  sortSelect.value = p.get("sort") || "";
}

function writeState() {
  const p = new URLSearchParams();
  if (input.value.trim()) p.set("q", input.value.trim());
  for (const [key, el] of Object.entries(selects)) if (el.value) p.set(key, el.value);
  if (sortSelect.value) p.set("sort", sortSelect.value);
  const qs = p.toString();
  history.replaceState(null, "", qs ? `?${qs}` : location.pathname);
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

async function renderMore() {
  const mine = token;
  const batch = await Promise.all(current.slice(shown, shown + PAGE).map((r) => r.data()));
  if (mine !== token) return;
  for (const data of batch) {
    const li = el("li", "result");
    const link = el("a", "title", data.meta.title);
    link.href = data.url;
    const meta = el("span", "meta", [data.meta.date, data.meta.speaker].filter(Boolean).join(" · "));
    if (data.meta.passage) meta.append(" ", el("span", "pill", data.meta.passage));
    const excerpt = el("p", "excerpt");
    excerpt.innerHTML = data.excerpt; // Pagefind escapes content and only adds <mark>
    li.append(link, meta, excerpt);
    listEl.append(li);
  }
  shown += batch.length;
  moreBtn.hidden = shown >= current.length;
}

async function run() {
  const mine = ++token;
  writeState();
  const query = input.value.trim();
  const filters = {};
  for (const [key, select] of Object.entries(selects)) if (select.value) filters[key] = select.value;
  const active = query || Object.keys(filters).length;
  resultsEl.hidden = !active;
  recentEl.hidden = !!active;
  if (!active) return;

  const options = { filters };
  if (sortSelect.value || !query) options.sort = { date: sortSelect.value || "desc" };
  const search = await pagefind.search(query || null, options);
  if (mine !== token) return;
  current = search.results;
  shown = 0;
  listEl.replaceChildren();
  countEl.textContent = current.length
    ? `${current.length} sermon${current.length === 1 ? "" : "s"}`
    : "No sermons match. Try fewer words, or remove a filter.";
  await renderMore();
}

let timer;
const debounced = () => {
  clearTimeout(timer);
  timer = setTimeout(run, 200);
};

async function init() {
  readState();
  try {
    pagefind = await import(`${base}pagefind/pagefind.js`);
  } catch (err) {
    countEl.textContent = "Search index isn't available.";
    resultsEl.hidden = false;
    return;
  }
  await pagefind.options({ highlightParam: "highlight", excerptLength: 40 });
  await pagefind.init();
  const filters = await pagefind.filters();
  const wanted = Object.fromEntries(Object.entries(selects).map(([k, s]) => [k, s.value]));
  fillSelect(selects.speaker, filters.speaker, (a, b) => filters.speaker[b] - filters.speaker[a] || a.localeCompare(b));
  fillSelect(selects.book, filters.book, (a, b) => BOOK_ORDER.indexOf(a) - BOOK_ORDER.indexOf(b));
  fillSelect(selects.year, filters.year, (a, b) => b.localeCompare(a));
  // Restore selections from the URL now that the options exist.
  const p = new URLSearchParams(location.search);
  for (const [key, select] of Object.entries(selects)) select.value = p.get(key) || wanted[key] || "";

  input.addEventListener("input", debounced);
  for (const select of [...Object.values(selects), sortSelect]) select.addEventListener("change", run);
  moreBtn.addEventListener("click", renderMore);
  run();
}

init();
