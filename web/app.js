"use strict";
const $ = (s) => document.querySelector(s);
const tg = window.Telegram?.WebApp;
const inTelegram = !!tg?.initData;
if (inTelegram) {
  tg.ready();
  tg.expand();
  tg.setHeaderColor?.("#0c0d0f");
  tg.setBackgroundColor?.("#0c0d0f");
}
const paths = {
  sort: "M4 6h16M4 12h11M4 18h6",
  music:
    "M9 18V5l12-3v14M9 9l12-3M9 18a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0M21 16a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0",
  check: "M4 12l5 5 11-11",
  chart: "M3 17l6-6 4 4 8-10M14 5h7v7",
  india:
    "M3 9h18v11H3z M3 9l-1-4 18-3 1 4-18 3M7 5l3 3M14 3l3 3M10 12l5 2.5-5 2.5z",
  horror: "M4 21V10a8 8 0 1 1 16 0v11l-4-3-4 3-4-3zM9 10v2M15 10v2",
  comedy: "M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0M8 14q4 6 8 0M8 9h1M15 9h1",
  filter:
    "M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  home: "M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z",
  film: "M3 3h18v18H3z M7 3v18M17 3v18M3 8h4m10 0h4M3 16h4m10 0h4M7 12h10",
  tv: "M2 7Q2 5 4 5h16q2 0 2 2v11q0 2-2 2H4q-2 0-2-2z M8 2l4 3 4-3M10 10l5 3-5 3Z",
  dramas: "M12 20 4 12a5 5 0 0 1 8-6 5 5 0 0 1 8 6z M10 9l5 3-5 3z",
  save: "M6 3h12q1 0 1 1v17l-7-4-7 4V4q0-1 1-1Z",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0M16 16l5 5",
  play: "M6 4q0-2 2-1l13 8q1 1 0 2L8 21q-2 1-2-1Z",
  snow: "M12 2v20M3.3 7l17.4 10M3.3 17 20.7 7M9 4l3 3 3-3M9 20l3-3 3 3M3 11l4-2-1-4M21 13l-4 2 1 4M6 19l1-4-4-2M18 5l-1 4 4 2",
  prev: "M15 5l-7 7 7 7",
  next: "M9 5l7 7-7 7",
  x: "M6 6l12 12M6 18 18 6",
  send: "M3 11 21 3 16 21l-5-6-4 3v-5zM7 13 21 3",
  spark:
    "M12 2l2.8 7.2L22 12l-7.2 2.8L12 22l-2.8-7.2L2 12l7.2-2.8ZM20 2v4M18 4h4",
  info: "M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0M12 11v5m0-9v.1",
};
function icon(name, fill = false, size = 20) {
  return (
    '<svg width="' +
    size +
    '" height="' +
    size +
    '" viewBox="0 0 24 24" fill="' +
    (fill ? "currentColor" : "none") +
    '" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' +
    paths[name] +
    '"/></svg>'
  );
}
const esc = (str) =>
  String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const tabs = {
  home: ["Bosh sahifa", "home"],
  movies: ["Kinolar", "film"],
  series: ["Seriallar", "tv"],
  dramas: ["Dramalar", "dramas"],
  saved: ["Saqlangan", "save"],
};
const sections = {
  movies: ["Kinolar", "film"],
  series: ["Seriallar", "tv"],
  popular: ["Ko‘p ko‘rilganlar", "chart"],
  winter: ["Yangi yil kinolari", "snow"],
  ready: ["Barcha videolar", "send"],
};
const allTabs = { ...sections, ...tabs, all: ["Barcha filmlar", "film"] };
const genres = {
  india: "Hind kinolari",
  horror: "Qo‘rqinchli",
  comedy: "Komediya",
};
let genre = "";
let dramaPending = false;
function genreButtons(home = false) {
  const items = { "": home ? "Katalog" : "Barcha janrlar", ...genres };
  return Object.entries(items)
    .map(
      ([id, name]) =>
        '<button data-genre="' +
        id +
        '" class="' +
        (!home && id === genre ? "selected" : "") +
        '" aria-pressed="' +
        (!home && id === genre) +
        '">' +
        icon(id || "filter", false, 18) +
        name +
        "</button>",
    )
    .join("");
}
$("#quick").innerHTML =
  '<button data-tab="dramas">' +
  icon("dramas", false, 18) +
  "Dramalar</button>" +
  genreButtons(true) +
  '<button data-tab="series">' +
  icon("tv", false, 18) +
  "Seriallar</button>" +
  '<button data-tab="winter">' +
  icon("snow", false, 18) +
  "Yangi yil</button>" +
  '<button data-tab="popular">' +
  icon("chart", false, 18) +
  "Ko‘p ko‘rilganlar</button>";
