"use strict";
const $ = (s) => document.querySelector(s);
const tg = window.Telegram?.WebApp;
const inTelegram = !!tg?.initData;
if (inTelegram) {
  tg.ready();
  tg.expand();
  tg.setHeaderColor?.("#090e19");
  tg.setBackgroundColor?.("#090e19");
}
const paths = {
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
  saved: ["Saqlangan", "save"],
};
const sections = {
  popular: ["Ko‘p ko‘rilganlar", "chart"],
  winter: ["Yangi yil kinolari", "snow"],
  ready: ["Botdagi videolar", "send"],
  movies: ["Yangi kinolar", "spark"],
  series: ["Seriallar", "tv"],
};
const allTabs = { ...tabs, ...sections, all: ["Barcha filmlar", "film"] };
const genres = {
  india: "Hind kinolari",
  horror: "Qo‘rqinchli",
  comedy: "Komediya",
};
let genre = "";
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
$("#quick").innerHTML = genreButtons(true);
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
$("#lights").innerHTML = Array.from(
  { length: Math.ceil(innerWidth / 32) },
  (_, i) =>
    '<b style="margin-top:' +
    (3 + 6 * Math.abs(Math.sin(i / 4))) +
    "px;animation-delay:-" +
    i * 0.73 +
    "s;color:" +
    ["#ffbf62", "#ff5472", "#8be8ff", "#86fad2"][i % 4] +
    '"></b>',
).join("");
$("#snow").innerHTML = Array.from(
  { length: Math.min(86, Math.ceil(innerWidth / 13)) },
  () => {
    let s = 1 + Math.random() * 3;
    return (
      '<i style="width:' +
      s +
      "px;height:" +
      s +
      "px;left:" +
      Math.random() * 100 +
      "%;opacity:" +
      (Math.random() * 0.54 + 0.14) +
      ";animation-duration:" +
      (9 + Math.random() * 17) +
      "s;animation-delay:-" +
      Math.random() * 26 +
      's"></i>'
    );
  },
).join("");
weather();
async function get(url) {
  const res = await fetch(url, { signal: AbortSignal.timeout(18000) });
  if (!res.ok) throw new Error(String(res.status));
  return res.json();
}
function list(section, q = "", offset = 0, category = "") {
  return get(
    "/api/list?" +
      new URLSearchParams({ tab: section, q, offset, genre: category }),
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
function card(f) {
  return (
    '<button class="card" data-open="' +
    esc(f.code) +
    '"><span class="poster">' +
    image(f.poster) +
    (f.rank ? '<span class="rank">' + f.rank + "</span>" : "") +
    '<span class="code">#' +
    esc(f.code) +
    "</span>" +
    (f.ready ? icon("send", true, 17) : "") +
    '</span><span class="cardTitle">' +
    esc(f.title) +
    '</span><span class="cardSmall">' +
    (f.parts ? f.parts + " qism · " : "") +
    (f.ready ? "Telegramda ko‘rish" : "Video hali yo‘q") +
    "</span></button>"
  );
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
function metadata(f) {
  const info = f.info || {},
    labels = [f.year, ...(f.badges || [])].filter(Boolean);
  if (!f.badges?.length) labels.push(info.genres?.[0], info.age);
  if (f.parts) labels.push(f.parts + " qism");
  return (
    '<div class="meta">' +
    labels
      .filter(Boolean)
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
    winter = f.holiday || f.code === "9262";
  hero.classList.remove("shimmer");
  hero.innerHTML =
    image(f.banner || f.poster, false) +
    '<div class="heroCopy"><span class="label">' +
    icon(winter ? "snow" : "spark", false, 17) +
    (winter ? "Yangi yil tanlovi" : "Hafta premyerasi") +
    "</span><h1>" +
    esc(f.title) +
    "</h1>" +
    metadata(f) +
    '<div class="heroBtns"><button class="cta" data-open="' +
    f.code +
    '">' +
    icon(f.ready ? "play" : "info", f.ready, 17) +
    (f.ready ? "Kinoni ko‘rish" : "Film haqida") +
    "</button>" +
    bookmark(f) +
    "</div></div>" +
    '<div class="heroNav"><div class="dots">' +
    carousel
      .map(
        (_, n) =>
          '<button aria-label="' +
          (n + 1) +
          '-film" data-slide="' +
          n +
          '" class="' +
          (n === index ? "current" : "") +
          '"></button>',
      )
      .join("") +
    '</div><button class="round" aria-label="Avvalgi film" data-slide="' +
    (index - 1) +
    '">' +
    icon("prev") +
    '</button><button class="round" aria-label="Keyingi film" data-slide="' +
    (index + 1) +
    '">' +
    icon("next") +
    "</button></div>";
  if (!motion.matches) timer = setTimeout(advance, 12000);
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
  if (Math.abs(dx) > 46) slide(index - Math.sign(dx));
};
function failure(node) {
  node.innerHTML =
    '<div class="empty">Yuklab bo‘lmadi. <button data-retry>Qayta urinish</button></div>';
}
function home() {
  const landing = get("/api/home").catch(async () => {
    const names = [
      "featured",
      ...Object.keys(sections).filter((k) => k !== "popular"),
    ];
    const lists = await Promise.all(names.map((name) => list(name)));
    return Object.fromEntries(names.map((name, i) => [name, lists[i].items]));
  });
  landing
    .then(({ featured: items }) => {
      carousel = items.sort(
        (a, b) => Number(b.code === "9262") - Number(a.code === "9262"),
      );
      if (!items.length) hero.hidden = true;
      else slide(0);
    })
    .catch(() => failure(hero));
  for (const [k, [title, symbol]] of Object.entries(sections)) {
    const section = document.createElement("section");
    section.className = k;
    section.innerHTML =
      '<div class="sectionHead"><h2>' +
      icon(symbol) +
      title +
      (k === "popular" ? '<span class="topLabel">TOP 10</span>' : "") +
      '</h2><div class="railNav"><button data-scroll="-1" aria-label="Oldingi filmlar">' +
      icon("prev", false, 15) +
      '</button><button data-scroll="1" aria-label="Keyingi filmlar">' +
      icon("next", false, 15) +
      '</button><button class="see" data-tab="' +
      k +
      '">Barchasi' +
      icon("next", false, 16) +
      '</button></div></div><div class="strip">' +
      '<div class="card"><span class="poster shimmer"></span></div>'.repeat(6) +
      "</div>";
    $("#shelves").append(section);
    landing
      .then((data) => {
        const items = data[k] || [];
        if (!items.length) {
          section.remove();
          return;
        }
        section.querySelector(".strip").innerHTML = items
          .slice(0, 12)
          .map(card)
          .join("");
      })
      .catch(() => failure(section));
  }
}
function empty(text) {
  return '<div class="empty">' + esc(text) + "</div>";
}
async function browse(k, more = false, search = false) {
  const id = ++request;
  if (!search) input.value = "";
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
  $("#genres").innerHTML = ["saved", "popular"].includes(k)
    ? ""
    : genreButtons();
  $("#filters").innerHTML =
    k === "saved"
      ? ""
      : ["all", "movies", "series", "winter", "ready"]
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
  $("#more").hidden = true;
  if (!more) {
    pageOffset = 0;
    grid.innerHTML =
      '<div class="card"><span class="poster shimmer"></span></div>'.repeat(6);
  }
  if (k === "saved") {
    grid.innerHTML =
      Object.values(saved).filter((f) => f.ready).reverse().map(card).join("") ||
      empty(
        "Saqlash belgisini bosing. Tanlagan kinolaringiz shu yerda turadi.",
      );
    return;
  }
  try {
    const result = await list(k, q, pageOffset, genre);
    if (id !== request) return;
    if (!more) grid.innerHTML = "";
    grid.insertAdjacentHTML(
      "beforeend",
      result.items.map(card).join("") ||
        empty(
          k === "ready"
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
        input.value.trim() || genre
          ? ["all", "movies", "series", "winter", "ready"].includes(tab)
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
    facts = { ...(i.facts || {}) };
  delete facts.Nomi;
  if (facts.Davomiyligi)
    facts.Davomiyligi = facts.Davomiyligi.replace(
      /(\d)(soat|min)/g,
      "$1 $2",
    ).replaceAll("|", " ");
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
  const isSeries = f.numbers.length > 1 || f.numbers[0] !== 1;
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
          (q === 0 ? "Asl sifat" : q + "p") +
          "</button>",
      )
      .join("") +
    '</div><div class="row"><button class="cta" data-send>' +
    icon("play", true, 17) +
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
    };
  try {
    localStorage.setItem("globus:saved", JSON.stringify(saved));
  } catch {}
  document
    .querySelectorAll('[data-save="' + code + '"]')
    .forEach((b) => (b.outerHTML = bookmark(item)));
  if (tab === "saved") browse("saved");
}
document.addEventListener("click", (event) => {
  const b = event.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  if (d.tab) {
    clearTimeout(typing);
    genre = "";
    browse(d.tab);
  } else if (d.genre !== undefined) {
    clearTimeout(typing);
    genre = d.genre;
    browse(tab === "home" ? "all" : tab, false, true);
  } else if (d.scroll) {
    const row = b.closest("section").querySelector(".strip");
    row.scrollBy({
      left: Number(d.scroll) * row.clientWidth * 0.82,
      behavior: motion.matches ? "instant" : "smooth",
    });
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
const initial = new URLSearchParams(location.search).get("film");
if (/^[0-9]{1,12}$/.test(initial)) detail(initial);
