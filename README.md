# pygbag-selfhost

Make a [pygbag](https://github.com/pygame-web/pygbag) web game load **without pygame-web.github.io**
and **survive slow, unstable connections**.

A pygbag page downloads about 20 MB of runtime (Python, pygame) from `pygame-web.github.io`.
That breaks in two common situations:

- **github.io is blocked.** Many school and company networks block it, so the game never starts.
- **The connection is slow.** Some hosts cut a download that takes more than about a minute.
  `main.wasm` alone is 4 MB compressed; on a slow line the page then waits on "Loading..." forever.

`pygbag-selfhost` copies the runtime next to your game and splits the large files into
512 KB chunks. A small loader downloads the chunks three at a time and retries any chunk that
fails or stalls. Nothing is loaded from github.io any more.

## Use

```sh
pip install git+https://github.com/therealpro-creator/pygbag-selfhost
python -m pygbag --build mygame              # as usual
python -m pygbag_selfhost mygame/build/web   # then once on the result
```

Upload `mygame/build/web` to your host (Netlify, Cloudflare Pages, GitHub Pages, itch.io...).
The first run downloads the runtime into `~/.cache/pygbag-selfhost`; later runs use that copy.

Options:

| Option | Meaning |
|---|---|
| `--packages pygame numpy` | Packages your game imports, as named in the pygbag index (default: `pygame`) |
| `--chunk-kb 512` | Chunk size |
| `--lang tr` | Loading text language (`en`, `tr`) |
| `--no-headers` | Do not write `_headers` (cache rules for Netlify / Cloudflare Pages) |

Needs only the Python standard library. Run it once per build: building again with pygbag
gives you a fresh page to process.

## Limits

- Tested with **pygbag 0.9.3** (Python 3.12). Other versions are refused rather than half-patched.
- Packages that are not in the pygbag index cannot be self-hosted by this tool.
- The tool edits the default pygbag template. A heavily customised template may need the
  `<head>` tag and the `cdn : "..."` line to stay as pygbag writes them.

## How it was tested

The unit tests (`python -m unittest`) run offline against a fake CDN. The tool was also run on a
real pygbag build served by a test server that cut 35% of the chunk downloads in half: the game
started, and the browser made no request outside the test server.

It was written for [Siber Oda · Sınıf Modu](https://siberoda-sinif.netlify.app), a classroom
cyber-security game played on school smart boards, where github.io was blocked and the home
connection kept cutting the download.

## Türkçe

pygbag ile web'e çıkardığın pygame oyunu, okul ağında github.io engelli olduğu için açılmıyorsa
ya da yavaş internette "Loading..." ekranında kalıyorsa bu araç iki sorunu da çözer: Python
ortamını kendi sitene koyar, büyük dosyaları küçük parçalara böler ve kopan parçayı yeniden
indirir. Kullanım: önce `python -m pygbag --build oyunum`, sonra
`python -m pygbag_selfhost oyunum/build/web --lang tr`.

## License

MIT. pygbag and the runtime files it downloads are under their own licenses
([pygbag: MIT](https://github.com/pygame-web/pygbag)).
