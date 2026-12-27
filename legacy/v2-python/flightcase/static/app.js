// FlightCase : interface. Pas de framework, pas d'étape de compilation.

const $ = (id) => document.getElementById(id);

/** Crée un élément. Les textes passent toujours par des nœuds texte, jamais par innerHTML. */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key in el && key !== "list") el[key] = value;
    else el.setAttribute(key, value);
  }
  el.append(...children.flat().filter((c) => c != null && c !== false));
  return el;
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(`/api/${path}`, body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-FlightCase": "1" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("FlightCase ne répond plus. Relance FlightCase.command, puis recharge cette page.");
  }
  if (response.status === 404 || response.status === 405) {
    throw new Error("Le moteur de FlightCase n’est pas lancé. Dans le Terminal, tape ./FlightCase.command");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Une erreur inattendue est survenue.");
  return data;
}

// Mise en forme

const number = (n, digits) => n.toLocaleString("fr-BE", { maximumFractionDigits: digits });
const formatSize = (bytes) => bytes >= 1e9 ? `${number(bytes / 1e9, 1)} Go` : bytes >= 1e6 ? `${number(bytes / 1e6, 0)} Mo` : `${number(Math.max(1, bytes / 1e3), 0)} Ko`;
function formatTime(seconds) {
  const s = Math.round(seconds), pad = (n) => String(n).padStart(2, "0");
  const [hours, minutes] = [Math.floor(s / 3600), Math.floor(s / 60) % 60];
  return hours ? `${hours}:${pad(minutes)}:${pad(s % 60)}` : `${minutes}:${pad(s % 60)}`;
}
const BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";
const thumbnail = (id) => h("img", { className: "thumb", src: `https://i.ytimg.com/vi/${id}/mqdefault.jpg`, alt: "", loading: "lazy", onerror: (e) => { e.target.onerror = null; e.target.src = BLANK; } });

// Formats proposés

const VIDEO = {
  mp4: "Se lit partout : Mac, iPhone, télé, Windows.",
  mkv: "Garde les meilleurs flux d’origine, HDR compris. À lire avec IINA ou VLC.",
  webm: "Le format natif de YouTube (VP9 et Opus). Pratique pour le web.",
};
const AUDIO = {
  mp3: "Se lit absolument partout.",
  m4a: "Le son AAC de YouTube, sans réencodage. Le meilleur choix sur Mac et iPhone.",
  opus: "Le meilleur son fourni par YouTube, sans réencodage. À lire avec IINA ou VLC.",
  flac: "Pour le montage. Fichier lourd, sans gain de qualité par rapport à l’original.",
  wav: "Pour le montage. Fichier très lourd, sans gain de qualité par rapport à l’original.",
};
const PLAYLIST_QUALITIES = [null, 2160, 1440, 1080, 720, 480, 360];
const nameOf = (label) => (label === 2160 ? "4K" : label === 4320 ? "8K" : `${label}p`);

// Choix retenus d'une visite à l'autre

const DEFAULTS = { kind: "video", video: "mp4", audio: "mp3", label: 1080, bitrate: 192, embed: true };
let prefs = { ...DEFAULTS };
try { prefs = { ...DEFAULTS, ...JSON.parse(localStorage.getItem("flightcase") || "{}") }; } catch { /* stockage indisponible */ }
if (!VIDEO[prefs.video]) prefs.video = "mp4";
if (!AUDIO[prefs.audio]) prefs.audio = "mp3";
function remember(changes) {
  Object.assign(prefs, changes);
  try { localStorage.setItem("flightcase", JSON.stringify(prefs)); } catch { /* idem */ }
}

let media = null;        // réponse de l'analyse
let selected = new Set(); // vidéos cochées d'une playlist
let subtitles = "";
let convert = true;

// Analyse

let request = 0;
async function analyze(playlist = false) {
  const url = $("url").value.trim();
  const current = ++request;
  $("message").textContent = "";
  if (!url) {
    $("message").textContent = "Colle d’abord un lien YouTube.";
    $("url").focus();
    return;
  }
  const button = $("analyze");
  button.textContent = "Analyse…";
  button.setAttribute("aria-disabled", "true");
  $("live").textContent = "Analyse du lien en cours";
  try {
    const answer = await api("analyze", { url, playlist });
    if (current !== request) return;
    media = answer;
    selected = new Set((media.entries || []).map((e) => e.id));
    subtitles = "";
    convert = true;
    renderResult();
    $("live").textContent = `${media.title} : prêt à télécharger`;
  } catch (error) {
    if (current !== request) return;
    media = null;
    $("result").hidden = true;
    $("message").textContent = error.message;
  } finally {
    if (current === request) {
      button.textContent = "Analyser";
      button.removeAttribute("aria-disabled");
    }
  }
}

