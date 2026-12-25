"use strict";
const $ = (id) => document.getElementById(id);
const video = $("video"), view = $("view");

// ---------------------------------------------------------------- helpers

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c != null));
  return node;
}

async function api(name, data = {}) {
  let response;
  try {
    response = await fetch("/api/" + name, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
    });
  } catch {
    throw new Error("ani-gui isn't running. Start it in Termux, then try again.");
  }
  const answer = await response.json();
  if (!response.ok) throw new Error(answer.error);
  return answer;
}

const settings = { dub: "", quality: "1080", autoplay: true };
try { Object.assign(settings, JSON.parse(localStorage.getItem("settings"))); } catch { /* defaults */ }
function saveSettings() {
  try { localStorage.setItem("settings", JSON.stringify(settings)); } catch { /* private mode */ }
}

// ---------------------------------------------------------------- AniList details

const infos = new Map();
async function loadInfos(ids) {
  const missing = [...new Set(ids)].filter((id) => !infos.has(id)).slice(0, 50);
  if (!missing.length) return;
  const query = `query($ids:[Int]){Page(perPage:50){media(id_in:$ids){
    id format seasonYear averageScore genres description coverImage{large extraLarge}}}}`;
  const response = await fetch("https://graphql.anilist.co", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, variables: { ids: missing.map(Number) } }),
  });
  for (const m of (await response.json()).data.Page.media) {
    const format = { TV: "TV series", TV_SHORT: "Short series", MOVIE: "Film", MUSIC: "Music video",
                     SPECIAL: "Special" }[m.format] ?? m.format;
    infos.set(String(m.id), {
      cover: m.coverImage?.large,
      art: m.coverImage?.extraLarge ?? m.coverImage?.large,
      brief: [format, m.seasonYear].filter(Boolean).join(", "),
      facts: [[format, m.seasonYear && `from ${m.seasonYear}`].filter(Boolean).join(" "),
              m.averageScore && `rated ${m.averageScore}%`, m.genres?.join(", ").toLowerCase()]
        .filter(Boolean).join(", "),
      about: new DOMParser().parseFromString(m.description ?? "", "text/html").body.textContent.trim(),
    });
  }
}

/** Calls back with each item's details once known. The app works without them. */
async function withInfo(items, use) {
  try { await loadInfos(items.map((i) => i.al)); } catch { /* offline, or AniList is down */ }
  for (const item of items) {
    const info = infos.get(item.al);
    if (info) use(info, item);
  }
}

// ---------------------------------------------------------------- pages

const PAGE = 100;    // long-running shows are split into ranges of this many episodes
let shown = 0;       // drops answers for pages the user has left
let current = null;  // the open show: { show, episodes, next, listed }

const showUrl = (al, title) => `#/show/${al}/${encodeURIComponent(title)}`;
const watchUrl = (al, ep) => `#/watch/${al}/${ep}`;

function meter(fraction) {
  const fill = el("i");
  fill.style.width = `${fraction * 100}%`;
  return el("span", { className: "meter" }, fill);
}

function message(text, retry) {
  view.replaceChildren(el("div", { className: "message" }, el("p", { textContent: text }),
    retry && el("button", { textContent: "Try again", onclick: retry })));
}

async function page(loading, load, draw) {
  const mine = ++shown;
  if (loading) {
    view.replaceChildren(el("div", { className: "message loading", role: "status" },
      el("p", { textContent: loading })));
  }
  window.scrollTo(0, 0);
  try {
    const data = await load();
    if (mine === shown) draw(data);
  } catch (e) {
    if (mine === shown) message(e.message, route);
  }
}

/** Full-width artwork with its text set like a subtitle. */
function artwork(tag, props, al, title, now, fraction) {
  const art = el(tag, { className: "art", ...props },
    el("span", { className: "subtitle" },
      el(tag === "div" ? "h1" : "span", { className: "title", textContent: title }),
      now && el("span", { className: "now", textContent: now })),
    fraction ? meter(fraction) : null);
  withInfo([{ al }], (info) => info.art && art.prepend(el("img", { src: info.art, alt: "" })));
  return art;
}