const main = $("#home"),
  modal = $("#detail"),
  input = $("#query"),
  hero = $("#hero");
let tab = "home",
  carousel = [],
  index = 0,
  timer,
  request = 0,
  pageOffset = 0,
  saved = {},
  chosen,
  quality,
  part,
  busy = false,
  dialogID = 0;
try {
  saved = JSON.parse(localStorage.getItem("globus:saved") || "{}") || {};
} catch {}
document
  .querySelectorAll("i[data-icon]")
  .forEach((i) => (i.innerHTML = icon(i.dataset.icon)));
$("#nav").innerHTML = Object.entries(tabs)
  .map(
    ([key, [name, img]]) =>
      '<button data-tab="' + key + '">' + icon(img) + name + "</button>",
  )
  .join("");
const motion = matchMedia("(prefers-reduced-motion: reduce)");
let snowy = !motion.matches;
try {
  snowy = snowy && localStorage.getItem("globus:snow") !== "off";
} catch {}
function weather() {
  $("#snow").hidden = !snowy;
  $("#snowToggle").setAttribute("aria-pressed", String(snowy));
  $("#snowToggle").classList.toggle("off", !snowy);
  $("#snowToggle").setAttribute(
    "aria-label",
    snowy ? "Qorni o‘chirish" : "Qorni yoqish",
  );
}
$("#snowToggle").onclick = () => {
  snowy = !snowy;
  weather();
  try {
    localStorage.setItem("globus:snow", snowy ? "on" : "off");
  } catch {}
};
function snowfall() {
  const count = Math.min(82, Math.ceil(innerWidth / 16) + 12);
  $("#snow").innerHTML = Array.from({ length: count }, (_, i) => {
    const crystal = i % 6 === 0,
      size = crystal ? 10 + Math.random() * 8 : 1 + Math.random() * 3;
    const duration = crystal ? 15 + Math.random() * 9 : 9 + Math.random() * 13;
    return `<i style="left:${((i + Math.random()) * 100) / count}%;--drift:${(Math.random() - 0.5) * 110}px;--size:${size}px;opacity:${0.22 + Math.random() * 0.5};animation-duration:${duration}s;animation-delay:-${Math.random() * duration}s">${crystal ? icon("snow", false, size) : ""}</i>`;
  }).join("");
}
snowfall();
weather();
motion.addEventListener?.("change", (e) => {
  snowy = !e.matches;
  weather();
});
async function get(url) {
  const res = await fetch(url, { signal: AbortSignal.timeout(18000) });
  if (!res.ok) throw new Error(String(res.status));
  return res.json();
}
function list(section, q = "", offset = 0, category = "") {
  return get(
    "/api/list?" +
      new URLSearchParams({
        tab: section,
        q,
        offset,
        genre: category,
        pending: section === "dramas" && dramaPending ? 1 : 0,
      }),
  );
}
function image(url, lazy = true) {
  if (!url) return '<span class="placeholder">' + icon("film") + "</span>";
  return (
    '<img class="art" src="' +
    esc(url) +
    '" alt="" decoding="async" ' +
    (lazy ? 'loading="lazy"' : 'fetchpriority="high"') +
    ">"
  );
}
document.addEventListener(
  "error",
  (e) => {
    if (e.target.matches?.("img.art")) e.target.outerHTML = image("");
  },
  true,
);
document.addEventListener(
  "load",
  (e) => {
    if (e.target.matches?.(".poster img.art")) e.target.classList.add("loaded");
  },
  true,
);
function upcoming(f) {
  const cover = f.poster
    ? image(f.poster)
    : '<span class="waitingArt">' +
      icon("dramas", false, 36) +
      esc(f.title) +
      "</span>";
  return (
    '<article class="card"><span class="poster">' +
    cover +
    '<span class="code">Navbatda</span></span><span class="cardTitle">' +
    esc(f.title) +
    '</span><span class="cardSmall">' +
    esc([f.expected + " qism", f.genres?.[0]].filter(Boolean).join(" · ")) +
    "</span></article>"
  );
}
function card(f) {
  const details = [
    f.year,
    f.parts ? f.parts + " qism" : f.genre || (f.holiday ? "Yangi yil" : "Kino"),
  ]
    .filter(Boolean)
    .join(" · ");
  return `<button class="card" data-open="${esc(f.code)}">
     <span class="poster">${image(f.poster || f.banner)}
       ${f.rank ? '<span class="rank">TOP ' + esc(f.rank) + "</span>" : ""}
       ${f.best ? '<span class="resolution">' + esc(f.best) + "p</span>" : ""}
       <span class="code">#${esc(f.code)}</span>
     </span>
     <span class="cardTitle">${esc(f.title)}</span>
     ${details ? '<span class="cardSmall">' + esc(details) + "</span>" : ""}
     </button>`;
}
function bookmark(f) {
  return (
    '<button class="round" data-save="' +
    f.code +
    '" aria-label="' +
    (saved[f.code] ? "Saqlanganlardan olish" : "Saqlash") +
    '" aria-pressed="' +
    !!saved[f.code] +
    '">' +
    icon("save", !!saved[f.code]) +
    "</button>"
  );
}
function duration(value) {
  return (value || "")
    .replaceAll("|", " ")
    .replace(/^0soat\s*/, "")
    .replace(/(\d)(soat|min|daq)/g, "$1 $2")
    .replace(/min\b/g, "daq")
    .trim();
}
function metadata(f) {
  const info = f.info || {};
  const labels = [
    f.year,
    f.genre || info.genres?.[0] || f.badges?.[0],
    f.parts
      ? f.parts + " qism"
      : duration(
          f.duration ||
            info.facts?.Davomiyligi ||
            info.caption_facts?.Davomiyligi,
        ),
    f.age || info.age,
  ];
  return (
    '<div class="meta">' +
    [...new Set(labels.filter(Boolean))]
      .map((x) => "<span>" + esc(x) + "</span>")
      .join("") +
    "</div>"
  );
}
function slide(i) {
  if (!carousel.length) return;
  clearTimeout(timer);
  index = (i + carousel.length) % carousel.length;
  const f = carousel[index],
    multi = carousel.length > 1;
  hero.className = "hero" + (f.banner ? "" : " portrait");
  hero.innerHTML = `
    <div class="backdrop">${image(f.banner || f.poster, false)}</div>
    <div class="heroCopy">
      <div class="kicker">${f.holiday ? "Yangi yil tanlovi" : "Bugungi tanlov"}<span>#${esc(f.code)}</span></div>
      <h1 class="${f.title.length > 18 ? "long" : ""}">${esc(f.title)}</h1>
      ${metadata(f)}
      ${f.synopsis ? '<p class="intro">' + esc(f.synopsis) + "</p>" : ""}
      <div class="heroBtns">
        <button class="cta" data-open="${esc(f.code)}">${icon("play", true, 17)}${f.parts ? "Serialni ko‘rish" : "Kinoni ko‘rish"}</button>
        ${bookmark(f)}
      </div>
    </div>
    ${
      multi
        ? `<div class="heroNav">
      <button class="round" aria-label="Avvalgi film" data-slide="${index - 1}">${icon("prev")}</button>
      <div class="dots">${carousel.map((item, n) => `<button aria-label="${esc(item.title)}" data-slide="${n}" class="${n === index ? "current" : ""}"></button>`).join("")}</div>
      <button class="round" aria-label="Keyingi film" data-slide="${index + 1}">${icon("next")}</button>
    </div>`
        : ""
    }`;
  if (multi && !motion.matches) timer = setTimeout(advance, 12000);
  const backdrop = hero.querySelector(".backdrop");
  backdrop.onclick = () => detail(f.code);
}
function advance() {
  if (
    document.hidden ||
    modal.open ||
    main.hidden ||
    hero.matches(":hover") ||
    hero.contains(document.activeElement)
  ) {
    timer = setTimeout(advance, 2000);
    return;
  }
  slide(index + 1);
}
let finger;
hero.ontouchstart = (e) => {
  finger = e.touches[0].clientX;
};
hero.ontouchend = (e) => {
  const dx = e.changedTouches[0].clientX - finger;
  if (carousel.length > 1 && Math.abs(dx) > 46) slide(index - Math.sign(dx));
};
function failure(node) {
  node.innerHTML =
    '<div class="empty">Yuklab bo‘lmadi. <button data-retry>Qayta urinish</button></div>';
}
const feed = $("#feedGrid"),
  moreFilms = $("#feedMore"),
  sort = $("#sort");