// Choix courant

function qualities(format = prefs.video) {
  if (media.type === "playlist") return PLAYLIST_QUALITIES.map((q) => ({ res: q, label: q }));
  return media.qualities.filter((q) => q.files[format]);
}

/** La qualité préférée si elle existe, sinon la plus proche en dessous. */
function currentQuality() {
  const list = qualities();
  return list.find((q) => q.label === prefs.label)
    || (prefs.label == null ? list[0] : list.find((q) => q.label != null && q.label <= prefs.label))
    || list.at(-1);
}

function currentChoice() {
  const isVideo = prefs.kind === "video";
  const format = isVideo ? prefs.video : prefs.audio;
  const quality = isVideo ? currentQuality() : null;
  const file = quality?.files?.[format];
  let size = file?.size ?? null;
  if (!isVideo && media.duration) {
    const rate = { mp3: prefs.bitrate, m4a: 130, opus: 130, wav: 1536 }[format];
    size = rate ? rate * 125 * media.duration : null;
  }
  return { isVideo, format, quality, size, needsH264: format === "mp4" && !!file && !file.h264 };
}

// Affichage du résultat

const row = (name, ...content) => h("div", { className: "row" }, h("span", { className: "name" }, name), h("div", {}, content));

function radios(style, name, legend, options, value, onpick, hint) {
  return row(legend,
    h("div", { className: style, role: "radiogroup", "aria-label": legend }, options.map((o) => h("label", {},
      h("input", { type: "radio", name, value: String(o.value), checked: o.value === value, onchange: () => onpick(o.value) }),
      h("span", {}, o.text, o.note && h("small", {}, o.note))))),
    hint && h("p", { className: "hint" }, hint));
}

function pick(changes) {
  const focused = document.activeElement?.name;
  remember(changes);
  renderResult();
  if (focused) document.querySelector(`#result input[name="${focused}"]:checked`)?.focus();
}

function renderMedia() {
  const isPlaylist = media.type === "playlist";
  const detail = isPlaylist ? `${media.entries.length} vidéos` : media.duration ? formatTime(media.duration) : "";
  return h("div", { className: "media" },
    thumbnail(isPlaylist ? media.entries[0].id : media.id),
    h("div", {}, h("h2", { className: "clamp" }, media.title),
      h("p", { className: "by" }, [media.channel, detail].filter(Boolean).join(", "))));
}

function renderEntries() {
  const update = () => { $("go").textContent = goLabel(); };
  const toggleAll = () => {
    selected = new Set(selected.size === media.entries.length ? [] : media.entries.map((e) => e.id));
    list.querySelectorAll("input").forEach((i) => { i.checked = selected.has(i.value); });
    update();
  };
  const list = h("ul", { className: "entries" }, media.entries.map((e) => h("li", {}, h("label", {},
    h("input", { type: "checkbox", value: e.id, checked: selected.has(e.id), onchange: (ev) => { ev.target.checked ? selected.add(e.id) : selected.delete(e.id); update(); } }),
    thumbnail(e.id), h("span", { className: "title" }, e.title), h("span", { className: "time" }, e.duration ? formatTime(e.duration) : "")))));
  return h("div", { className: "playlist" },
    h("div", { className: "head" }, h("span", {}, "Vidéos à télécharger"), h("button", { type: "button", className: "link", onclick: toggleAll }, "Tout cocher ou décocher")),
    list,
    media.total > media.entries.length && h("p", { className: "hint" }, `Seules les ${media.entries.length} premières vidéos sur ${media.total} sont affichées.`));
}

/** Le bouton dit exactement ce qui va être téléchargé. */
function goLabel() {
  const { isVideo, format, quality, size } = currentChoice();
  const count = media.type === "playlist" ? selected.size : 1;
  const what = format.toUpperCase() + (isVideo && quality?.label ? ` ${nameOf(quality.label)}` : "");
  return count > 1 ? `Télécharger ${count} fichiers ${what}` : `Télécharger en ${what}${size ? ` (${formatSize(size)})` : ""}`;
}