function covers(items, detail) {
  const later = [];
  const grid = el("div", { className: "covers" });
  for (const item of items) {
    const frame = el("span", { className: "frame" });
    if (item.progress) frame.append(meter(item.progress.pos / item.progress.dur));
    const line = el("span", { className: "detail", textContent: detail?.(item) ?? "" });
    grid.append(el("button", { className: "cover", onclick: () => open(item) },
      frame, el("span", { className: "title", textContent: item.title }), line));
    later.push({ al: item.al, frame, line });
  }
  withInfo(later, (info, { frame, line }) => {
    if (info.cover) frame.prepend(el("img", { src: info.cover, alt: "", loading: "lazy" }));
    if (!detail) line.textContent = info.brief;
  });
  return grid;
}

const ids = new Map();  // AniList id -> provider id, saves a lookup
let playOnOpen = false;
function open(item, play = false) {
  if (item.id) ids.set(item.al, item.id);
  playOnOpen = play;
  location.hash = showUrl(item.al, item.title);
}

function whereYouAre({ ep, progress }) {
  if (!progress) return `Watched episode ${ep}`;
  const minutes = Math.max(1, Math.ceil((progress.dur - progress.pos) / 60));
  return `Episode ${ep}, ${minutes} min left`;
}

function home() {
  page("", () => api("home"), ([latest, ...rest]) => {
    if (!latest) {
      message("Search for an anime below. What you watch will be waiting here.");
    } else {
      view.replaceChildren(
        artwork("button", { onclick: () => open(latest), ariaLabel: `Open ${latest.title}` },
          latest.al, latest.title, whereYouAre(latest),
          latest.progress && latest.progress.pos / latest.progress.dur),
        el("div", { className: "under-art" }, el("button", { className: "primary",
          textContent: latest.progress ? `Resume episode ${latest.ep}` : "Play next episode",
          onclick: () => open(latest, true) })));
      if (rest.length) {
        view.append(el("section", { className: "section" },
          el("h2", { textContent: "Continue watching" }), covers(rest, whereYouAre)));
      }
    }
    offerUpdate();
  });
}

function results(query) {
  $("query").value = query;
  page(`Searching for “${query}”`, () => api("search", { query }), (items) => {
    if (!items.length) return message(`Nothing found for “${query}”. Try the Japanese title, or fewer words.`);
    view.replaceChildren(el("section", { className: "section" },
      el("h1", { textContent: `Results for “${query}”` }), covers(items)));
  });
}

function showPage(al, title) {
  page(`Opening ${title}`, async () => {
    if (current?.show.al !== al) {
      current = await api("open", { al, title, id: ids.get(al) });
    } else {
      const eps = current.episodes.map((e) => e.ep);
      Object.assign(current, await api("state", { al, eps }));
    }
    return current;
  }, (opened) => {
    drawShow(opened);
    if (playOnOpen && opened.next) location.hash = watchUrl(al, opened.next);
    playOnOpen = false;
  });
}

function drawShow({ show, episodes, next, listed }) {
  const about = el("p", { className: "about" }), facts = el("p", { className: "facts" });
  about.onclick = () => about.classList.toggle("open");
  const now = episodes.findIndex((e) => e.ep === next);
  const watch = (ep) => { location.hash = watchUrl(show.al, ep); };
  withInfo([show], (info) => {
    facts.textContent = info.facts;
    about.textContent = info.about;
  });
  view.replaceChildren(
    artwork("div", {}, show.al, show.title),
    el("div", { className: "under-art" },
      next
        ? el("button", { className: "primary", onclick: () => watch(next),
            textContent: `${episodes[now].start == null ? "Play" : "Resume"} episode ${next}` })
        : el("p", { textContent: "No episodes are out yet." }),
      facts, about));
  if (next) view.append(episodeList(episodes, now, watch));
  if (listed) {
    view.append(el("button", { className: "quiet forget", textContent: "Remove from Continue watching",
      onclick: () => forget(show) }));
  }
}

