#!/usr/bin/env python3
"""Builds index.html from the album list (the one .csv file in this folder). Run: python3 build.py

  python3 build.py --fetch   first look up missing artwork and Apple Music links, then build
  python3 build.py --tidy    first delete artwork and links for albums no longer in the list, then build
  python3 build.py --keys    just list each album's <key>

To make the list your own, change NAME and YEAR below and edit the CSV (see README.md).

The CSV is the only place the order lives: an album's rank is its row position, so to
reorder the list you just move rows. Artwork and links are stored per album, not per rank:

  art/full/<key>.jpg   full-resolution cover (the one file you must supply for a new album)
  art/<key>.jpg        1000px display copy, made from the full one if missing
  art/blur/<key>.jpg   tiny blurred backdrop, regenerated on every build
  art/rim/<key>.jpg    small copy of the art, and <key>.png the shaded backdrop: Chrome's rim
                       sheets are built from these two (made automatically)
  sheen.png            the highlight Chrome slides across a cover on hover (shared by every album)
  links.json           {"<key>": {"apple": ..., "spotify": ...}}; an album without links just omits them

<key> comes from the artist and album text (see key_for); `python3 build.py --keys` lists them.
"""
import csv
import hashlib
import html
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

NAME = "Arthur"   # whose list this is: shown above the title as "Arthur's"
YEAR = "2026"
STORE = "us"      # which country's Apple Music --fetch searches and links to

ROOT = Path(__file__).parent
ART = ROOT / "art"
FADE_END = 30  # degrees round the rim (90 = flat face, 0 = widest point) where the art has fully faded
RIM = 320       # size of the small art copy Chrome uses on the rim sheets
FIXES = {"Prarie": "Prairie"}  # spelling corrections applied to the CSV text


def key_for(artist, album):
    """A stable file-safe name for an album, e.g. 'peter-gabriel--o-i'. Text with no plain
    letters or digits (a symbol-only name) becomes a short hash of itself."""
    def part(text):
        slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
        return slug or "x" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return f"{part(artist)}--{part(album)}"


def read_albums():
    """Albums in list order. Rank is simply the row's position under the `artist,album` header,
    so reordering the list means moving rows in the CSV and nothing else."""
    found = sorted(ROOT.glob("*.csv"))
    if len(found) != 1:
        sys.exit(f"build stopped: expected exactly one .csv file (the album list) next to build.py, found {len(found)}")
    rows = [[" ".join(cell.split()) for cell in row] for row in csv.reader(open(found[0], encoding="utf-8"))]
    header = next((i for i, row in enumerate(rows) if [c.lower() for c in row[:2]] == ["artist", "album"]), None)  # a `song` column may follow
    if header is None:
        sys.exit("build stopped: the CSV needs a header row reading  artist,album  above the list")
    albums = []
    for row in rows[header + 1:]:
        if len(row) < 2 or not (row[0] and row[1]):
            if any(row):
                print(f"note: skipped a row that needs both an artist and an album: {row}")
            continue
        artist, album = row[:2]
        song = row[2] if len(row) > 2 else ""   # optional third column: favourite song
        for bad, good in FIXES.items():
            artist, album = artist.replace(bad, good), album.replace(bad, good)
        albums.append((len(albums) + 1, artist, album, key_for(artist, album), song))
    return albums


albums = read_albums()
if "--keys" in sys.argv:
    for rank, artist, album, key, _ in albums:
        print(f"{rank:>2}  {key}   ({artist} / {album})")
    sys.exit()

LINKS_FILE = ROOT / "links.json"
LINKS = json.loads(LINKS_FILE.read_text()) if LINKS_FILE.exists() else {}
(ART / "full").mkdir(parents=True, exist_ok=True)


def save_links():
    LINKS_FILE.write_text(json.dumps(LINKS, indent=1) + "\n")


def apple(path, **query):
    """One request to Apple's public catalogue search; returns its list of results."""
    time.sleep(3)   # Apple allows roughly twenty lookups a minute
    with urllib.request.urlopen(f"https://itunes.apple.com/{path}?{urllib.parse.urlencode({**query, 'country': STORE})}", timeout=30) as reply:
        return json.load(reply)["results"]