const ranks = new Map(),
  displayed = new Set();
let offset = 0,
  order = "ready",
  loading = false;
function appendFilms(items, more) {
  if (!offset) feed.replaceChildren();
  offset += items.length;
  const fresh = items.filter((f) => {
    if (displayed.has(f.code)) return false;
    displayed.add(f.code);
    return true;
  });
  feed.insertAdjacentHTML(
    "beforeend",
    fresh.map((f) => card({ ...f, rank: ranks.get(f.code) })).join(""),
  );
  if (!offset) feed.innerHTML = empty("Hozircha video qo‘shilmagan.");
  moreFilms.hidden = !more || !items.length;
}
async function feedPage(reset = false) {
  if (loading) return;
  loading = sort.disabled = true;
  moreFilms.hidden = true;
  const category = reset ? (order === "ready" ? "all" : "ready") : order;
  try {
    const data = await list(category, "", reset ? 0 : offset);
    if (reset) {
      order = category;
      displayed.clear();
      offset = 0;
      sort.setAttribute("aria-pressed", String(order === "all"));
      $("#sort span").textContent = order === "ready" ? "Kod ↓" : "Kod ↑";
    }
    appendFilms(data.items, data.more);
    moreFilms.textContent = "Yana ko‘rsatish";
  } catch {
    if (reset) $("#sort span").textContent = "Qayta urinish";
    else {
      moreFilms.hidden = false;
      moreFilms.textContent = "Qayta urinish";
    }
  } finally {
    loading = sort.disabled = false;
  }
}
moreFilms.onclick = () => feedPage();
sort.onclick = () => feedPage(true);
if ("IntersectionObserver" in window) {
  const observer = new IntersectionObserver(
    (entries) => {
      for (const { target, isIntersecting } of entries)
        if (
          isIntersecting &&
          !target.hidden &&
          !target.disabled &&
          target.textContent !== "Qayta urinish"
        )
          target.click();
    },
    { rootMargin: "480px 0px" },
  );
  observer.observe(moreFilms);
  observer.observe($("#more"));
}
async function home() {
  sort.disabled = true;
  feed.innerHTML =
    '<div class="card"><span class="poster shimmer"></span></div>'.repeat(6);
  try {
    const data = await get("/api/home");
    carousel = [...data.featured]
      .sort((a, b) => Number(!!b.banner) - Number(!!a.banner))
      .slice(0, 6);
    if (!carousel.length) hero.hidden = true;
    else slide(0);
    for (const f of data.popular || []) ranks.set(f.code, f.rank);
    $("#count").textContent = data.total ?? "";
    appendFilms(data.ready, data.total > data.ready.length);
    sort.disabled = false;
  } catch {
    hero.hidden = true;
    failure(feed);
  }
}
function empty(text) {
  return '<div class="empty">' + esc(text) + "</div>";
}
async function browse(k, more = false, search = false) {
  const id = ++request;
  if (!search) input.value = "";
  if (k === "dramas") genre = "";
  else dramaPending = false;
  const q = input.value.trim();
  tab = k;
  main.hidden = k !== "home";
  $("#catalog").hidden = !main.hidden;
  document
    .querySelectorAll("nav button")
    .forEach((b) => b.classList.toggle("active", b.dataset.tab === k));
  if (!more) window.scrollTo({ top: 0, behavior: "instant" });
  if (k === "home") return;
  const grid = $("#grid");
  $("#heading").innerHTML =
    icon(q ? "search" : allTabs[k][1]) +
    esc(
      q
        ? "“" + q + "” uchun natijalar"
        : k === "popular"
          ? "Ko‘p ko‘rilganlar · UZMOVi"
          : genres[genre] || allTabs[k][0],
    );
  $("#genres").innerHTML = ["saved", "popular", "dramas"].includes(k)
    ? ""
    : genreButtons();
  $("#filters").innerHTML =
    k === "saved"
      ? ""
      : ["all", "movies", "series", "dramas", "winter", "ready"]
          .map(
            (key) =>
              '<button class="' +
              (key === k ? "selected" : "") +
              '" data-filter="' +
              key +
              '">' +
              (tabs[key]?.[0] || allTabs[key][0]) +
              "</button>",
          )
          .join("");
  if (k === "popular")
    $("#filters").innerHTML = '<span class="chartNote">Bugungi TOP 10</span>';
  if (k === "dramas")
    $("#filters").innerHTML = ["Botda bor", "Navbatda"]
      .map(
        (title, i) =>
          '<button data-dramas="' +
          i +
          '" class="' +
          (Boolean(i) === dramaPending ? "selected" : "") +
          '">' +
          title +
          "</button>",
      )
      .join("");
  $("#more").hidden = true;
  if (!more) {
    pageOffset = 0;
    grid.innerHTML =
      '<div class="card"><span class="poster shimmer"></span></div>'.repeat(6);
  }
  if (k === "saved") {
    grid.innerHTML =
      Object.values(saved)
        .filter((f) => f.ready)
        .reverse()
        .map(card)
        .join("") ||
      empty(
        "Saqlash belgisini bosing. Tanlagan kinolaringiz shu yerda turadi.",
      );
    return;
  }
  try {
    const result = await list(k, q, pageOffset, genre);
    if (id !== request) return;
    if (k === "dramas" && result.stats)
      $("#genres").textContent =
        "Katalogda " +
        result.stats.total +
        " ta · To‘liq yig‘ilgan " +
        result.stats.complete +
        " ta";
    if (!more) grid.innerHTML = "";
    grid.insertAdjacentHTML(
      "beforeend",
      result.items
        .map(k === "dramas" && dramaPending ? upcoming : card)
        .join("") ||
        empty(
          k === "dramas" && !q
            ? dramaPending
              ? "Navbat bo‘sh."
              : "Hozircha video yo‘q. «Navbatda» bo‘limida dramalar ro‘yxatini ko‘ring."
            : k === "ready"
              ? "Hozircha botga video qo‘shilmagan."
              : "Hech narsa topilmadi. Boshqa nom yoki kod yozing.",
        ),
    );
    pageOffset += result.items.length;
    $("#more").hidden = !result.more;
  } catch {
    if (id === request) failure(grid);
  }
}
$("#more").onclick = () => browse(tab, true, true);
let typing;
input.oninput = () => {
  clearTimeout(typing);
  typing = setTimeout(
    () =>
      browse(
        input.value.trim() || genre || tab === "dramas"
          ? ["all", "movies", "series", "dramas", "winter", "ready"].includes(
              tab,
            )
            ? tab
            : "all"
          : "home",
        false,
        true,
      ),
    240,
  );
};
function about(f) {
  const i = f.info || {},
    facts = { ...i.caption_facts, ...i.facts };
  delete facts.Nomi;
  if (facts.Davomiyligi) facts.Davomiyligi = duration(facts.Davomiyligi);
  if (i.age) facts["Yosh chegarasi"] = i.age;
  if (i.ratings?.length) facts["Reyting"] = i.ratings.join(" · ");
  if (i.people?.length) facts["Ijodkorlar"] = i.people.join(", ");
  facts["Kino kodi"] = f.code;
  if (f.has_metadata_source) facts["Manba"] = "UZMOVi";
  return (
    "<h3>Film haqida</h3><p>" +
    esc(i.about || "") +
    '</p><dl class="facts">' +
    Object.entries(facts)
      .filter(([, v]) => v)
      .map(([k, v]) => "<dt>" + esc(k) + "</dt><dd>" + esc(v) + "</dd>")
      .join("") +
    "</dl>"
  );
}
function versions() {
  const f = chosen,
    qs = [...new Set(f.versions.map((x) => x[1]))].sort((a, b) => b - a);
  if (!qs.length) {
    $("#options").innerHTML =
      '<div class="row unavailable"><div><strong>Video hali yuklanmagan</strong><p>Filmni saqlab, keyinroq tekshirishingiz mumkin.</p></div>' +
      bookmark(f) +
      "</div>";
    return;
  }
  const available = f.versions
    .filter(([ep, q]) => q === quality)
    .map(([ep]) => ep);
  if (!available.includes(part)) part = available[0];
  const isSeries = f.parts > 0 || f.numbers.length > 1 || f.numbers[0] !== 1;
  $("#options").innerHTML =
    '<h3>Video sifati</h3><div class="chips">' +
    qs
      .map(
        (q) =>
          '<button class="' +
          (q === quality ? "selected" : "") +
          '" data-q="' +
          q +
          '" aria-pressed="' +
          (q === quality) +
          '">' +
          (q === quality ? icon("check", false, 16) : "") +
          (q === 0 ? "Asl sifat" : q + "p") +
          "</button>",
      )
      .join("") +
    '</div><div class="row"><button class="cta" data-send>' +
    icon("send", false, 19) +
    (isSeries ? part + "-qismni ko‘rish" : "Kinoni ko‘rish") +
    "</button>" +
    bookmark(f) +
    "</div>" +
    '<p class="note" role="status">Video Telegram chatingizga yuboriladi.</p>' +
    (isSeries
      ? '<div class="episodeTitle"><h3>Qismlar · ' +
        available.length +
        "</h3>" +
        (available.length > 12
          ? '<form id="jump"><input inputmode="numeric" pattern="[0-9]{1,5}" required maxlength="5" placeholder="Qism №" aria-label="Qism raqami"><button aria-label="Tanlangan qismga o‘tish">' +
            icon("next", false, 16) +
            "</button></form>"
          : "") +
        '</div><div class="episode">' +
        available
          .map(
            (n) =>
              '<button data-part="' +
              n +
              '" class="' +
              (n === part ? "selected" : "") +
              '" ' +
              (available.includes(n) ? "" : "disabled") +
              ">" +
              n +
              "-qism</button>",
          )
          .join("") +
        "</div>"
      : "");
  if ($("#jump"))
    $("#jump").onsubmit = (e) => {
      e.preventDefault();
      const n = Number($("#jump input").value);
      if (!available.includes(n)) {
        $("#options .note").textContent = "Bu qism mavjud emas.";
        return;
      }
      part = n;
      versions();
      const el = $('[data-part="' + n + '"]');
      el.scrollIntoView({ block: "nearest" });
      el.focus({ preventScroll: true });
    };
}
async function detail(code) {
  const id = ++dialogID;
  chosen = null;
  busy = false;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  $("#body").innerHTML = '<div class="cover shimmer"></div>';
  if (inTelegram) tg.BackButton?.show();
  try {
    const f = await get("/api/film/" + code);
    if (id !== dialogID) return;
    chosen = f;
    quality = f.versions[0]?.[1];
    part = f.numbers[0];
    $("#body").innerHTML =
      '<div class="cover">' +
      image(f.banner || f.poster, false) +
      '<div class="poster">' +
      image(f.poster, false) +
      '</div><div><span class="code">#' +
      f.code +
      "</span><h2>" +
      esc(f.title) +
      "</h2>" +
      metadata(f) +
      '</div></div><div class="inside"><div id="options"></div><div id="about">' +
      about(f) +
      "</div></div>";
    versions();
    if (f.has_metadata_source && !f.info.facts) {
      get("/api/film/" + code + "?info=1")
        .then((full) => {
          if (id !== dialogID) return;
          $("#about").innerHTML = about(full);
          $(".cover h2").textContent = full.title;
          $(".cover .meta").outerHTML = metadata(full);
          if (!f.poster && full.poster)
            $(".cover .poster").innerHTML = image(full.poster);
        })
        .catch(() => {});
    }
  } catch {
    if (id === dialogID) failure($("#body"));
  }
}
async function send(ep) {
  if (
    busy ||
    !chosen ||
    !chosen.versions.some(([p, q]) => p === ep && q === quality)
  )
    return;
  const id = dialogID,
    code = chosen.code,
    q = quality;
  part = ep;
  if (chosen.numbers.length > 1) {
    const top = $(".episode")?.scrollTop || 0;
    versions();
    if ($(".episode")) $(".episode").scrollTop = top;
  }
  tg?.HapticFeedback?.impactOccurred?.("light");
  if (!inTelegram) {
    const link =
      "https://t.me/Globus_Mediabot?start=f" + code + "_" + part + "_" + q;
    window.open(link, "_blank", "noopener,noreferrer");
    return;
  }
  busy = true;
  $("#options .note").textContent = "Yuborilmoqda…";
  $("#options [data-send]").disabled = true;
  try {
    const response = await fetch("/api/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, part, q, auth: tg.initData }),
      signal: AbortSignal.timeout(30000),
    });
    if (id !== dialogID) return;
    if (response.ok) {
      tg.HapticFeedback?.notificationOccurred?.("success");
      $("#options .note").textContent = "Chatga yuborildi!";
      tg.close();
      return;
    }
    $("#options .note").textContent =
      {
        401: "Mini App’ni botdan qayta oching.",
        429: "Bir oz kutib yana bosing.",
        404: "Bu sifat yoki qism mavjud emas.",
      }[response.status] ||
      "Yuborilmadi. Botni ishga tushiring va qayta urinib ko‘ring.";
  } catch {
    if (id === dialogID)
      $("#options .note").textContent =
        "Ulanishni tekshiring va qayta urining.";
  } finally {
    if (id === dialogID) {
      busy = false;
      $("#options [data-send]").disabled = false;
    }
  }
}
function toggleSave(code) {
  const item =
    chosen?.code === code ? chosen : carousel.find((f) => f.code === code);
  if (saved[code]) delete saved[code];
  else if (item)
    saved[code] = {
      code,
      title: item.title,
      poster: item.poster,
      ready: item.ready,
      parts: item.parts,
      best:
        item.best || Math.max(0, ...(item.versions || []).map(([, q]) => q)),
      year: item.year,
      genre: item.genre || item.info?.genres?.[0],
    };
  try {
    localStorage.setItem("globus:saved", JSON.stringify(saved));
  } catch {}
  document
    .querySelectorAll('[data-save="' + code + '"]')
    .forEach((b) => (b.outerHTML = bookmark(item)));
  if (tab === "saved") browse("saved");
  tg?.HapticFeedback?.selectionChanged?.();
}
document.addEventListener("click", (event) => {
  const b = event.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  if (d.dramas !== undefined) {
    dramaPending = d.dramas === "1";
    browse("dramas", false, true);
  } else if (d.tab) {
    clearTimeout(typing);
    genre = "";
    browse(d.tab);
  } else if (d.genre !== undefined) {
    clearTimeout(typing);
    genre = d.genre;
    browse(tab === "home" ? "all" : tab, false, true);
  } else if (d.filter) browse(d.filter, false, true);
  else if (d.open) detail(d.open);
  else if (d.save) toggleSave(d.save);
  else if (d.slide !== undefined) slide(+d.slide);
  else if (d.q !== undefined && !busy) {
    quality = +d.q;
    versions();
  } else if (d.part) send(+d.part);
  else if (d.send !== undefined) send(part);
  else if (d.retry !== undefined) location.reload();
});
$("#close").onclick = () => modal.close();
modal.addEventListener("close", () => {
  dialogID++;
  chosen = null;
  if (inTelegram) tg.BackButton?.hide();
});
modal.onclick = (e) => {
  if (e.target === modal) modal.close();
};
if (inTelegram) tg.BackButton?.onClick(() => modal.close());
home();
browse("home");
if (new URLSearchParams(location.search).get("tab") === "dramas")
  browse("dramas");
const initial = new URLSearchParams(location.search).get("film");
if (/^[0-9]{1,12}$/.test(initial)) detail(initial);
