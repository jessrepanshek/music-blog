#!/usr/bin/env python3
"""
A browser form for writing reviews, running only on your own computer.

Start it from the blog folder:
  python3 tools/review_form.py

It opens http://127.0.0.1:8001 in your browser. Look up an album or song,
fill in the rating and review, and click Save draft or Publish: it writes
the Markdown file and cover image into the blog, just like new_review.py.
Press Ctrl+C in Terminal to stop it.

Only reachable from this computer. Standard library only; needs
new_review.py in the same folder.
"""

import json
import sys
import urllib.parse
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import new_review as nr  # noqa: E402

HOST, PORT = "127.0.0.1", 8001


def lookup(artist, title, song):
    results = [nr.simplify_itunes(r, song) for r in nr.search_itunes(artist, title, song)]
    return {"results": results}


def enrich(artist, title, song):
    year, tags, rg_id = nr.search_musicbrainz(artist, title, song)
    art = f"https://coverartarchive.org/release-group/{rg_id}/front-500" if rg_id else ""
    return {"year": year or "", "tags": tags, "art": art}


def save(d):
    song = bool(d.get("song"))
    artist = (d.get("artist") or "").strip()
    title = (d.get("title") or "").strip()
    album = (d.get("album") or "").strip()
    if not song:
        album = album or title
        title = album
    if not artist or not title:
        raise ValueError("Artist and title are required.")

    image = ""
    if d.get("art"):
        image = nr.save_cover(d["art"].strip(), artist, album or title)

    date = None
    if d.get("date"):
        date = datetime.strptime(d["date"], "%Y-%m-%dT%H:%M").astimezone()

    if song:
        body = "## Thoughts\n\n" + (d.get("thoughts") or "").strip() + "\n"
    else:
        tracks = [t.strip().lstrip("-* ").strip() for t in (d.get("tracks") or "").splitlines()]
        tracks = [t for t in tracks if t]
        body = ("## First impressions\n\n" + (d.get("impressions") or "").strip() + "\n\n"
                "## Favorite tracks\n\n" + ("\n".join(f"- {t}" for t in tracks) or "- ") + "\n")

    rating = float(d["rating"]) if d.get("rating") else None
    rank = int(d["rank"]) if str(d.get("rank") or "").strip() else None
    tags = [t.strip().lower() for t in d.get("tags", []) if t.strip()]

    post = nr.write_post(
        artist, title, album=album, song=song, released=(d.get("year") or "").strip(),
        tags=tags, rating=rating, rank=rank, youtube=d.get("youtube") or "",
        image=image, description=d.get("description") or "", body=body,
        draft=bool(d.get("draft")), date=date, embed_video=bool(d.get("embed")))
    return {"path": post.as_posix(), "image": image}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, code=200):
        self.send(code, json.dumps(obj))

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        song = q.get("song") == "1"
        try:
            if url.path == "/":
                self.send(200, PAGE, "text/html")
            elif url.path == "/api/lookup":
                self.send_json(lookup(q.get("artist", ""), q.get("title", ""), song))
            elif url.path == "/api/enrich":
                self.send_json(enrich(q.get("artist", ""), q.get("title", ""), song))
            elif url.path == "/api/tags":
                self.send_json({"tags": nr.existing_tags()})
            else:
                self.send_json({"error": "Not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)

    def do_POST(self):
        if self.path != "/api/save":
            return self.send_json({"error": "Not found"}, 404)
        # Only accept saves from this page, not from other websites
        origin = self.headers.get("Origin", "")
        if origin and origin not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"):
            return self.send_json({"error": "Forbidden"}, 403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
            self.send_json(save(data))
        except (ValueError, FileExistsError) as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:
            self.send_json({"error": f"Something went wrong: {e}"}, 500)

    def log_message(self, fmt, *args):
        if "/api/save" in (args[0] if args else ""):
            sys.stderr.write("  " + (fmt % args) + "\n")


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>New review</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@300;400;500&family=VT323&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #0b0b0b; --surface: rgba(18,18,24,.92); --surface-alt: rgba(25,25,35,.85);
    --primary: rgb(70,35,170); --accent: rgb(56,217,255); --accent-soft: rgba(56,217,255,.2);
    --text: #dddddd; --muted: #9fa7c3; --border: rgba(56,217,255,.18); --border-hover: rgba(56,217,255,.55);
    --danger: #ff6b8b; --ok: #6bffb0;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text); font: 15px/1.55 "IBM Plex Mono", monospace; }
  main { max-width: 860px; margin: 0 auto; padding: 2rem 1.25rem 4rem; }
  h1 { font: 400 2.6rem/1 "VT323", monospace; color: var(--accent); margin: 0 0 .25rem; letter-spacing: .02em; }
  .sub { color: var(--muted); margin: 0 0 1.75rem; }
  section { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 1.25rem; margin-bottom: 1.25rem; }
  h2 { font: 400 1.6rem/1 "VT323", monospace; color: var(--accent); margin: 0 0 1rem; }
  label { display: block; font-size: .8rem; color: var(--muted); margin-bottom: .3rem; text-transform: uppercase; letter-spacing: .06em; }
  input, textarea, select { width: 100%; background: var(--surface-alt); color: var(--text); border: 1px solid var(--border);
    border-radius: 7px; padding: .55rem .7rem; font: inherit; }
  input:focus, textarea:focus { outline: none; border-color: var(--border-hover); box-shadow: 0 0 0 3px var(--accent-soft); }
  textarea { resize: vertical; min-height: 7rem; }
  .row { display: grid; gap: 1rem; grid-template-columns: 1fr 1fr; margin-bottom: 1rem; }
  .row.three { grid-template-columns: 1fr 1fr 1fr; }
  .field { margin-bottom: 1rem; }
  @media (max-width: 640px) { .row, .row.three { grid-template-columns: 1fr; } }
  button { font: inherit; cursor: pointer; border-radius: 999px; padding: .55rem 1.2rem; border: 1px solid var(--border-hover);
    background: transparent; color: var(--accent); }
  button:hover { background: var(--accent-soft); }
  button.primary { background: var(--primary); border-color: var(--primary); color: #fff; }
  button.primary:hover { filter: brightness(1.2); }
  button:disabled { opacity: .5; cursor: wait; }
  .seg { display: inline-flex; border: 1px solid var(--border); border-radius: 999px; overflow: hidden; margin-bottom: 1rem; }
  .seg button { border: 0; border-radius: 0; color: var(--muted); }
  .seg button.on { background: var(--accent-soft); color: var(--accent); }
  .results { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: .75rem; margin-top: 1rem; }
  .result { text-align: left; border: 1px solid var(--border); border-radius: 10px; padding: .5rem; background: var(--surface-alt);
    color: var(--text); font-size: .8rem; line-height: 1.35; }
  .result img { width: 100%; aspect-ratio: 1; object-fit: cover; border-radius: 6px; display: block; margin-bottom: .4rem; }
  .result.on { border-color: var(--accent); box-shadow: 0 0 18px var(--accent-soft); }
  .result .muted, .muted { color: var(--muted); }
  .cover-wrap { display: grid; grid-template-columns: 160px 1fr; gap: 1rem; align-items: start; }
  .cover { width: 160px; aspect-ratio: 1; border-radius: 8px; border: 1px solid var(--border); background: var(--surface-alt);
    object-fit: cover; display: block; }
  @media (max-width: 640px) { .cover-wrap { grid-template-columns: 1fr; } }
  .stars { display: flex; gap: .15rem; font-size: 1.9rem; user-select: none; }
  .star { position: relative; width: 1em; height: 1em; cursor: pointer; color: #3a3f55; line-height: 1; }
  .star::before { content: "★"; position: absolute; inset: 0; }
  .star .fill { position: absolute; inset: 0; overflow: hidden; width: 0; color: var(--accent); }
  .star .fill::before { content: "★"; }
  .rating-row { display: flex; align-items: center; gap: .75rem; }
  .chips { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center; border: 1px solid var(--border); border-radius: 7px;
    padding: .4rem; background: var(--surface-alt); }
  .chips input { flex: 1; min-width: 140px; border: 0; padding: .2rem .3rem; background: transparent; }
  .chips input:focus { box-shadow: none; }
  .chip { background: var(--accent-soft); color: var(--accent); border-radius: 999px; padding: .1rem .6rem; font-size: .85rem; }
  .chip b { cursor: pointer; margin-left: .35rem; font-weight: 400; opacity: .7; }
  .suggest { margin-top: .45rem; font-size: .8rem; }
  .suggest span { cursor: pointer; color: var(--muted); margin-right: .6rem; }
  .suggest span:hover { color: var(--accent); }
  .check { display: flex; align-items: center; gap: .5rem; color: var(--muted); font-size: .85rem; text-transform: none; letter-spacing: 0; }
  .check input { width: auto; }
  .actions { display: flex; gap: .75rem; flex-wrap: wrap; align-items: center; }
  #status { margin-top: 1rem; min-height: 1.5rem; }
  #status.err { color: var(--danger); } #status.ok { color: var(--ok); }
  code { color: var(--accent); }
  [hidden] { display: none !important; }
</style>
</head>
<body>
<main>
  <h1>&gt; new review_</h1>
  <p class="sub">Look it up, fill it in, save it to the blog.</p>

  <section>
    <h2>1. Find it</h2>
    <div class="seg" id="kind">
      <button type="button" data-kind="album" class="on">Album review</button>
      <button type="button" data-kind="song">Song spotlight</button>
    </div>
    <form id="lookupForm" class="row" style="grid-template-columns: 1fr 1fr auto; align-items: end;">
      <div><label for="qArtist">Artist</label><input id="qArtist" required autocomplete="off"></div>
      <div><label for="qTitle" id="qTitleLabel">Album</label><input id="qTitle" required autocomplete="off"></div>
      <div><button type="submit" id="lookupBtn">Look up</button></div>
    </form>
    <div id="lookupMsg" class="muted"></div>
    <div class="results" id="results"></div>
  </section>

  <section>
    <h2>2. Details</h2>
    <div class="cover-wrap">
      <div><img id="coverPreview" class="cover" alt=""></div>
      <div>
        <div class="row">
          <div><label for="artist">Artist</label><input id="artist"></div>
          <div><label for="album">Album</label><input id="album"></div>
        </div>
        <div class="row" id="songRow" hidden>
          <div><label for="song">Song</label><input id="song"></div>
          <div></div>
        </div>
        <div class="field"><label for="art">Cover image URL</label>
          <input id="art" placeholder="Filled in by lookup, or paste any image URL"></div>
      </div>
    </div>
    <div class="row three">
      <div><label for="year">Released</label><input id="year" inputmode="numeric"></div>
      <div><label for="rank">Top 10 rank</label><input id="rank" type="number" min="1" max="10" placeholder="optional"></div>
      <div><label for="date">Post date</label><input id="date" type="datetime-local"></div>
    </div>
    <div class="field">
      <label>Rating</label>
      <div class="rating-row">
        <div class="stars" id="stars"></div>
        <span id="ratingText" class="muted">not rated</span>
        <button type="button" id="clearRating" style="padding:.2rem .7rem;font-size:.8rem">clear</button>
      </div>
    </div>
    <div class="field">
      <label for="tagInput">Tags</label>
      <div class="chips" id="chips"><input id="tagInput" placeholder="type a tag, press Enter"></div>
      <div class="suggest" id="suggest"></div>
    </div>
    <div class="row">
      <div><label for="youtube">YouTube link</label><input id="youtube" placeholder="optional, URL or video ID"></div>
      <div style="display:flex;align-items:end"><label class="check"><input type="checkbox" id="embed" checked> Embed the video in the post</label></div>
    </div>
  </section>

  <section>
    <h2>3. Write it</h2>
    <div class="field"><label for="description">One-line description (homepage card)</label>
      <input id="description" placeholder="Moody gothic folk rock for a rainy Sunday morning."></div>
    <div id="albumBody">
      <div class="field"><label for="impressions">First impressions (Markdown)</label>
        <textarea id="impressions" rows="10"></textarea></div>
      <div class="field"><label for="tracks">Favorite tracks (one per line)</label>
        <textarea id="tracks" rows="4"></textarea></div>
    </div>
    <div id="songBody" hidden>
      <div class="field"><label for="thoughts">Thoughts (Markdown)</label>
        <textarea id="thoughts" rows="10"></textarea></div>
    </div>
    <div class="actions">
      <button type="button" class="primary" id="saveDraft">Save draft</button>
      <button type="button" id="publish">Publish to _posts</button>
      <button type="button" id="reset">Start over</button>
    </div>
    <div id="status"></div>
  </section>
</main>

<script>
const $ = id => document.getElementById(id);
let kind = "album", rating = 0, tags = [], known = [];

// ---- album / song toggle
$("kind").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  kind = b.dataset.kind;
  document.querySelectorAll("#kind button").forEach(x => x.classList.toggle("on", x === b));
  const song = kind === "song";
  $("qTitleLabel").textContent = song ? "Song" : "Album";
  $("songRow").hidden = !song;
  $("albumBody").hidden = song;
  $("songBody").hidden = !song;
  $("results").innerHTML = ""; $("lookupMsg").textContent = "";
});

// ---- lookup
$("lookupForm").addEventListener("submit", async e => {
  e.preventDefault();
  const artist = $("qArtist").value.trim(), title = $("qTitle").value.trim();
  const song = kind === "song" ? 1 : 0;
  $("lookupBtn").disabled = true; $("lookupMsg").textContent = "Searching…"; $("results").innerHTML = "";
  try {
    const r = await getJSON(`/api/lookup?artist=${enc(artist)}&title=${enc(title)}&song=${song}`);
    if (!r.results.length) {
      $("lookupMsg").textContent = "No matches. Fill in the details by hand below.";
      $("artist").value = artist; if (song) $("song").value = title; else $("album").value = title;
    } else {
      $("lookupMsg").textContent = "Pick the right one:";
      r.results.forEach((x, i) => {
        const b = document.createElement("button");
        b.type = "button"; b.className = "result";
        b.innerHTML = `<img src="${esc(x.thumb)}" alt=""><div>${esc(song ? x.song : x.album)}</div>
          <div class="muted">${esc(x.artist)}${song ? " · " + esc(x.album) : ""} · ${esc(x.year)}</div>`;
        b.onclick = () => pick(x, b);
        $("results").appendChild(b);
        if (i === 0 && r.results.length === 1) pick(x, b);
      });
    }
  } catch (err) { $("lookupMsg").textContent = "Lookup failed: " + err.message; }
  $("lookupBtn").disabled = false;
});

async function pick(x, btn) {
  document.querySelectorAll(".result").forEach(r => r.classList.toggle("on", r === btn));
  $("artist").value = x.artist; $("album").value = x.album; $("song").value = x.song;
  $("year").value = x.year; setArt(x.art);
  setTags(x.genre ? [x.genre.toLowerCase()] : []);
  $("lookupMsg").textContent = "Checking MusicBrainz for the original year and genre tags…";
  try {
    const title = kind === "song" ? x.song : x.album;
    const m = await getJSON(`/api/enrich?artist=${enc(x.artist)}&title=${enc(title)}&song=${kind === "song" ? 1 : 0}`);
    if (m.year) $("year").value = m.year;
    if (m.tags.length) setTags(m.tags);
    if (!$("art").value && m.art) setArt(m.art);
    $("lookupMsg").textContent = m.year || m.tags.length ? "Details filled in. Adjust anything below."
      : "MusicBrainz had nothing extra; using the iTunes details.";
  } catch (err) { $("lookupMsg").textContent = "MusicBrainz was unavailable; using the iTunes details."; }
}

function setArt(url) { $("art").value = url || ""; showCover(url); }
function showCover(url) { const img = $("coverPreview"); img.style.opacity = url ? 1 : 0; if (url) img.src = url; else img.removeAttribute("src"); }
$("coverPreview").onerror = () => $("coverPreview").style.opacity = 0;
$("art").addEventListener("change", () => showCover($("art").value.trim()));

// ---- stars (click the left half of a star for a half star)
for (let i = 1; i <= 5; i++) {
  const s = document.createElement("span"); s.className = "star"; s.innerHTML = '<span class="fill"></span>';
  s.addEventListener("click", e => {
    const half = e.offsetX < s.clientWidth / 2;
    setRating(half ? i - 0.5 : i);
  });
  $("stars").appendChild(s);
}
function setRating(v) {
  rating = v;
  [...$("stars").children].forEach((s, i) => {
    s.firstChild.style.width = (Math.max(0, Math.min(1, v - i)) * 100) + "%";
  });
  $("ratingText").textContent = v ? `${v} / 5` : "not rated";
}
$("clearRating").onclick = () => setRating(0);

// ---- tags
function renderTags() {
  $("chips").querySelectorAll(".chip").forEach(c => c.remove());
  tags.forEach(t => {
    const c = document.createElement("span"); c.className = "chip";
    c.innerHTML = `${esc(t)}<b title="remove">×</b>`;
    c.querySelector("b").onclick = () => { tags = tags.filter(x => x !== t); renderTags(); };
    $("chips").insertBefore(c, $("tagInput"));
  });
  const typed = $("tagInput").value.trim().toLowerCase();
  const sugg = known.filter(t => !tags.includes(t) && (!typed || t.includes(typed))).slice(0, 12);
  $("suggest").innerHTML = sugg.length ? '<span class="muted" style="cursor:default">your tags:</span>' +
    sugg.map(t => `<span data-t="${esc(t)}">${esc(t)}</span>`).join("") : "";
}
function addTag(t) { t = t.trim().toLowerCase(); if (t && !tags.includes(t)) tags.push(t); $("tagInput").value = ""; renderTags(); }
function setTags(list) { tags = [...new Set(list.map(t => t.toLowerCase()))]; renderTags(); }
$("tagInput").addEventListener("keydown", e => {
  if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addTag($("tagInput").value); }
  else if (e.key === "Backspace" && !$("tagInput").value && tags.length) { tags.pop(); renderTags(); }
});
$("tagInput").addEventListener("input", renderTags);
$("suggest").addEventListener("click", e => { if (e.target.dataset.t) addTag(e.target.dataset.t); });

// ---- save
async function save(draft) {
  if ($("tagInput").value.trim()) addTag($("tagInput").value);
  const song = kind === "song";
  const data = {
    song, draft, artist: $("artist").value, album: $("album").value,
    title: song ? $("song").value : $("album").value,
    year: $("year").value, rank: $("rank").value, date: $("date").value,
    rating, tags, art: $("art").value, youtube: $("youtube").value, embed: $("embed").checked,
    description: $("description").value, impressions: $("impressions").value,
    tracks: $("tracks").value, thoughts: $("thoughts").value,
  };
  setStatus("Saving…");
  ["saveDraft", "publish"].forEach(id => $(id).disabled = true);
  try {
    const res = await fetch("/api/save", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
    const r = await res.json();
    if (!res.ok) throw new Error(r.error || res.statusText);
    setStatus(`Saved <code>${esc(r.path)}</code>` + (r.image ? ` and cover <code>${esc(r.image)}</code>` : " (no cover)"), "ok");
    loadTags();
  } catch (err) { setStatus(err.message, "err"); }
  ["saveDraft", "publish"].forEach(id => $(id).disabled = false);
}
$("saveDraft").onclick = () => save(true);
$("publish").onclick = () => save(false);
$("reset").onclick = () => {
  if (!confirm("Clear the form?")) return;
  document.querySelectorAll("input:not([type=checkbox]), textarea").forEach(el => el.value = "");
  setArt(""); setRating(0); setTags([]); setNow();
  $("results").innerHTML = ""; $("lookupMsg").textContent = ""; setStatus("");
};

// ---- helpers
function setStatus(html, cls = "") { $("status").innerHTML = html; $("status").className = cls; }
async function getJSON(url) { const r = await fetch(url); const j = await r.json(); if (!r.ok) throw new Error(j.error); return j; }
function enc(s) { return encodeURIComponent(s); }
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function setNow() {
  const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  $("date").value = d.toISOString().slice(0, 16);
}
async function loadTags() { try { known = (await getJSON("/api/tags")).tags; renderTags(); } catch {} }

setNow(); setRating(0); loadTags();
// Warn before leaving with unsaved writing
window.addEventListener("beforeunload", e => {
  if (($("impressions").value || $("thoughts").value) && !$("status").classList.contains("ok")) e.preventDefault();
});
</script>
</body>
</html>
"""


def main():
    if not Path("_config.yml").exists():
        sys.exit("Run this from the blog folder (the one with _config.yml).")
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        sys.exit(f"Port {PORT} is already in use — is the form already running in another Terminal tab?")
    url = f"http://{HOST}:{PORT}"
    print(f"Review form running at {url}  (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
