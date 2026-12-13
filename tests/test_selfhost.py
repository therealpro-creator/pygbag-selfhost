"""Offline tests: the upstream CDN is replaced by a fake that serves generated files."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import pygbag_selfhost as sh

V, PY = "0.9.3", "312"
WHEEL = "cp312/pygame_ce-2.5.7-cp312-cp312-wasm32_bi_emscripten.whl"

PAGE = f"""<html><script src="{sh.UPSTREAM}{V}/pythons.js" type=module id="site">#<!--
print("hello")
# --></script><head><!--
--><script type="application/javascript">
config = {{
    cdn : "{sh.UPSTREAM}{V}/",
    autorun : 0,
}}
</script>
<script src="{sh.UPSTREAM}{V}//browserfs.min.js"></script>
</head><body><iframe src="{sh.UPSTREAM}{V}/empty.html"></iframe></body></html>
"""


def fake_file(path):
    if path.endswith(".json"):
        return json.dumps({"pygame": "cp312/pygame_ce-2.5.7-<abi>-<abi>-<api>.whl",
                           "numpy": "cp312/numpy-2.0.2-<abi>-<abi>-pyodide_2024_0_wasm32.whl"}).encode()
    if path == "vtx.js":
        return f'const fallback = "{sh.UPSTREAM}vt/";'.encode()
    if path.endswith("cpythonrc.py"):
        return ("import os\n" + sh.RC_ANCHOR + "print(1)\n").encode()
    size = {"main.wasm": 1_300_000, "main.data": 700_000}.get(path.rsplit("/", 1)[1], 1000)
    return bytes((i * 7 + len(path)) % 251 for i in range(size))


def fake_fetch(url):
    assert url.startswith(sh.UPSTREAM), url
    return fake_file(url[len(sh.UPSTREAM):])


class SelfHostTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.web = os.path.join(self.tmp, "web")
        os.makedirs(self.web)
        with open(os.path.join(self.web, "index.html"), "w", encoding="utf-8") as f:
            f.write(PAGE)
        self.cache = os.path.join(self.tmp, "cache")
        patcher = mock.patch.object(sh, "fetch", side_effect=fake_fetch)
        self.fetch = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp)

    def page(self):
        with open(os.path.join(self.web, "index.html"), encoding="utf-8") as f:
            return f.read()

    def test_page_points_at_own_site_and_has_loader(self):
        sh.run(self.web, cache=self.cache, chunk_kb=256)
        html = self.page()
        self.assertNotIn("github.io", html)
        self.assertIn('cdn : new URL("cdn/0.9.3/", document.baseURI).href,', html)
        self.assertLess(html.index("pygbag-selfhost loader"), html.index("config = {"),
                        "loader must run before the runtime starts")
        self.assertNotIn("/*SETTINGS*/", html)

    def test_chunks_rebuild_the_original_files(self):
        files = sh.run(self.web, cache=self.cache, chunk_kb=256)
        self.assertEqual(set(files), {"main.wasm", "main.data", WHEEL.rsplit("/", 1)[1]})
        for path in (f"{V}/cpython{PY}/main.wasm", f"{V}/cpython{PY}/main.data", WHEEL):
            info = files[path.rsplit("/", 1)[1]]
            parts, i = [], 0
            while True:
                p = os.path.join(self.web, "cdn", "chunks", f"{info['name']}-{i}.wasm")
                if not os.path.exists(p):
                    break
                with open(p, "rb") as f:
                    parts.append(f.read())
                i += 1
            self.assertEqual(b"".join(parts), fake_file(path))
            self.assertTrue(all(len(x) <= 256 * 1024 for x in parts))

    def test_runtime_is_patched(self):
        sh.run(self.web, cache=self.cache)
        with open(os.path.join(self.web, "cdn", "vtx.js"), encoding="utf-8") as f:
            self.assertIn('"cdn/vt/"', f.read())
        with open(os.path.join(self.web, "cdn", V, "cpythonrc.py"), encoding="utf-8") as f:
            self.assertIn("PYGPI", f.read())
        with open(os.path.join(self.web, "_headers"), encoding="utf-8") as f:
            self.assertIn("immutable", f.read())

    def test_extra_packages_and_cache(self):
        sh.run(self.web, packages=["pygame", "numpy"], cache=self.cache)
        self.assertTrue(os.path.exists(os.path.join(self.web, "cdn", "cp312",
                                                    "numpy-2.0.2-cp312-cp312-pyodide_2024_0_wasm32.whl")))
        calls = self.fetch.call_count
        shutil.rmtree(self.web)
        self.setUp_page_again()
        sh.run(self.web, cache=self.cache)
        self.assertEqual(self.fetch.call_count, calls, "second run uses the cache")

    def setUp_page_again(self):
        os.makedirs(self.web)
        with open(os.path.join(self.web, "index.html"), "w", encoding="utf-8") as f:
            f.write(PAGE)

    def test_errors(self):
        sh.run(self.web, cache=self.cache)
        with self.assertRaisesRegex(sh.SelfHostError, "already self-hosted"):
            sh.run(self.web, cache=self.cache)
        with open(os.path.join(self.web, "index.html"), "w", encoding="utf-8") as f:
            f.write(PAGE.replace("0.9.3", "0.8.0"))
        with self.assertRaisesRegex(sh.SelfHostError, "not supported"):
            sh.run(self.web, cache=self.cache)
        with open(os.path.join(self.web, "index.html"), "w", encoding="utf-8") as f:
            f.write(PAGE)
        with self.assertRaisesRegex(sh.SelfHostError, "not in the pygbag package index"):
            sh.run(self.web, packages=["nope"], cache=self.cache)
        self.assertEqual(sh.main([os.path.join(self.tmp, "missing")]), 1)


if __name__ == "__main__":
    unittest.main()