def fetch():
    """Looks each album up in Apple's catalogue and saves the cover and the Apple Music link
    for any that lack one. Nothing already there is replaced. It finds the artist by exact
    name and then the album among that artist's records, so a match is only accepted when
    both names agree; anything less certain is listed for you to do by hand."""
    plain = lambda text: re.sub(r"[\W_]+", "", text.casefold())
    for _, artist, album, key, _ in albums:
        cover = ART / "full" / f"{key}.jpg"
        if cover.exists() and LINKS.get(key, {}).get("apple"):
            continue
        try:
            artists = [r for r in apple("search", term=artist, entity="musicArtist", limit=25) if plain(r.get("artistName", "")) == plain(artist)]
            records = [r for found in artists[:3] for r in apple("lookup", id=found["artistId"], entity="album", limit=200)
                       if r.get("wrapperType") == "collection"]
            exact = [r for r in records if plain(r["collectionName"]) == plain(album)]
            # the same title with an edition after it: "Title (Deluxe)", "Title - EP"
            loose = [r for r in records if re.match(re.escape(album.casefold()) + r"\s*[(\[-]", r["collectionName"].casefold())]
            hit = exact[0] if exact else loose[0] if len(loose) == 1 else None
            if not hit:
                print(f"  ?  {artist} / {album}: no confident match. Save the cover as art/full/{key}.jpg yourself.")
                for r in loose[:3]:
                    print(f"       possibly: {r['collectionName']}  {r['collectionViewUrl'].split('?')[0]}")
                continue
            if not cover.exists():
                with urllib.request.urlopen(hit["artworkUrl100"].replace("100x100bb", "2000x2000bb"), timeout=60) as reply:
                    cover.write_bytes(reply.read())
        except Exception as problem:
            print(f"  ?  {artist} / {album}: the lookup failed ({problem})")
            continue
        page = hit["collectionViewUrl"].split("?")[0]
        LINKS.setdefault(key, {}).setdefault("apple", page)
        save_links()
        print(f"  ok {artist} / {album}  ->  {hit['artistName']} / {hit['collectionName']} ({hit.get('releaseDate', '')[:4]})  {page}")
    print("Check each match above is the right record before publishing.")


def tidy():
    """Deletes artwork and links belonging to albums that are no longer in the list."""
    keep = {key for _, _, _, key, _ in albums}
    for folder in (ART, ART / "full", ART / "blur", ART / "rim"):
        for file in sorted(folder.glob("*.*")):
            if file.is_file() and file.stem not in keep:
                print(f"removed {file.relative_to(ROOT)}")
                file.unlink()
    for key in [k for k in LINKS if k not in keep]:
        print(f"removed the links for {key}")
        del LINKS[key]
    save_links()


if "--tidy" in sys.argv:
    tidy()
if "--fetch" in sys.argv:
    fetch()

missing = [(artist, album, key) for _, artist, album, key, _ in albums if not (ART / "full" / f"{key}.jpg").exists()]
if missing:
    for artist, album, key in missing:
        print(f"missing artwork for {artist} / {album}: save the cover as art/full/{key}.jpg")
    sys.exit("build stopped: add the artwork above (python3 build.py --fetch can find most covers) and run again")
if not shutil.which("sips"):
    sys.exit("build stopped: this needs sips, the image tool built into macOS, so it has to run on a Mac")

# The stylesheet's address changes whenever its contents do, so a browser can never pair a
# fresh page with a stale cached stylesheet (the script and the styles must match).
STYLE_VERSION = hashlib.sha1((ROOT / "style.css").read_bytes()).hexdigest()[:10]
(ART / "blur").mkdir(exist_ok=True)
for old in (ART / "blur").glob("*.jpg"):
    old.unlink()


def pixels(path, size):
    """An image resampled to size x size, as rows of (r, g, b) from the top down."""
    with tempfile.TemporaryDirectory() as tmp:
        bmp = Path(tmp) / "t.bmp"
        subprocess.run(["sips", "-z", str(size), str(size), "-s", "format", "bmp", str(path), "--out", str(bmp)],
                       capture_output=True, check=True)
        b = bmp.read_bytes()
    off, w, h, bpp = struct.unpack_from("<I", b, 10)[0], *struct.unpack_from("<iiHH", b, 18)[:2], struct.unpack_from("<H", b, 28)[0]
    step, stride = bpp // 8, (w * (bpp // 8) + 3) // 4 * 4
    rows = [[tuple(b[off + y * stride + x * step + c] for c in (2, 1, 0)) for x in range(w)] for y in range(abs(h))]
    return rows[::-1] if h > 0 else rows   # a BMP is stored bottom row first unless its height is negative


