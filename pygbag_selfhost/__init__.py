"""Self-host the pygbag runtime and load its large files in small, retryable chunks.

Run it on a finished pygbag build (after `python -m pygbag --build <game>`):

    python -m pygbag_selfhost <game>/build/web

What it does:
1. Downloads the runtime files that a pygbag page normally loads from pygame-web.github.io
   (and the wheels of the packages you list) into build/web/cdn/, and points the page at them.
   Useful where github.io is blocked, for example on many school networks.
2. Splits the large files (main.wasm, main.data, the wheels) into small chunks and adds a loader
   that downloads them with retries. On a slow connection, hosts may cut a long download short;
   without this the page waits on "Loading..." forever.

Only the Python standard library is used. Tested with pygbag 0.9.3 (Python 3.12).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.request

__version__ = "0.1.0"

UPSTREAM = "https://pygame-web.github.io/cdn/"
SUPPORTED = {"0.9.3": "312"}  # pygbag version -> CPython build
ABI, API = "cp{py}", "wasm32_bi_emscripten"
LOADER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loader.js")
DEFAULT_CACHE = os.path.join(os.path.expanduser("~"), ".cache", "pygbag-selfhost")

# The loader must be in the page before pythons.js asks for main.wasm. The template opens <head>
# right after the embedded Python block.
HEAD_ANCHOR = "<head>"
# pygbag sets PYGPI (the package index address) only for localhost. Set it from the page's own
# location so wheels come from our cdn/ folder. Inserted before this line of cpythonrc.py.
RC_ANCHOR = "        from platform import window, document, ffi\n"
RC_PATCH = (
    "        os.environ['PYGPI'] = str(platform.window.location.href).split('#')[0].split('?')[0]"
    ".rsplit('/', 1)[0] + '/cdn/'\n"
)

MESSAGES = {
    "en": {"loading": "Loading: {p}%", "retry": "Slow connection, retrying: {p}%",
           "failed": "Could not connect. Please reload the page."},
    "tr": {"loading": "Yükleniyor: %{p}", "retry": "Bağlantı zayıf, yeniden deneniyor: %{p}",
           "failed": "İnternet bağlantısı kurulamadı. Sayfayı yenileyin."},
}


class SelfHostError(Exception):
    pass


def runtime_files(version, py):
    return [
        f"{version}/pythons.js", f"{version}/empty.html", f"{version}/empty.ogg", f"{version}/cpythonrc.py",
        f"{version}/cpython{py}/main.js", f"{version}/cpython{py}/main.data", f"{version}/cpython{py}/main.wasm",
        "vtx.js", "vt/xterm.css", "vt/xterm.js", "vt/xterm-addon-image.js", f"index-{version}-cp{py}.json",
    ]


def fetch(url):
    with urllib.request.urlopen(url, timeout=300) as response:
        return response.read()


def cached(path, cache, upstream=UPSTREAM):
    """Downloads upstream/path once into the cache and returns the local file path."""
    target = os.path.join(cache, *path.split("/"))
    if not os.path.exists(target):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        data = fetch(upstream + path)
        with open(target + ".tmp", "wb") as f:
            f.write(data)
        os.replace(target + ".tmp", target)
    return target


def detect_version(html):
    found = set(re.findall(re.escape(UPSTREAM) + r"(\d+\.\d+\.\d+)/", html))
    if not found:
        if re.search(r'"cdn/\d+\.\d+\.\d+/', html):
            raise SelfHostError("This page is already self-hosted. Build the game again, then run this once.")
        raise SelfHostError("No pygbag CDN address found in index.html. Is this a pygbag build/web folder?")
    if len(found) > 1:
        raise SelfHostError(f"Several pygbag versions in index.html: {sorted(found)}")
    version = found.pop()
    if version not in SUPPORTED:
        raise SelfHostError(f"pygbag {version} is not supported yet (supported: {', '.join(SUPPORTED)}).")
    return version


def wheel_paths(index, packages, py):
    paths = []
    for name in packages:
        if name not in index:
            raise SelfHostError(f"Package {name!r} is not in the pygbag package index.")
        path = index[name].replace("<abi>", ABI.format(py=py)).replace("<api>", API)
        if path not in paths:
            paths.append(path)
    return paths


def replace_once(text, old, new, what):
    count = text.count(old)
    if count != 1:
        raise SelfHostError(f"Unexpected pygbag template ({what}: found {count}, expected 1).")
    return text.replace(old, new)


def mirror(web, version, py, packages, cache):
    files = runtime_files(version, py)
    for path in files:
        target = os.path.join(web, "cdn", *path.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(cached(path, cache), target)
    with open(os.path.join(web, "cdn", f"index-{version}-cp{py}.json"), encoding="utf-8") as f:
        index = json.load(f)
    wheels = wheel_paths(index, packages, py)
    for path in wheels:
        target = os.path.join(web, "cdn", *path.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(cached(path, cache), target)

    vtx = os.path.join(web, "cdn", "vtx.js")
    with open(vtx, encoding="utf-8") as f:
        text = f.read()
    with open(vtx, "w", encoding="utf-8", newline="\n") as f:
        f.write(replace_once(text, UPSTREAM + "vt/", "cdn/vt/", "terminal fallback address in vtx.js"))
    rc = os.path.join(web, "cdn", version, "cpythonrc.py")
    with open(rc, encoding="utf-8") as f:
        text = f.read()
    with open(rc, "w", encoding="utf-8", newline="\n") as f:
        f.write(replace_once(text, RC_ANCHOR, RC_PATCH + RC_ANCHOR, "cpythonrc.py anchor"))
    return [f"{version}/cpython{py}/main.wasm", f"{version}/cpython{py}/main.data"] + wheels


def chunk(web, paths, chunk_size):
    folder = os.path.join(web, "cdn", "chunks")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    files = {}
    for path in paths:
        with open(os.path.join(web, "cdn", *path.split("/")), "rb") as f:
            data = f.read()
        # The name follows the content, so a browser never mixes chunks of two versions.
        name = hashlib.sha256(data).hexdigest()[:12]
        for i in range(0, len(data), chunk_size):
            # .wasm so that hosts compress the chunks (application/wasm is compressed, octet-stream often not).
            with open(os.path.join(folder, f"{name}-{i // chunk_size}.wasm"), "wb") as f:
                f.write(data[i:i + chunk_size])
        files[path.rsplit("/", 1)[1]] = {"name": name, "size": len(data)}
    return files


def patch_page(html, version, files, chunk_size, lang):
    html = html.replace(UPSTREAM + version + "/", f"cdn/{version}/")
    html = replace_once(html, f'    cdn : "cdn/{version}/",',
                        f'    cdn : new URL("cdn/{version}/", document.baseURI).href,', "config.cdn line")
    with open(LOADER, encoding="utf-8") as f:
        loader = f.read()
    settings = {"chunkSize": chunk_size, "files": files, "text": MESSAGES[lang]}
    loader = replace_once(loader, "/*SETTINGS*/", json.dumps(settings, ensure_ascii=False), "loader settings slot")
    html = html.replace(HEAD_ANCHOR, HEAD_ANCHOR + "<script>\n" + loader + "</script>", 1)
    if UPSTREAM in html:
        raise SelfHostError("index.html still points at pygame-web.github.io after patching.")
    return html


def run(web, packages=("pygame",), chunk_kb=512, lang="en", cache=DEFAULT_CACHE, netlify_headers=True):
    page = os.path.join(web, "index.html")
    if not os.path.exists(page):
        raise SelfHostError(f"{page} not found. Run pygbag --build first.")
    with open(page, encoding="utf-8") as f:
        html = f.read()
    version = detect_version(html)
    if HEAD_ANCHOR not in html:
        raise SelfHostError("Unexpected pygbag template (no <head>).")
    py = SUPPORTED[version]
    large = mirror(web, version, py, packages, cache)
    files = chunk(web, large, chunk_kb * 1024)
    html = patch_page(html, version, files, chunk_kb * 1024, lang)
    with open(page, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    if netlify_headers:
        # Chunk names change with their content, so browsers may keep them forever (Netlify, Cloudflare Pages).
        with open(os.path.join(web, "_headers"), "w", encoding="utf-8", newline="\n") as f:
            f.write("/cdn/chunks/*\n  Cache-Control: public,max-age=31536000,immutable\n")
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("web", help="the build/web folder made by pygbag")
    parser.add_argument("--packages", nargs="*", default=["pygame"],
                        help="packages your game imports, as named in the pygbag index (default: pygame)")
    parser.add_argument("--chunk-kb", type=int, default=512, help="chunk size in KB (default: 512)")
    parser.add_argument("--lang", choices=sorted(MESSAGES), default="en", help="loading screen language")
    parser.add_argument("--cache", default=DEFAULT_CACHE, help="where downloaded runtime files are kept")
    parser.add_argument("--no-headers", action="store_true", help="do not write a _headers file")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    try:
        files = run(args.web, args.packages, args.chunk_kb, args.lang, args.cache, not args.no_headers)
    except SelfHostError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    total = sum(f["size"] for f in files.values())
    print(f"Done: {len(files)} large files ({total / 1e6:.1f} MB) are now self-hosted and chunked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