function renderResult() {
  const { isVideo, format, quality, needsH264 } = currentChoice();
  const scroll = document.querySelector(".entries")?.scrollTop || 0;
  const controls = [
    radios("segments", "kind", "Contenu", [{ value: "video", text: "Vidéo" }, { value: "audio", text: "Son seul" }], prefs.kind, (kind) => pick({ kind })),
    isVideo
      ? radios("segments", "format", "Fichier", Object.keys(VIDEO).filter((f) => qualities(f).length).map((f) => ({ value: f, text: f.toUpperCase() })), format, (video) => pick({ video }), VIDEO[format])
      : radios("segments", "format", "Fichier", Object.keys(AUDIO).map((f) => ({ value: f, text: f.toUpperCase() })), format, (audio) => pick({ audio }), AUDIO[format]),
  ];

  if (isVideo) {
    controls.push(radios("chips", "quality", "Qualité",
      qualities().map((q) => ({
        value: q.label,
        text: q.label ? nameOf(q.label) + (q.fps > 30 ? ` ${q.fps} i/s` : "") : "La meilleure",
        note: q.files?.[format]?.size ? formatSize(q.files[format].size) : null,
      })), quality?.label, (label) => pick({ label }),
      media.type === "playlist" && (quality?.label == null || quality.label > 1080) && format === "mp4"
        ? "Au-delà de 1080p, QuickTime ne lit pas toujours ces fichiers. Utilise IINA ou VLC." : null));
  } else if (format === "mp3") {
    controls.push(radios("chips", "bitrate", "Qualité", [
      { value: 128, text: "128 kb/s", note: "léger" }, { value: 192, text: "192 kb/s", note: "conseillé" }, { value: 320, text: "320 kb/s", note: "maximum" },
    ], prefs.bitrate, (bitrate) => pick({ bitrate }), "YouTube diffuse le son autour de 130 kb/s : au-delà de 192, la différence ne s’entend pas."));
  }

  if (isVideo && media.subtitles?.length) {
    controls.push(row("Sous-titres", h("select", { "aria-label": "Sous-titres", onchange: (e) => { subtitles = e.target.value; } },
      h("option", { value: "" }, "Aucun"),
      media.subtitles.map((s) => h("option", { value: s.code, selected: s.code === subtitles }, s.auto ? `${s.name}, automatiques` : s.name)))));
  }
  controls.push(row("Options",
    needsH264 && h("label", { className: "check" },
      h("input", { type: "checkbox", checked: convert, onchange: (e) => { convert = e.target.checked; } }),
      h("span", {}, "Convertir pour QuickTime et iPhone", h("small", {}, "Quelques minutes de plus. Inutile avec IINA ou VLC."))),
    h("label", { className: "check" },
      h("input", { type: "checkbox", checked: prefs.embed, onchange: (e) => remember({ embed: e.target.checked }) }),
      h("span", {}, format === "webm" || format === "wav" ? "Ajouter le titre et la chaîne" : "Ajouter la pochette, le titre et la chaîne"))));

  $("result").replaceChildren(renderMedia(), h("form", { onsubmit: download },
    media.type === "playlist" && renderEntries(),
    h("div", { className: "rows" }, controls),
    h("div", { className: "actions" },
      h("button", { id: "go" }, goLabel()),
      media.in_playlist && h("button", { type: "button", className: "link", onclick: () => analyze(true) }, "Voir toute la playlist"))));
  $("result").hidden = false;
  if (scroll) document.querySelector(".entries").scrollTop = scroll;
}

async function download(event) {
  event.preventDefault();
  $("message").textContent = "";
  const { isVideo, format, quality, needsH264 } = currentChoice();
  const items = (media.type === "playlist" ? media.entries.filter((e) => selected.has(e.id)) : [media])
    .map(({ id, title, channel }) => ({ id, title, channel }));
  if (!items.length) {
    $("message").textContent = "Coche au moins une vidéo de la playlist.";
    $("message").scrollIntoView({ block: "center" });
    return;
  }
  try {
    await api("jobs", {
      items, format, res: isVideo ? quality?.res ?? null : null, bitrate: prefs.bitrate,
      subtitles: isVideo && subtitles ? subtitles : null, embed: prefs.embed, convert_h264: needsH264 && convert,
    });
    $("live").textContent = "Téléchargement lancé";
    await refresh();
    $("downloads").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "nearest" });
  } catch (error) {
    $("message").textContent = error.message;
    $("message").scrollIntoView({ block: "center" });
  }
}

// Liste des téléchargements

const rows = new Map();
const LABELS = { open: "Ouvrir", reveal: "Finder", remove: "Retirer", cancel: "Annuler", retry: "Réessayer" };
const isActive = (job) => job.status === "queued" || job.status === "running";