def analyse(key):
    """Makes the display copy if needed and the tiny blurred backdrop the browser stretches
    behind the art, and returns the average colour of the cover's outer border."""
    src = ART / f"{key}.jpg"
    if not src.exists():
        subprocess.run(["sips", "-Z", "1000", "-s", "format", "jpeg", "-s", "formatOptions", "82",
                        str(ART / "full" / src.name), "--out", str(src)], capture_output=True, check=True)
    subprocess.run(["sips", "-z", "10", "10", str(src), "--out", str(ART / "blur" / src.name)],
                   capture_output=True, check=True)
    # Chrome's sheets (see style.css): a small copy of the art for the rim, and the blurred
    # backdrop with the sheets' top-to-bottom shading baked in, so each is one plain image
    rim = ART / "rim" / src.name
    rim.parent.mkdir(exist_ok=True)
    if not rim.exists() or rim.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(["sips", "-Z", str(RIM), "-s", "format", "jpeg", "-s", "formatOptions", "80",
                        str(src), "--out", str(rim)], capture_output=True, check=True)
    body = pixels(ART / "blur" / src.name, 48)
    for y, row in enumerate(body):
        t = y / (len(body) - 1)
        white, cover = .14 * (1 - t), .14 * (1 - t) + .32 * t   # the gradient the other browsers draw
        body[y] = [tuple(round(255 * white + c * (1 - cover)) for c in p) for p in row]
    raw = b"".join(b"\0" + bytes(c for p in row for c in p) for row in body)
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rim.with_suffix(".png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 48, len(body), 8, 2, 0, 0, 0))
                                        + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    px = pixels(src, 16)
    w, h = len(px[0]), len(px)
    def mean(pts):
        return "#%02x%02x%02x" % tuple(round(sum(p[c] for p in pts) / len(pts)) for c in range(3))
    return mean([px[y][x] for y in range(h) for x in range(w) if x in (0, w - 1) or y in (0, h - 1)])


def slab(n, back, front):
    """Stacked rounded sheets forming the slab's body. They follow a half-ellipse through the
    depth (z = sin, inset = 1 - cos), so the rim is rounded front-to-back like a pillow.
    Sheets near the front and back also carry the artwork at an opacity (--a) that falls to
    zero as the rim curves away, so the art melts into the blurred body instead of stopping.

    DOM order matters: sheets near a face are a fraction of a pixel apart, and the browser
    breaks such depth ties by painting later elements on top. So each half is written from
    the middle outwards, ending with its face."""
    rear, fore = [], []
    for i in range(1, n + 1):
        deg = -90 + 180 * i / (n + 1)
        t = math.radians(deg)
        x = max(0.0, (abs(deg) - FADE_END) / (90 - FADE_END))
        alpha = x * x * (3 - 2 * x)  # smoothstep
        cls = "layer" + (" lit" if alpha > 0.004 else "") + (" rear" if deg < 0 else "") 
        style = f"--z:{math.sin(t) / 2:.4f};--k:{1 - math.cos(t):.4f}" + (f";--a:{alpha:.3f}" if alpha > 0.004 else "")
        (rear if deg < 0 else fore).append(f'<span class="{cls}" style="{style}"><i></i></span>')
    return "".join(rear[::-1]) + back + "".join(fore) + front


# drawn, not typed: a font's own heart glyph sits small and low next to capitals
HEART = ('<svg class="heart" viewBox="0 0 24 24" aria-hidden="true"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06'
         'a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>')


def card(rank, artist, album, key, song, eager=False):
    a, t = html.escape(artist), html.escape(album)
    art = f"art/{key}.jpg"
    edge = analyse(key)
    link = LINKS.get(key, {})
    fav = f'\n            <p class="song" title="Favorite track"><span class="tag">{HEART}<span class="sr">Favorite</span> track:</span> {html.escape(song)}</p>' if song else ""
    streams = "".join(
        f'\n              <a href="{html.escape(link[k])}" target="_blank" rel="noopener" aria-label="{t} on {name}">{name}</a>'
        for k, name in (("apple", "Apple Music"), ("spotify", "Spotify")) if link.get(k))
    img = (f'<span class="face front"><img class="art" src="{art}" width="1000" height="1000" alt="{t} by {a}" '
           f'loading="{"eager" if eager else "lazy"}" decoding="async"></span>')
    return f"""
      <li class="entry">
        <button class="cover" style="--art: url('{art}'); --blur: url('art/blur/{key}.jpg'); --rim: url('art/rim/{key}.jpg'); --shade: url('art/rim/{key}.png'); --tint: {edge}" aria-label="Spin {t} by {a}">
          <span class="scene">
            <span class="slab">{slab(39, '<span class="face back"><span class="art"></span></span>', img)}</span>
            <span class="reflect" aria-hidden="true">
              <span class="slab">{slab(15, '<span class="face back"></span>', '<span class="face front"><span class="art"></span></span>')}</span>
            </span>
          </span>
        </button>
        <div class="meta">
          <span class="rank">{rank:02d}</span>
          <div class="text">
            <h2 class="album">{t}</h2>
            <p class="artist">{a}</p>{fav}
            <p class="links">{streams}
              <button class="enlarge" data-full="art/full/{key}.jpg" data-thumb="{art}" data-caption="{t} by {a}" aria-label="View full-size artwork for {t}">Artwork</button>
            </p>
          </div>
        </div>
      </li>"""


def section(cls, items, eager=False):
    return f'<ol class="{cls}">' + "".join(card(*x, eager=eager) for x in items) + "\n    </ol>"


page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(NAME)}'s Albums of the Year {YEAR}</title>
<meta name="description" content="{html.escape(NAME)}'s {len(albums)} favorite albums of {YEAR}.">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="icon" href="favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
<link rel="stylesheet" href="style.css?v={STYLE_VERSION}">
<script>
  // apply a saved theme before first paint; with none saved, the system setting decides
  try {{ const t = localStorage.getItem('theme'); if (t) document.documentElement.dataset.theme = t; }} catch (e) {{}}
