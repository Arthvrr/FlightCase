// Moteur de FlightCase : une extension de live-server.
//
//   node moteur.js   à lancer une seule fois : installe yt-dlp et ffmpeg, et
//                    branche ce fichier dans live-server.
//   live-server      suffit ensuite : la page et les téléchargements marchent.

const { spawn, spawnSync } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");

const DOWNLOADS = path.join(os.homedir(), "Downloads");
const PARALLEL = 2;

// Homebrew d'abord : une vieille version de yt-dlp installée ailleurs échouerait sur YouTube.
const BIN = ["/opt/homebrew/bin", "/usr/local/bin", ...(process.env.PATH || "").split(path.delimiter)];
const ENV = { ...process.env, PATH: BIN.join(path.delimiter), PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" };
const which = (name) => BIN.map((dir) => path.join(dir, name)).find((file) => fs.existsSync(file));

/** Erreur dont le message peut être montré tel quel. */
class Refus extends Error {}

// ---------------------------------------------------------------- YouTube

const HOSTS = new Set(["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"]);

/** Seul l'identifiant est réutilisé : le texte collé n'atteint jamais la ligne de commande. */
function videoId(text) {
  let url;
  try {
    url = new URL(/^https?:\/\//i.test(text.trim()) ? text.trim() : `https://${text.trim()}`);
  } catch {
    throw new Refus("Ce n’est pas un lien YouTube.");
  }
  if (!HOSTS.has(url.hostname)) throw new Refus("Ce n’est pas un lien YouTube.");
  const parts = url.pathname.split("/").filter(Boolean);
  const id = url.hostname === "youtu.be" ? parts[0]
    : ["shorts", "live", "embed"].includes(parts[0]) ? parts[1]
      : url.searchParams.get("v");
  if (!/^[\w-]{11}$/.test(id || "")) throw new Refus("Ce lien ne mène pas à une vidéo. Ouvre la vidéo et copie son adresse.");
  return id;
}

const ERRORS = [
  [/private video/i, "Cette vidéo est privée."],
  [/members-only|join this channel/i, "Cette vidéo est réservée aux membres de la chaîne."],
  [/confirm your age|age-restricted/i, "Cette vidéo est soumise à une limite d’âge et demande un compte."],
  [/not a bot|HTTP Error 429/i, "YouTube limite les demandes depuis ta connexion. Réessaie dans quelques minutes."],
  [/in your country/i, "Cette vidéo n’est pas disponible dans ton pays."],
  [/premieres in|live event will begin/i, "Cette vidéo n’est pas encore sortie."],
  [/video unavailable|been removed|no longer available/i, "Cette vidéo n’existe pas ou n’est plus disponible."],
  [/HTTP Error 403|n challenge|signature|Requested format is not available/i, "YouTube a refusé. Mets yt-dlp à jour avec « brew upgrade yt-dlp », puis réessaie."],
  [/ff(mpeg|probe).*not (found|installed)/i, "ffmpeg est introuvable. Lance « brew install ffmpeg »."],
  [/No space left/i, "Il n’y a plus assez d’espace sur le disque."],
  [/resolve|unreachable|timed out|Connection (refused|reset)|URLError/i, "Impossible de joindre YouTube. Vérifie ta connexion internet."],
];
function explain(output) {
  const known = ERRORS.find(([pattern]) => pattern.test(output));
  if (known) return known[1];
  const line = output.split("\n").filter((l) => l.startsWith("ERROR:")).pop() || "";
  return `Échec : ${line.replace(/^ERROR:\s*(\[[^\]]+\]\s*)?/, "").slice(0, 200) || "yt-dlp s’est arrêté sans explication."}`;
}

const COMMON = ["--ignore-config", "--no-warnings", "--color", "never", "--no-playlist"];
const watchUrl = (id) => `https://www.youtube.com/watch?v=${id}`;

function analyze(id) {
  return new Promise((resolve, reject) => {
    const child = spawn(which("yt-dlp"), [...COMMON, "-J", "--", watchUrl(id)], { env: ENV, timeout: 90000 });
    const out = [], err = [];
    child.stdout.on("data", (d) => out.push(d));
    child.stderr.on("data", (d) => err.push(d));
    child.on("error", reject);
    child.on("close", (code) => {
      if (code !== 0) return reject(new Refus(explain(Buffer.concat(err).toString())));
      try { resolve(summarize(id, JSON.parse(Buffer.concat(out)))); } catch (error) { reject(error); }
    });
  });
}

const has = (codec) => Boolean(codec) && codec !== "none";
/** Petit côté de l'image, pour bien classer les vidéos verticales. */
const side = (f) => Math.min(f.width || 0, f.height || 0) || f.height || 0;
const rank = (codec, order) => { const i = order.findIndex((c) => codec.startsWith(c)); return i < 0 ? 99 : i; };
// Le H.264 (avc1) se lit partout, mais YouTube ne le fournit que jusqu'à 1080p.
const wantsH264 = (format, res) => format === "mp4" && res <= 1080;

function summarize(id, info) {
  if (info.is_live || info.live_status === "is_upcoming") throw new Refus("Ce direct n’est pas terminé. Reviens quand il sera fini.");
  const seconds = info.duration || 0;
  const size = (f) => (f ? f.filesize || f.filesize_approx || (f.tbr || 0) * 125 * seconds : 0);
  const videos = info.formats.filter((f) => has(f.vcodec) && side(f));
  const audios = info.formats.filter((f) => has(f.acodec) && !has(f.vcodec));
  const bestAudio = (ext) => {
    const pool = audios.filter((a) => a.ext === ext);
    return (pool.length ? pool : audios).reduce((a, b) => (!a || (b.abr || 0) > (a.abr || 0) ? b : a), null);
  };
  const qualities = [...new Set(videos.map(side))].sort((a, b) => b - a).map((res) => {
    const same = videos.filter((f) => side(f) === res);
    const sizes = {};
    for (const format of ["mp4", "mkv", "webm"]) {
      const pool = format === "webm" ? same.filter((f) => f.ext === "webm") : same;
      if (!pool.length) continue;
      const order = wantsH264(format, res) ? ["avc1", "hev1", "hvc1", "vp"] : ["av01", "vp", "hev1", "hvc1", "avc1"];
      const pick = [...pool].sort((a, b) => (b.fps || 0) - (a.fps || 0) || rank(a.vcodec, order) - rank(b.vcodec, order) || (b.tbr || 0) - (a.tbr || 0))[0];
      sizes[format] = Math.round(size(pick) && size(pick) + (has(pick.acodec) ? 0 : size(bestAudio(format === "mp4" ? "m4a" : "webm"))));
    }
    // Nom commercial : une vidéo 1920×800 est vendue comme « 1080p ».
    const named = same.map((f) => /^(\d{3,4})p/.exec(f.format_note || "")).find(Boolean);
    return { res, label: named ? Number(named[1]) : res, fps: Math.round(Math.max(...same.map((f) => f.fps || 0))), sizes };
  });
  return {
    id, title: info.title || id, channel: info.channel || info.uploader || "", duration: seconds, qualities,
    audio: { m4a: Math.round(size(bestAudio("m4a"))), opus: Math.round(size(bestAudio("webm"))) },
  };
}

const VIDEO = ["mp4", "mkv", "webm"];
const AUDIO = ["mp3", "m4a", "opus", "flac", "wav"];

function formatArgs({ format, res, bitrate }) {
  if (AUDIO.includes(format)) {
    const sort = { m4a: "lang,acodec:aac", opus: "lang,acodec:opus" }[format] || "lang";
    return ["-f", "ba/b", "-S", sort, "-x", "--audio-format", format, ...(format === "mp3" ? ["--audio-quality", `${bitrate}K`] : [])];
  }
  const sort = `lang,res:${res},fps`;
  if (format === "webm") return ["-f", "bv[ext=webm]+ba[ext=webm]/bv*+ba/b", "-S", `${sort},hdr:sdr`, "--merge-output-format", "webm/mkv"];
  if (format === "mkv") return ["-f", "bv*+ba/b", "-S", sort, "--merge-output-format", "mkv", "--remux-video", "mkv"];
  return ["-f", "bv*+ba/b", "-S", `${sort},${wantsH264(format, res) ? "vcodec:h264" : "vcodec"},hdr:sdr,acodec:aac`,
    "--merge-output-format", "mp4", "--remux-video", "mp4"];
}

function downloadArgs(job, folder) {
  return [...COMMON, "--newline", "--no-quiet", "--progress", "--no-mtime", "--concurrent-fragments", "4",
    "--progress-template", "download:@@progress %(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate,speed,eta})j",
    "--progress-template", "postprocess:@@step %(progress.{status,postprocessor})j",
    "--print", "before_dl:@@sizes %(requested_formats.:.filesize)j\t%(requested_formats.:.filesize_approx)j",
    "--print", "after_move:@@file %(filepath)j",
    "-P", folder, "-o", "%(title).180B.%(ext)s", ...formatArgs(job), "--embed-metadata",
    ...(["webm", "wav"].includes(job.format) ? [] : ["--embed-thumbnail", "--convert-thumbnails", "jpg"]),
    "--", watchUrl(job.video)];
}

// --------------------------------------------------------- Téléchargements

const jobs = new Map();
const children = new Map();
const active = (job) => job.status === "queued" || job.status === "running";

function add({ video, title, format, res, label, bitrate }) {
  const job = { id: crypto.randomUUID(), video, title, format, res, label, bitrate, status: "queued", step: "", progress: 0, speed: null, eta: null, file: null, size: null, error: null };
  jobs.set(job.id, job);
  next();
}

function next() {
  const all = [...jobs.values()];
  const free = PARALLEL - children.size;
  all.filter((j) => j.status === "queued").slice(0, Math.max(0, free)).forEach(run);
}

const STEPS = { Merger: "assemblage", VideoRemuxer: "assemblage", ExtractAudio: "conversion", EmbedThumbnail: "finitions", Metadata: "finitions" };
const parse = (text) => { try { return JSON.parse(text); } catch { return null; } };

function run(job) {
  // Dossier temporaire : annulé ou raté, un téléchargement ne laisse aucun morceau.
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "flightcase-"));
  const child = spawn(which("yt-dlp") || "yt-dlp", downloadArgs(job, folder), { env: ENV });
  children.set(job.id, child);
  Object.assign(job, { status: "running", step: "préparation" });

  let weights = null, stream = 0, produced = null, rest = "";
  const log = [];

  // Image et son arrivent l'un après l'autre : on pèse chacun par sa taille.
  function progress(data) {
    if (!weights || stream >= weights.length) return;
    let current = 0;
    if (data.status === "finished") stream += 1;
    else {
      const total = data.total_bytes || data.total_bytes_estimate;
      current = total ? Math.min(1, (data.downloaded_bytes || 0) / total) * weights[stream] : 0;
    }
    const sum = (list) => list.reduce((a, b) => a + b, 0);
    Object.assign(job, { step: "", progress: (sum(weights.slice(0, stream)) + current) / sum(weights), speed: data.speed, eta: data.eta });
  }

  function read(line) {
    const [, tag, text] = /^@@(\w+) (.*)$/.exec(line) || [];
    if (tag === "progress") progress(parse(text) || {});
    else if (tag === "file") produced = parse(text);
    else if (tag === "step") {
      const data = parse(text) || {};
      if (data.status === "started" && STEPS[data.postprocessor]) Object.assign(job, { step: STEPS[data.postprocessor], speed: null, eta: null });
    } else if (tag === "sizes") {
      const [exact, approx] = text.split("\t").map(parse).map((l) => (Array.isArray(l) ? l : []));
      const sizes = Array.from({ length: Math.max(exact.length, approx.length, 1) }, (_, i) => exact[i] || approx[i]);
      weights = sizes.every(Boolean) ? sizes : sizes.map(() => 1);
    } else if (line) { log.push(line); if (log.length > 40) log.shift(); }
  }

  const onData = (data) => {
    const lines = (rest + data).split("\n");
    rest = lines.pop();
    lines.forEach((l) => read(l.trim()));
  };
  child.stdout.setEncoding("utf8").on("data", onData);
  child.stderr.setEncoding("utf8").on("data", (d) => d.split("\n").forEach((l) => l && log.push(l)));

  let closed = false;
  function finish(code, failure) {
    if (closed) return;
    closed = true;
    read(rest.trim());
    children.delete(job.id);
    try {
      if (job.status === "running") {
        if (failure) throw failure;
        if (code !== 0 || !produced) throw new Refus(explain(log.join("\n")));
        job.file = deliver(produced, job.label);
        Object.assign(job, { status: "done", progress: 1, size: fs.statSync(job.file).size });
      }
    } catch (error) {
      Object.assign(job, { status: "error", error: error instanceof Refus ? error.message : explain(`ERROR: ${error.message}`) });
    }
    Object.assign(job, { step: "", speed: null, eta: null });
    fs.rmSync(folder, { recursive: true, force: true });
    next();
  }
  child.on("error", (error) => finish(1, error));
  child.on("close", (code) => finish(code));
}

