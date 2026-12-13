// pygbag-selfhost loader: downloads the large runtime files in small chunks and retries any chunk
// that fails or stalls. Only requests for the listed files are changed; everything else is untouched.
(function () {
    const SETTINGS = /*SETTINGS*/;
    const PARALLEL = 3, CHUNK_TIMEOUT = 60000, MAX_TRIES = 40;
    const nativeFetch = window.fetch.bind(window);
    const sleep = ms => new Promise(done => setTimeout(done, ms));
    const results = {};
    const queue = [];
    let loaded = 0, running = 0;
    const total = Object.values(SETTINGS.files).reduce((sum, f) => sum + f.size, 0);

    function show(key) {
        const box = document.getElementById("infobox");
        if (box) box.innerText = SETTINGS.text[key].replace("{p}", Math.floor(100 * loaded / total));
    }
    function next() {
        while (running < PARALLEL && queue.length) {
            running++;
            queue.shift()().finally(() => { running--; next(); });
        }
    }
    async function once(url, size) {
        const abort = new AbortController();
        const timer = setTimeout(() => abort.abort(), CHUNK_TIMEOUT);
        try {
            const response = await nativeFetch(url, {signal: abort.signal});
            if (!response.ok) throw new Error("HTTP " + response.status);
            const data = await response.arrayBuffer();
            if (data.byteLength !== size) throw new Error("short chunk");
            return data;
        } finally {
            clearTimeout(timer);
        }
    }
    async function piece(url, size) {
        for (let attempt = 1; ; attempt++) {
            try {
                const data = await once(url, size);
                loaded += size;
                show("loading");
                return data;
            } catch (error) {
                console.warn("pygbag-selfhost: retrying", url, attempt, String(error));
                if (attempt >= MAX_TRIES) {
                    show("failed");
                    throw error;
                }
                if (attempt >= 3) show("retry");
                await sleep(Math.min(1000 * attempt, 5000));
            }
        }
    }
    function download(file) {
        if (!results[file]) {
            const {name, size} = SETTINGS.files[file];
            const parts = [];
            for (let i = 0; i * SETTINGS.chunkSize < size; i++) {
                const url = new URL("cdn/chunks/" + name + "-" + i + ".wasm", document.baseURI).href;
                const partSize = Math.min(SETTINGS.chunkSize, size - i * SETTINGS.chunkSize);
                parts.push(new Promise((ok, fail) => queue.push(() => piece(url, partSize).then(ok, fail))));
            }
            results[file] = Promise.all(parts).then(chunks => new Blob(chunks, {
                type: file.endsWith(".wasm") ? "application/wasm" : "application/octet-stream"}));
            next();
        }
        return results[file];
    }
    function listed(url) {
        const last = String(url).split(/[?#]/)[0].split("/").pop();
        return Object.prototype.hasOwnProperty.call(SETTINGS.files, last) ? last : null;
    }

    window.fetch = function (request, options) {
        const file = listed(request && request.url || request);
        if (!file) return nativeFetch(request, options);
        return download(file).then(blob => new Response(blob, {status: 200, headers: {"Content-Type": blob.type}}));
    };
    const nativeOpen = XMLHttpRequest.prototype.open, nativeSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url, async) {
        this._selfhostFile = method === "GET" && async !== false ? listed(url) : null;
        return nativeOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function () {
        if (!this._selfhostFile) return nativeSend.apply(this, arguments);
        const type = this.responseType;
        download(this._selfhostFile).then(blob => {
            nativeOpen.call(this, "GET", URL.createObjectURL(blob), true);
            this.responseType = type;
            nativeSend.call(this);
        });
    };
    // Every listed file will be needed: start right away.
    for (const file of Object.keys(SETTINGS.files)) download(file).catch(() => {});
})();