function episodeList(episodes, now, watch) {
  const strip = el("div", { className: "episodes" });
  const draw = (from) => strip.replaceChildren(...episodes.slice(from, from + PAGE).map((e, i) =>
    el("button", {
      className: from + i === now ? "next" : e.seen ? "seen" : "",
      ariaLabel: `Episode ${e.ep}${e.seen ? ", watched" : ""}`,
      onclick: () => watch(e.ep),
    }, e.ep, e.fraction ? meter(e.fraction) : null)));
  const start = Math.floor(now / PAGE) * PAGE;
  draw(start);
  let range = null;
  if (episodes.length > PAGE) {
    range = el("select", { ariaLabel: "Episode range", onchange: () => draw(Number(range.value)) });
    for (let from = 0; from < episodes.length; from += PAGE) {
      const last = Math.min(from + PAGE, episodes.length) - 1;
      range.append(new Option(`${episodes[from].ep} to ${episodes[last].ep}`, from));
    }
    range.value = start;
  }
  return el("section", { className: "section" },
    el("div", { className: "heading" }, el("h2", { textContent: "Episodes" }), range), strip);
}

async function forget(show) {
  if (!confirm(`Remove “${show.title}”? This also removes it from ani-cli's history ` +
               "and forgets which episodes you watched.")) return;
  try {
    await api("remove", { al: show.al });
    location.hash = "#/";
  } catch (e) {
    alert(e.message);
  }
}

// ---------------------------------------------------------------- player

let playing = null;   // { show, ep, sources, index, saved, ready }
let hls = null;
let prepared = null;  // sources of the next episode, fetched near the end

const note = (text) => { $("watch-note").textContent = text; };
const neighbour = (ep, by) => {
  const i = current.episodes.findIndex((e) => e.ep === ep);
  return i < 0 ? undefined : current.episodes[i + by]?.ep;
};

function findSources(show, ep) {
  const wanted = { ...show, ep, dub: Boolean(settings.dub), quality: settings.quality };
  const key = JSON.stringify(wanted);
  if (prepared?.key !== key) {
    const mine = prepared = { key, sources: api("play", wanted) };
    mine.sources.catch(() => { if (prepared === mine) prepared = null; });
  }
  return prepared.sources;
}

async function playEpisode(ep) {
  save();
  unload();
  const { show } = current;
  const mine = playing = { show, ep, sources: [], index: 0, saved: 0, ready: false };
  $("watch-title").textContent = show.title;
  $("watch-episode").textContent = `Episode ${ep}`;
  $("previous").disabled = !neighbour(ep, -1);
  $("next").disabled = !neighbour(ep, 1);
  $("source").replaceChildren();
  note("Finding sources");
  if ("mediaSession" in navigator) {
    const cover = infos.get(show.al)?.cover;
    navigator.mediaSession.metadata = new MediaMetadata({
      title: `Episode ${ep}`, artist: show.title, artwork: cover ? [{ src: cover }] : [] });
    navigator.mediaSession.setActionHandler("nexttrack", neighbour(ep, 1) ? () => go(1) : null);
    navigator.mediaSession.setActionHandler("previoustrack", neighbour(ep, -1) ? () => go(-1) : null);
  }
  try {
    const sources = await findSources(show, ep);
    if (playing !== mine) return;
    prepared = null;  // links expire, so a second try gets new ones
    mine.sources = sources;
    $("source").replaceChildren(...sources.map((s, i) => new Option(s.name, i)));
    load(0, current.episodes.find((e) => e.ep === ep)?.start ?? 0);
  } catch (e) {
    if (playing === mine) note(e.message);
  }
}

function unload() {
  hls?.destroy();
  hls = null;
  if (playing) playing.ready = false;
  video.querySelectorAll("track").forEach((t) => t.remove());
  video.removeAttribute("src");
  video.load();
}