</script>
</head>
<body>
  <div class="track">
  <button class="theme" type="button" aria-label="Switch between light and dark mode"></button>
  <header class="masthead">
    <p class="kicker">{html.escape(NAME)}&rsquo;s</p>
    <h1>Albums of the Year</h1>
    <p class="year"><span>{YEAR}</span></p>
    <p class="tip"><span class="mouse">Click</span><span class="finger">Tap</span> a cover to spin it</p>
    <!-- phones only: the opening screen's controls and a line on how to get around -->
    <div class="intro">
      <ul class="hints">
        <li>Tap a cover to spin it</li>
        <li class="tilt-hint"><button class="motion" type="button" aria-pressed="false" aria-label="Tilt the covers by tilting your phone" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="3.6"/></svg><span class="off">Turn on tilt</span><span class="on">Tilt is on</span></button><span class="why">The covers lean as you move your phone</span></li>
      </ul>
    </div>
    <p class="swipe-cue"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 14.5l7-7 7 7"/></svg>Swipe up to begin</p>
  </header>

  <main>
    {section("list", albums)}
  </main>

  <footer>
    <p>{len(albums)} records, {YEAR}. Artwork belongs to the respective artists and labels.</p>
  </footer>
  </div>

  <dialog id="lightbox" aria-label="Album artwork">
    <img alt="">
    <p class="caption"></p>
  </dialog>