function describe(job) {
  const o = job.options;
  const what = o.format.toUpperCase() + (job.quality ? ` ${job.quality}` : o.format === "mp3" ? ` ${o.bitrate} kb/s` : "");
  if (job.status === "queued") return `${what}, en attente`;
  if (job.status === "canceled") return `${what}, annulé`;
  if (job.status === "error") return job.error;
  if (job.missing) return `${what}, fichier déplacé ou supprimé`;
  if (job.status === "done") return `${what}, ${formatSize(job.size)}`;
  if (job.step !== "Téléchargement") return `${what}, ${job.step.toLowerCase()}…`;
  return [`${what}, ${Math.min(99, Math.floor(job.progress * 100))} %`, job.speed && `${formatSize(job.speed)}/s`,
    job.eta != null && `reste ${formatTime(job.eta)}`].filter(Boolean).join(", ");
}

function actionsFor(job) {
  if (isActive(job)) return ["cancel"];
  if (job.status === "done" && !job.missing) return ["open", "reveal", "remove"];
  return ["retry", "remove"];
}

async function act(id, action) {
  try { await api(`jobs/${id}/${action}`, {}); } catch (error) { $("message").textContent = error.message; }
  refresh();
}

function renderJob(job) {
  let row = rows.get(job.id);
  if (!row) {
    const state = h("p", { className: "state" }), info = h("div", {}, h("p", { className: "title clamp" }, job.title), state), side = h("div", { className: "side" });
    row = { el: h("li", {}, thumbnail(job.video_id), info, side), info, state, side };
    rows.set(job.id, row);
  }
  row.el.className = `job ${job.status}`;
  row.state.textContent = describe(job);

  // Ne reconstruit les boutons que s'ils changent, pour garder le focus clavier.
  const actions = actionsFor(job), key = actions.join();
  if (row.key !== key) {
    row.key = key;
    row.bar?.remove();
    row.bar = isActive(job) ? h("div", { className: "bar", role: "progressbar", "aria-label": `Progression de ${job.title}`, "aria-valuemin": 0, "aria-valuemax": 100 }, h("i")) : null;
    if (row.bar) row.info.append(row.bar);
    row.side.replaceChildren(...actions.map((a) =>
      h("button", { type: "button", className: "link", onclick: () => act(job.id, a), "aria-label": `${LABELS[a]} : ${job.title}` }, LABELS[a])));
  }
  if (row.bar) {
    row.bar.style.setProperty("--p", job.progress);
    row.bar.setAttribute("aria-valuenow", Math.floor(job.progress * 100));
    row.bar.classList.toggle("busy", job.status === "running" && job.step !== "Téléchargement" && job.progress > 0);
  }
  if (row.status && row.status !== job.status) {
    if (job.status === "done") $("live").textContent = `${job.title} : téléchargé`;
    if (job.status === "error") $("live").textContent = `${job.title} : ${job.error}`;
  }
  row.status = job.status;
  return row.el;
}

let timer;
async function refresh() {
  clearTimeout(timer);
  let delay = 5000;
  try {
    const jobs = await api("jobs");
    const known = new Set(jobs.map((j) => j.id));
    for (const [id, row] of rows) if (!known.has(id)) { row.el.remove(); rows.delete(id); }
    jobs.forEach((job, i) => {
      const el = renderJob(job);
      if ($("jobs").children[i] !== el) $("jobs").insertBefore(el, $("jobs").children[i] || null);
    });
    const active = jobs.filter(isActive);
    $("downloads").hidden = !jobs.length;
    $("clear").hidden = jobs.length === active.length;
    if (active.length) delay = 500;
    const mean = active.reduce((sum, j) => sum + j.progress, 0) / (active.length || 1);
    document.title = active.length ? `${Math.floor(mean * 100)} % – FlightCase` : "FlightCase";
  } catch { /* serveur arrêté : on réessaie au prochain passage */ }
  clearTimeout(timer);
  timer = setTimeout(refresh, delay);
}

// Démarrage

$("search").addEventListener("submit", (e) => { e.preventDefault(); analyze(); });
$("url").addEventListener("input", () => { $("message").textContent = ""; });
$("url").addEventListener("paste", () => setTimeout(() => analyze()));
$("clear").addEventListener("click", async () => { await api("jobs/clear", {}).catch(() => {}); refresh(); });

// Coller ou déposer un lien n'importe où dans la page suffit.
function take(text) {
  if (!/youtu\.?be/i.test(text)) return false;
  $("url").value = text.trim();
  analyze();
  return true;
}
document.addEventListener("paste", (e) => {
  if (!e.target.closest?.("input, select")) take(e.clipboardData.getData("text"));
});
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => {
  e.preventDefault();
  take(e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text"));
});

api("status").then((s) => {
  $("folder").textContent = s.folder;
  $("setup").hidden = s.ffmpeg;
}).catch((error) => { $("message").textContent = error.message; });
refresh();