function load(index, start) {
  const mine = playing, source = mine.sources[index];
  unload();
  mine.index = index;
  mine.start = start;
  mine.problem = "";
  $("source").value = index;
  note(`Loading ${source.name}`);
  if (source.sub) {
    const track = el("track", { kind: "subtitles", label: "English", srclang: "en", src: source.sub });
    track.default = true;
    track.onerror = () => {
      if (playing !== mine || mine.index !== index) return;
      mine.problem = "Subtitles didn't load. Pick another source below if you need them.";
      if (mine.ready) note(mine.problem);
    };
    video.append(track);
  }
  if (source.hls && Hls.isSupported()) {
    hls = new Hls({ startPosition: start || -1, maxBufferLength: 60, backBufferLength: 60,
                    manifestLoadingMaxRetry: 1, levelLoadingMaxRetry: 1, fragLoadingMaxRetry: 3 });
    hls.on(Hls.Events.ERROR, (_, e) => {
      if (!e.fatal || playing !== mine) return;
      if (e.type === Hls.ErrorTypes.MEDIA_ERROR && !mine.recovered) {
        mine.recovered = true;
        hls.recoverMediaError();
      } else {
        failed(mine, e.details);
      }
    });
    hls.loadSource(source.url);
    hls.attachMedia(video);
  } else {
    video.src = source.url;
    if (start) video.addEventListener("loadedmetadata", () => { video.currentTime = start; }, { once: true });
  }
  // Refused when the page was opened without a tap; the play button still works.
  video.play().catch(() => {});
}

function failed(mine, why) {
  const at = mine.ready ? video.currentTime : mine.start;
  if (mine.index + 1 < mine.sources.length) return load(mine.index + 1, at);
  unload();
  note(`None of the sources worked (${why}). Check your connection, or pick a source to try again.`);
}

function save(ended = false) {
  const p = playing;
  if (!p?.ready || (video.ended && !ended) || !(video.duration > 0) || !isFinite(video.duration)) return;
  // The start of an episode is no progress, unless the user went back there.
  if (!ended && video.currentTime < 5) return;
  p.saved = Date.now();
  const body = JSON.stringify({ ...p.show, ep: p.ep, pos: video.currentTime, dur: video.duration, ended });
  // Also delivered while the page is closing.
  navigator.sendBeacon("/api/progress", new Blob([body], { type: "application/json" }));
}

function go(by) {
  const ep = playing && neighbour(playing.ep, by);
  // Replaces the entry, so Back leads to the show and not through every episode.
  if (ep) location.replace(watchUrl(playing.show.al, ep));
}

video.addEventListener("playing", () => {
  if (!playing) return;
  playing.ready = true;
  note(playing.problem);
});
video.addEventListener("waiting", () => { if (playing?.ready) note("Buffering"); });
video.addEventListener("pause", () => save());
video.addEventListener("timeupdate", () => {
  if (!playing?.ready) return;
  if (Date.now() - playing.saved > 5000) save();
  const next = neighbour(playing.ep, 1);
  if (settings.autoplay && next && !playing.preparing && video.duration - video.currentTime < 60) {
    playing.preparing = true;
    findSources(playing.show, next).catch(() => {});
  }
});
video.addEventListener("ended", () => {
  if (!playing) return;
  save(true);
  if (settings.autoplay && neighbour(playing.ep, 1)) go(1);
  else note("Finished.");
});
video.addEventListener("error", () => {
  if (playing?.sources.length && !hls && video.getAttribute("src")) failed(playing, "format not supported");
});
document.addEventListener("visibilitychange", () => { if (document.hidden) save(); });
window.addEventListener("pagehide", () => save());

$("all-episodes").onclick = () => history.back();
$("previous").onclick = () => go(-1);
$("next").onclick = () => go(1);
$("skip").onclick = () => {
  if (playing?.ready) video.currentTime = Math.min(video.currentTime + 85, video.duration - 1);
};
$("source").onchange = () => {
  load(Number($("source").value), playing.ready ? video.currentTime : playing.start);
};

// ---------------------------------------------------------------- navigation