<script>
  const box = document.getElementById('lightbox');
  const big = box.querySelector('img');
  const cap = box.querySelector('.caption');
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  function enlarge(btn) {{
    big.src = btn.dataset.thumb;           // show instantly, then upgrade to full resolution
    const full = new Image();
    full.onload = () => {{ if (box.open && box.dataset.for === btn.dataset.full) big.src = full.src; }};
    box.dataset.for = btn.dataset.full;
    full.src = btn.dataset.full;
    big.alt = cap.textContent = btn.dataset.caption;
    box.showModal();
  }}
  document.querySelectorAll('.enlarge').forEach(btn => btn.addEventListener('click', () => enlarge(btn)));
  const SPIN_K = 49, SPIN_C = 9.8, SPIN_REACH = 110;   // stiffness, damping, degrees of full pull
  document.querySelectorAll('.cover').forEach(cover => {{
    cover.addEventListener('click', () => {{
      if (cover.dragged) {{ cover.dragged = false; return; }}   // a finger drag is not a tap
      if (calm.matches) return enlarge(cover.closest('.entry').querySelector('.enlarge'));
      // Each click queues one more full turn (three at most) onto a single continuous
      // motion: a spring pulls the slab toward the target angle at a capped cruising speed.
      if (cover.target - cover.angle <= 720) cover.target += 360;
      if (!cover.spinning) {{ cover.spinning = true; cover.last = 0; requestAnimationFrame(cover.step); }}
    }});
    const slabs = cover.querySelectorAll('.slab');
    cover.angle = cover.target = cover.speed = 0;
    cover.step = now => {{
      let dt = Math.min(0.1, cover.last ? (now - cover.last) / 1000 : 0.016);
      cover.last = now;
      for (; dt > 0; dt -= 0.008) {{                    // fixed small steps: same motion at any frame rate
        const h = Math.min(0.008, dt);
        const pull = Math.max(-SPIN_REACH, Math.min(SPIN_REACH, cover.target - cover.angle));
        cover.speed += (SPIN_K * pull - SPIN_C * cover.speed) * h;
        cover.angle += cover.speed * h;
      }}
      const done = Math.abs(cover.target - cover.angle) < 0.05 && Math.abs(cover.speed) < 1;
      if (done) cover.angle = cover.target = cover.speed = 0;
      slabs.forEach(s => s.style.rotate = done ? '' : `y ${{cover.angle.toFixed(2)}}deg`);
      if (done) cover.spinning = false; else requestAnimationFrame(cover.step);
    }};
  }});
  box.addEventListener('click', () => box.close());

  const root = document.documentElement, themeBtn = document.querySelector('.theme');
  const isDark = () => (root.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')) === 'dark';
  const label = () => themeBtn.textContent = isDark() ? 'Light mode' : 'Dark mode';
  themeBtn.addEventListener('click', () => {{
    root.dataset.theme = isDark() ? 'light' : 'dark';
    try {{ localStorage.setItem('theme', root.dataset.theme); }} catch (e) {{}}
    label();
  }});
  label();

  // Every slab turns to face the cursor: fully toward you when it's over the cover, and
  // angled further the farther away the cursor is. They hold their last pose when the cursor
  // leaves the window; with no mouse at all they keep their resting tilt.
  const covers = [...document.querySelectorAll('.cover')];
  let pointer = null, queued = false;
  function aim() {{
    queued = false;
    for (const cover of covers) {{
      if (!pointer) {{ cover.style.removeProperty('--ry'); cover.style.removeProperty('--rx'); continue; }}
      const r = cover.getBoundingClientRect();
      if (r.bottom < -r.height || r.top > innerHeight + r.height) continue;   // far off screen
      const dx = (pointer.x - (r.left + r.width / 2)) / (r.width * 1.6);
      const dy = (pointer.y - (r.top + r.width * 0.45)) / (r.width * 1.6);
      let ry = 14 * Math.tanh(dx), rx = -8 * Math.tanh(dy);
      if (cover.matches(':hover')) {{
        // under the cursor the slab reacts to where on it you are pointing, edge to edge
        const clamp = v => Math.max(-1, Math.min(1, v));
        ry = 24 * clamp((pointer.x - (r.left + r.width / 2)) / (r.width * 0.45));
        rx = -20 * clamp((pointer.y - (r.top + r.width * 0.45)) / (r.width * 0.45));
      }}
      cover.style.setProperty('--ry', ry.toFixed(1) + 'deg');
      cover.style.setProperty('--rx', rx.toFixed(1) + 'deg');
    }}
  }}
  function track(e) {{
    if (calm.matches) return;
    if (e.pointerType !== 'mouse') return;   // touch has its own handling below
    pointer = {{ x: e.clientX, y: e.clientY }};
    if (!queued) {{ queued = true; requestAnimationFrame(aim); }}
  }}
  addEventListener('pointermove', track, {{ passive: true }});
  // Phones with a motion sensor: every cover leans together as you tilt the phone. While that
  // is on it replaces the finger-drag tilt below (a tap still spins). The pose is measured
  // from however the phone is being held, and that neutral point drifts slowly to follow you.
  // The lean is written once, on <body>; the CSS hands it to every cover.
  let gyro = false, base = null;
  const TILT_X = 1.1, TILT_Y = -0.9;   // degrees of lean per degree of phone tilt; flip a sign to reverse that axis
  const motionBtn = document.querySelector('.motion');
  const DOE = window.DeviceOrientationEvent;
  const remember = on => {{ try {{ localStorage.setItem('motion', on ? '1' : '0'); }} catch (e) {{}} }};
  let wanted = null;
  try {{ wanted = localStorage.getItem('motion'); }} catch (e) {{}}
  // Sensor readings are noisy, so they never drive the covers directly. Each reading nudges a
  // filtered target; a per-frame loop then eases the shown pose toward that target. Two gentle
  // stages remove the jitter without making the covers feel late, and after any pause in
  // readings the pose simply glides to where it should be.
  const SMOOTH_IN = 80, SMOOTH_OUT = 120;   // milliseconds; raise either for a calmer, heavier feel
  let lastTilt = 0, lastFrame = 0, looping = false;
  const target = {{ ry: 0, rx: 0 }}, shown = {{ ry: 0, rx: 0 }}, written = {{ ry: null, rx: null }};
  function onTilt(e) {{
    if (e.gamma == null || e.beta == null || calm.matches) return;
    const now = performance.now();
    if (!gyro) {{
      gyro = true; document.body.classList.add('gyro'); motionBtn.setAttribute('aria-pressed', 'true');
      shown.ry = 26; shown.rx = -5;   // start from the resting pose, so switching on glides too
      for (const c of covers) {{ c.style.removeProperty('--ry'); c.style.removeProperty('--rx'); c.classList.remove('touching', 'following'); }}
    }}
    if (!base) base = {{ g: e.gamma, b: e.beta }};
    base.g += (e.gamma - base.g) * 0.003; base.b += (e.beta - base.b) * 0.003;
    const clamp = (v, m) => Math.max(-m, Math.min(m, v));
    const ry = clamp((e.gamma - base.g) * TILT_X, 30), rx = clamp((e.beta - base.b) * TILT_Y, 24);
    const k = lastTilt ? 1 - Math.exp(-Math.min(now - lastTilt, 100) / SMOOTH_IN) : 1;
    target.ry += (ry - target.ry) * k; target.rx += (rx - target.rx) * k;
    lastTilt = now;
    if (!looping) {{ looping = true; lastFrame = now; requestAnimationFrame(frame); }}
  }}
  function frame(now) {{
    if (!gyro) {{ looping = false; return; }}
    const k = 1 - Math.exp(-Math.min(now - lastFrame, 50) / SMOOTH_OUT);
    lastFrame = now;
    shown.ry += (target.ry - shown.ry) * k; shown.rx += (target.rx - shown.rx) * k;
    for (const [axis, name] of [['ry', '--lean-y'], ['rx', '--lean-x']]) {{
      const v = shown[axis].toFixed(2);
      if (v !== written[axis]) {{ written[axis] = v; document.body.style.setProperty(name, v + 'deg'); }}
    }}
    // rest once the pose has caught up, and wake on the next reading
    if (Math.abs(target.ry - shown.ry) + Math.abs(target.rx - shown.rx) < 0.01 && now - lastTilt > 400) {{ looping = false; return; }}
    requestAnimationFrame(frame);
  }}
  const startTilt = () => addEventListener('deviceorientation', onTilt, {{ passive: true }});
  function stopTilt() {{
    removeEventListener('deviceorientation', onTilt);
    gyro = false; base = null; lastTilt = 0;
    target.ry = target.rx = shown.ry = shown.rx = 0; written.ry = written.rx = null;
    document.body.classList.remove('gyro');
    motionBtn.setAttribute('aria-pressed', 'false');
  }}
  if (DOE && matchMedia('(pointer: coarse)').matches) {{
    const needsAsking = typeof DOE.requestPermission === 'function';   // iOS: only from a tap, re-confirmed silently each visit
    const turnOn = () => needsAsking
      ? DOE.requestPermission().then(state => {{ if (state === 'granted') startTilt(); else remember(false); }}).catch(() => {{}})
      : startTilt();
    motionBtn.hidden = false;
    motionBtn.addEventListener('click', e => {{
      e.stopPropagation();
      if (gyro) {{ stopTilt(); remember(false); }} else {{ remember(true); turnOn(); }}
    }});
    if (needsAsking) {{ if (wanted === '1') addEventListener('touchend', e => {{ if (!motionBtn.contains(e.target)) turnOn(); }}, {{ once: true }}); }}
    else if (wanted !== '0') turnOn();
  }}

  let tiltCapture = false;
  // Touch: press a cover and move your finger and it tilts to follow, like the cursor does
  // on desktop; lift and it settles back. A quick vertical swipe still scrolls the page: the
  // gesture only captures the finger if it paused on the cover first or set off sideways.
  for (const cover of covers) {{
    let t0 = 0, x0 = 0, y0 = 0, decided = false, held = false, settle = 0;
    const tilt = touch => {{
      const r = cover.getBoundingClientRect();
      const clamp = v => Math.max(-1, Math.min(1, v));
      cover.style.setProperty('--ry', (26 * clamp((touch.clientX - (r.left + r.width / 2)) / (r.width * 0.45))).toFixed(1) + 'deg');
      cover.style.setProperty('--rx', (-22 * clamp((touch.clientY - (r.top + r.width * 0.45)) / (r.width * 0.45))).toFixed(1) + 'deg');
    }};
    const release = () => {{
      clearTimeout(settle);
      tiltCapture = false;
      cover.classList.remove('touching', 'following');
      cover.style.removeProperty('--ry'); cover.style.removeProperty('--rx');
    }};
    cover.addEventListener('touchstart', e => {{
      if (calm.matches || gyro || e.touches.length !== 1) return;
      const t = e.touches[0];
      t0 = performance.now(); x0 = t.clientX; y0 = t.clientY; decided = held = cover.dragged = false;
      cover.classList.add('touching');
      tilt(t);
      // ease into the first pose at the normal pace, then switch to tracking the finger closely
      clearTimeout(settle);
      settle = setTimeout(() => cover.classList.add('following'), 420);
    }}, {{ passive: true }});
    cover.addEventListener('touchmove', e => {{
      if (calm.matches || gyro || e.touches.length !== 1) return;
      const t = e.touches[0], dx = t.clientX - x0, dy = t.clientY - y0;
      if (!decided && Math.hypot(dx, dy) > 6) {{
        decided = true;
        held = performance.now() - t0 > 140 || Math.abs(dx) > Math.abs(dy);
        tiltCapture = held;   // tells the pager this finger belongs to the cover
      }}
      if (Math.hypot(dx, dy) > 10) cover.dragged = true;
      if (held && e.cancelable) e.preventDefault();   // keep the page still while tilting
      tilt(t);
    }}, {{ passive: false }});
    cover.addEventListener('touchend', release);
    cover.addEventListener('touchcancel', release);
  }}

  // Phones: every sheet of every slab is its own GPU layer, and at one album per row that is
  // more memory than mobile Safari allows. So on small screens (see the CSS) a cover is only
  // built in full 3D while it is on screen or next in line; the rest keep just their flat front face.
  // Chrome-family browsers get a lighter build of the slabs (see style.css)
  if (navigator.userAgentData) document.documentElement.classList.add('chromium');
  const live = new IntersectionObserver(entries => {{
    for (const e of entries) e.target.classList.toggle('live', e.isIntersecting);
  }}, {{ rootMargin: '75% 0px 75% 0px' }});   // reaches the album above and below, so each is built before it scrolls in
  covers.forEach(c => live.observe(c));

  // Phones: a pager of our own in place of the browser's scrolling. iOS stops delivering
  // motion-sensor readings while a page scrolls natively, which froze the tilt mid-swipe; here
  // the page never scrolls at all. The whole column is one strip moved with a transform: a
  // swipe drags it and it settles on the next album. Only the current album and its two
  // neighbours are built in full 3D.
  const strip = document.querySelector('.track');
  const entryEls = [...document.querySelectorAll('.entry')];
  const pagerMQ = matchMedia('(max-width: 560px) and (pointer: coarse)');
  let paging = false, stops = [], cur = 0, prune = 0, suppressClick = false;
  const place = (y, animate) => {{
    strip.style.transition = animate ? '' : 'none';
    strip.style.transform = `translate3d(0, ${{-y}}px, 0)`;
  }};
  let stopAlbum = [];   // which album each stop shows (the top and footer stops borrow the first and last)
  function measure() {{
    const vh = innerHeight, top = strip.getBoundingClientRect().top;
    const max = Math.max(0, strip.scrollHeight - vh);
    stops = []; stopAlbum = [];
    entryEls.forEach((el, i) => {{
      const r = el.getBoundingClientRect();
      const y = Math.round(Math.min(max, Math.max(0, r.top - top + r.height / 2 - vh / 2)));
      // the page opens on the title; the first album then gets a stop of its own, centred like
      // the rest, unless the screen is tall enough that the two would be nearly the same place
      if (i === 0 && y > 48) {{ stops.push(0); stopAlbum.push(0); }}
      stops.push(i === 0 && y <= 48 ? 0 : y); stopAlbum.push(i);
    }});
    if (max - stops[stops.length - 1] > 8) {{ stops.push(max); stopAlbum.push(entryEls.length - 1); }}   // a last stop for the footer
  }}
  const near = i => Math.abs(i - stopAlbum[cur]) <= 1;
  function go(i, animate = true) {{
    cur = Math.max(0, Math.min(stops.length - 1, i));
    // The album being swiped to is already built (it was a neighbour). Rebuilding the set of
    // built slabs waits until the slide has finished, so no heavy work lands mid-animation.
    covers[stopAlbum[cur]].classList.add('live');   // only missing after two swipes in quick succession
    clearTimeout(prune);
    prune = setTimeout(() => covers.forEach((c, k) => {{
      c.classList.toggle('live', near(k));
      if (near(k)) c.querySelector('img').loading = 'eager';
    }}), animate ? 620 : 0);
    place(stops[cur], animate);
  }}
  function setPaging(on) {{
    if (on === paging) return;
    paging = on;
    document.documentElement.classList.toggle('pager', on);
    if (on) {{ live.disconnect(); scrollTo(0, 0); measure(); go(0, false); }}
    else {{ clearTimeout(prune); strip.style.transform = strip.style.transition = ''; covers.forEach(c => live.observe(c)); }}
  }}
  {{
    let y0 = 0, x0 = 0, lastY = 0, lastT = 0, speed = 0, active = false, moved = false;
    strip.addEventListener('touchstart', e => {{
      if (!paging || e.touches.length !== 1) {{ active = false; return; }}
      active = true; moved = false; speed = 0;
      y0 = lastY = e.touches[0].clientY; x0 = e.touches[0].clientX; lastT = performance.now();
    }}, {{ passive: true }});
    strip.addEventListener('touchmove', e => {{
      if (!paging || !active || tiltCapture) return;
      const y = e.touches[0].clientY, dy = y - y0, dx = e.touches[0].clientX - x0, now = performance.now();
      if (!moved) {{
        if (Math.hypot(dx, dy) < 8) return;
        if (Math.abs(dx) > Math.abs(dy)) {{ active = false; return; }}   // sideways: not a page swipe
        moved = true;
      }}
      if (e.cancelable) e.preventDefault();
      if (now > lastT) speed = 0.7 * speed + 0.3 * (y - lastY) / (now - lastT);
      lastY = y; lastT = now;
      let at = stops[cur] - dy;                                  // follow the finger, with resistance past either end
      const end = stops[stops.length - 1];
      if (at < 0) at *= 0.35; else if (at > end) at = end + (at - end) * 0.35;
      place(at, false);
    }}, {{ passive: false }});
    const finish = () => {{
      if (!paging || !active) return;
      active = false;
      if (!moved) return;
      const dy = lastY - y0;
      const step = (dy < -56 || speed < -0.45) ? 1 : (dy > 56 || speed > 0.45) ? -1 : 0;
      suppressClick = true; setTimeout(() => {{ suppressClick = false; }}, 350);   // the lift that ends a swipe is not a tap
      go(cur + step);
    }};
    strip.addEventListener('touchend', finish);
    strip.addEventListener('touchcancel', finish);
    addEventListener('click', e => {{ if (suppressClick) {{ e.preventDefault(); e.stopPropagation(); }} }}, true);
    // other ways to turn the page: trackpad or wheel, keys, and keyboard focus landing on another album
    let wheelSum = 0, wheelAt = 0;
    addEventListener('wheel', e => {{
      if (!paging || document.getElementById('lightbox').open) return;
      e.preventDefault();
      const now = performance.now();
      if (now - wheelAt < 550) return;
      wheelSum += e.deltaY;
      if (Math.abs(wheelSum) > 40) {{ go(cur + Math.sign(wheelSum)); wheelSum = 0; wheelAt = now; }}
    }}, {{ passive: false }});
    addEventListener('keydown', e => {{
      if (!paging || document.getElementById('lightbox').open) return;
      const step = {{ ArrowDown: 1, PageDown: 1, ArrowUp: -1, PageUp: -1 }}[e.key];
      if (step) {{ e.preventDefault(); go(cur + step); }}
    }});
    addEventListener('focusin', e => {{
      const i = paging ? entryEls.indexOf(e.target.closest && e.target.closest('.entry')) : -1;
      // an album's own centred stop: the later of the two for the first album, the earlier for the last
      if (i >= 0 && i !== stopAlbum[cur]) go(i === 0 ? stopAlbum.lastIndexOf(0) : stopAlbum.indexOf(i));
    }});
    addEventListener('scroll', () => {{ if (paging && (scrollY || scrollX)) scrollTo(0, 0); }}, {{ passive: true }});
    addEventListener('resize', () => {{ if (paging) {{ place(0, false); measure(); go(cur, false); }} }});
  }}
  pagerMQ.addEventListener('change', () => setPaging(pagerMQ.matches));
  setPaging(pagerMQ.matches);
  addEventListener('load', () => {{ if (paging) {{ place(0, false); measure(); go(cur, false); }} }});   // re-measure once fonts and images have settled

  addEventListener('scroll', () => {{ if (pointer && !queued) {{ queued = true; requestAnimationFrame(aim); }} }}, {{ passive: true }});

</script>
</body>
</html>
"""
(ROOT / "index.html").write_text(page, encoding="utf-8")
print(f"Wrote index.html with {len(albums)} albums")