/** Déplace le fichier dans Téléchargements, sans jamais en écraser un autre. */
function deliver(produced, label) {
  const { name, ext } = path.parse(produced);
  const base = label ? `${name} (${label}p)` : name;
  let target = path.join(DOWNLOADS, base + ext);
  for (let n = 2; fs.existsSync(target); n += 1) target = path.join(DOWNLOADS, `${base} ${n}${ext}`);
  fs.mkdirSync(DOWNLOADS, { recursive: true });
  try { fs.renameSync(produced, target); } catch { fs.copyFileSync(produced, target); }
  return target;
}

const ACTIONS = {
  cancel(job) {
    if (!active(job)) return;
    job.status = "canceled";
    const child = children.get(job.id);
    if (!child) return;
    child.kill("SIGINT"); // yt-dlp arrête alors aussi ffmpeg
    setTimeout(() => child.kill("SIGKILL"), 3000).unref();
  },
  retry(job) { if (!active(job)) { jobs.delete(job.id); add(job); } },
  remove(job) { if (!active(job)) jobs.delete(job.id); },
  reveal(job) { show(job, ["-R"]); },
  open(job) { show(job, []); },
};
function show(job, flags) {
  if (!job.file || !fs.existsSync(job.file)) throw new Refus("Le fichier a été déplacé ou supprimé.");
  const mac = process.platform === "darwin";
  spawn(mac ? "open" : "xdg-open", mac ? [...flags, job.file] : [flags.length ? path.dirname(job.file) : job.file], { stdio: "ignore" }).on("error", () => {});
}

