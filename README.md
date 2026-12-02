# Albums of the Year

A one-page site for a ranked list of albums. Each cover is a thick, rounded 3D slab that
floats, leans toward the cursor and spins when clicked. On a phone the list becomes one
album per screen, and the covers can lean as you tilt the phone.

The page is plain HTML and CSS, written by one Python script from a spreadsheet of albums.
There is nothing to install.

## Making your own list

You need a Mac (the script uses the image tool built into macOS) with Python 3, which
`python3 --version` will confirm.

1. **Copy the repository.** Fork it on GitHub, or clone it and point it at a repository of
   your own.

2. **Put your name and the year in** at the top of [build.py](build.py):

   ```python
   NAME = "Arthur"
   YEAR = "2026"
   ```

3. **Replace the albums** in the `.csv` file with your own (see [The list](#the-list)
   below). You can rename the file; the script uses whichever single `.csv` sits next to it.

4. **Fetch the covers and build the page:**

   ```bash
   python3 build.py --tidy --fetch
   ```

   `--tidy` deletes the artwork and links left over from the previous list. `--fetch` looks
   each of your albums up on Apple Music, saves its cover and records its link. It prints
   every match it made, so read through them: check that each is the right record.

   Anything it could not find is listed with the file name it wants. Save that cover
   yourself (a square JPEG, ideally 1500px or larger) under that name in `art/full/`, then
   run `python3 build.py` again.

5. **Look at it:**

   ```bash
   python3 -m http.server 8000
   ```

   and open <http://localhost:8000>. Opening `index.html` directly also works.

After any later change to the list, run `python3 build.py` again (add `--fetch` if you added
an album).

## The list

```csv
artist,album,song
Friko,Something Worth Waiting For,Certainty
Olivia Rodrigo,You Seem Pretty Sad for a Girl So in Love,Stupid Song
```

- The order of the rows is the ranking. To move an album, move its row.
- `song` is your favorite track and is optional, for the whole column or for any one row.
- The header row `artist,album` is required. Anything above it (a title, say) is ignored.
- If a name contains a comma, wrap it in double quotes: `"Tyler, the Creator",Album,Song`.
- Spell the artist and album as Apple Music does and `--fetch` will find them more often.
  Capital letters and punctuation do not matter.

## Links

Streaming links live in [links.json](links.json), one entry per album:

```json
{
 "friko--something-worth-waiting-for": {
  "apple": "https://music.apple.com/us/album/something-worth-waiting-for/1866639054",
  "spotify": "https://open.spotify.com/album/188WRkngMxrMTVmeWKp3yG"
 }
}
```

`--fetch` fills in the Apple Music link. Spotify links have to be added by hand: in Spotify,
choose Share → Copy album link, and paste it in as above (drop everything from the `?`
onward). An album with a link missing simply doesn't show that link.

The name on the left is the album's key, made from the artist and album text. To see the key
for every album:

```bash
python3 build.py --keys
```

Changing how an artist or album is spelled in the CSV changes its key, so its cover and
links will need renaming to match.

`--fetch` searches the US Apple Music catalogue. For another country, change `STORE` at the
top of `build.py` to its two-letter code (`"gb"`, `"de"`, `"jp"`, ...).

## Publishing

The site is only static files, so any static host works. With GitHub Pages:

1. Commit everything, including `index.html` and the whole `art/` folder. They are generated,
   but they are what the host serves.
2. Push to GitHub.
3. In the repository's Settings → Pages, choose "Deploy from a branch", the `main` branch
   and the `/ (root)` folder.

The site appears at `https://<your-username>.github.io/<repository-name>/` a minute or two
later.

## What's in here

| | |
|---|---|
| `*.csv` | Your list. The one file you edit regularly. |
| `links.json` | Streaming links for each album. |
| `build.py` | Writes `index.html` and prepares the artwork. Also holds the page's HTML and script. |
| `style.css` | All the styling, including the 3D covers. |
| `index.html` | The built page. Don't edit it; it is overwritten on every build. |
| `art/full/` | The full-size covers. These are the originals. |
| `art/`, `art/blur/`, `art/rim/` | Smaller copies the script makes from the originals. |
| `sheen.png`, `favicon.svg`, `favicon-32.png`, `apple-touch-icon.png` | Shared images, the same for every list. |

To change the wording on the page (the title, the footer, the hints on the phone's opening
screen), search for the text in `build.py`. Colors and fonts are at the top of `style.css`.

## Notes

- The code is under the [MIT license](LICENSE): use it and change it freely.
- The license does not cover the album artwork, which belongs to the artists and labels.
  The covers in this repository are here only to display the list.
- The 3D covers are heavy for a browser to draw, and `style.css` has separate handling for
  Chrome and for phones to keep them smooth. If you change how the slabs are built, test in
  Safari, Firefox and Chrome and on a phone.