function route() {
  const [name = "", a = "", b = ""] = location.hash.slice(2).split("/").map(decodeURIComponent);
  const watching = name === "watch" && current?.show.al === a;
  if (name === "watch" && !watching) return location.replace("#/");  // reloaded: the show is gone
  if (!watching && playing) {
    save();
    unload();
    playing = null;
  }
  $("watch").hidden = !watching;
  view.hidden = watching;
  $("bar").hidden = watching;
  $("back").hidden = !name;
  if (watching) {
    shown++;
    playEpisode(b);
  } else if (name === "search") results(a);
  else if (name === "show") showPage(a, b);
  else home();
}
window.addEventListener("hashchange", route);

$("back").onclick = () => {
  // Opened directly at a page there is nothing to go back to.
  if (history.length > 1) history.back(); else location.hash = "#/";
};
$("search").onsubmit = (e) => {
  e.preventDefault();
  const query = $("query").value.trim();
  if (!query) return;
  $("query").blur();
  const url = `#/search/${encodeURIComponent(query)}`;
  if (location.hash === url) route(); else location.hash = url;
};

$("dub").value = settings.dub;
$("quality").value = settings.quality;
$("autoplay").checked = settings.autoplay;
$("settings-open").onclick = async () => {
  $("settings").showModal();
  if (update) showUpdate();
  $("version").textContent = await runningVersion() ?? "";
};
$("settings").onchange = () => {
  Object.assign(settings, { dub: $("dub").value, quality: $("quality").value,
                            autoplay: $("autoplay").checked });
  saveSettings();
};
$("quit").onclick = async () => {
  save();
  try { await api("quit"); } catch { /* it's gone either way */ }
  $("settings").close();
  unload();
  playing = null;
  $("watch").hidden = true;
  view.hidden = false;
  $("bar").hidden = true;
  message("ani-gui has stopped. Start it from Termux to use it again.");
};

// ---------------------------------------------------------------- updates

const DAY = 24 * 60 * 60 * 1000;
let update = null;

/** Looks once a day, quietly: being offline is no reason to bother anyone. */
async function offerUpdate() {
  try {
    if (!update && Date.now() - (localStorage.getItem("update-checked") ?? 0) > DAY) {
      update = await api("check-update");
      if (!update.available) localStorage.setItem("update-checked", Date.now());
    }
  } catch { return; }
  if (!update?.available || location.hash.length > 2 || view.querySelector(".update")) return;
  view.prepend(el("div", { className: "update" },
    el("p", { textContent: `Version ${update.version} is ready. ${update.notes}` }),
    el("button", { className: "primary", textContent: "Update", onclick: installUpdate })));
}

async function installUpdate() {
  $("settings").close();
  $("bar").hidden = true;
  const mine = ++shown;  // keeps other pages from drawing over this
  view.replaceChildren(el("div", { className: "message loading", role: "status" },
    el("p", { textContent: "Updating ani-gui" })));
  try {
    const { version } = await api("install-update");
    for (let tries = 0; tries < 60; tries++) {
      await new Promise((resolve) => setTimeout(resolve, 500));
      if (await runningVersion() === version) return location.reload();
    }
    message("The update is installed, but ani-gui didn't start again. Start it from Termux.");
  } catch (e) {
    $("bar").hidden = false;
    if (mine === shown) message(e.message, route);
  }
}

async function runningVersion() {
  try {
    return (await (await fetch("/api/ping")).json()).version;
  } catch {
    return null;  // restarting
  }
}

function showUpdate() {
  $("update-check").textContent = update.available ? "Update" : "Check for updates";
  $("update-note").textContent = update.available
    ? `Version ${update.version} is ready. ${update.notes}` : "You have the newest version.";
}

$("update-check").onclick = async () => {
  if (update?.available) return installUpdate();
  $("update-note").textContent = "Checking";
  try {
    update = await api("check-update");
    showUpdate();
  } catch (e) {
    $("update-note").textContent = e.message;
  }
};

navigator.serviceWorker?.register("/sw.js").catch(() => {});
route();