// --------------------------------------------------------------- Requêtes

const LOCAL = new Set(["127.0.0.1", "localhost", "[::1]"]);

/** live-server écoute sur tout le réseau : on ne répond qu'à la page ouverte sur cet ordinateur. */
function trusted(req) {
  const ip = (req.socket.remoteAddress || "").replace("::ffff:", "");
  const host = req.headers.host || "";
  if (!["127.0.0.1", "::1"].includes(ip) || !LOCAL.has(host.replace(/:\d+$/, ""))) return false;
  const { origin } = req.headers;
  return origin ? origin.replace(/^https?:\/\//, "") === host : req.method === "GET";
}

async function body(req) {
  let text = "";
  for await (const chunk of req) {
    text += chunk;
    if (text.length > 10000) throw new Refus("Demande trop longue.");
  }
  return parse(text) || {};
}

async function answer(req, route) {
  if (route === "GET status") {
    return { folder: DOWNLOADS.replace(os.homedir(), "~"), missing: ["yt-dlp", "ffmpeg"].filter((tool) => !which(tool)) };
  }
  if (route === "GET jobs") return [...jobs.values()].reverse().map(({ file, ...job }) => ({ ...job, missing: job.status === "done" && !fs.existsSync(file) }));
  if (route === "POST analyze") {
    if (!which("yt-dlp")) throw new Refus("yt-dlp n’est pas installé. Dans le Terminal, lance « node moteur.js ».");
    return analyze(videoId(String((await body(req)).url || "")));
  }
  if (route === "POST jobs") {
    const b = await body(req);
    const video = VIDEO.includes(b.format);
    const valid = /^[\w-]{11}$/.test(b.video) && (video ? Number.isInteger(b.res) && Number.isInteger(b.label) : AUDIO.includes(b.format));
    if (!valid || (b.format === "mp3" && ![128, 192, 320].includes(b.bitrate))) throw new Refus("Choix de fichier invalide.");
    add({ video: b.video, title: String(b.title || b.video).slice(0, 300), format: b.format, res: video ? b.res : null, label: video ? b.label : null, bitrate: b.format === "mp3" ? b.bitrate : null });
    return {};
  }
  const [, id, action] = /^POST jobs\/([\w-]+)\/(\w+)$/.exec(route) || [];
  if (id && Object.hasOwn(ACTIONS, action)) {
    if (!jobs.has(id)) throw new Refus("Ce téléchargement n’existe plus.");
    ACTIONS[action](jobs.get(id));
    return {};
  }
  throw new Refus("Demande inconnue.");
}

// N'agit que si live-server sert ce dossier-ci, pas tes autres projets.
const here = fs.realpathSync(__dirname);
const real = (p) => { try { return fs.realpathSync(p); } catch { return null; } };
const enabled = real(process.cwd()) === here || process.argv.slice(2).some((a) => real(a) === here);

module.exports = function flightcase(req, res, pass) {
  const url = req.url.split("?")[0];
  if (!enabled || !url.startsWith("/api/")) return pass();
  const send = (status, data) => {
    res.writeHead(status, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" });
    res.end(JSON.stringify(data));
  };
  if (!trusted(req)) return send(403, { error: "Demande refusée." });
  answer(req, `${req.method} ${url.slice(5)}`).then(
    (data) => send(200, data),
    (error) => send(400, { error: error instanceof Refus ? error.message : `Erreur : ${error.message}` }),
  );
};

// ----------------------------------------------------------- Installation

function install() {
  console.log("\n1/2  Installation de yt-dlp et ffmpeg...\n");
  if (which("brew")) spawnSync(which("brew"), ["install", "yt-dlp", "ffmpeg"], { stdio: "inherit", env: ENV });
  const missing = ["yt-dlp", "ffmpeg"].filter((tool) => !which(tool));
  if (missing.length) {
    console.error(`\nIl manque encore : ${missing.join(", ")}. Installe Homebrew (https://brew.sh), puis relance « node moteur.js ».\n`);
    process.exit(1);
  }

  console.log("\n2/2  Branchement dans live-server...");
  // Un relais dans ~/.flightcase : si le projet est déplacé ou supprimé,
  // live-server continue de marcher normalement pour tes autres sites.
  const relay = path.join(os.homedir(), ".flightcase", "live-server.js");
  fs.mkdirSync(path.dirname(relay), { recursive: true });
  fs.writeFileSync(relay, `try { module.exports = require(${JSON.stringify(path.join(here, "moteur.js"))}); }\ncatch { module.exports = (req, res, next) => next(); }\n`);

  const file = path.join(os.homedir(), ".live-server.json");
  const config = fs.existsSync(file) ? parse(fs.readFileSync(file, "utf8")) : {};
  if (!config) {
    console.error(`\n${file} contient une erreur : corrige-le, puis relance « node moteur.js ».\n`);
    process.exit(1);
  }
  config.middleware = [...new Set([...(config.middleware || []), relay])];
  fs.writeFileSync(file, `${JSON.stringify(config, null, 2)}\n`);
  console.log("\nC’est prêt. Dans ce dossier, lance : live-server\n");
}

if (require.main === module) install();
