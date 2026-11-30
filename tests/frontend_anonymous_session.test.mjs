import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const correctionLibraryUrl = new URL("../frontend/src/js/correction-library.js", import.meta.url).href;
const documentWordFrequencyUrl = new URL("../frontend/src/js/document-word-frequency.js", import.meta.url).href;
const documentInputUrl = new URL("../frontend/src/js/document-input.js", import.meta.url).href;
const source = await readFile(new URL("../frontend/src/js/api.js", import.meta.url), "utf8");
const moduleSource = source
  .replaceAll('"./correction-library.js"', JSON.stringify(correctionLibraryUrl))
  .replaceAll('"./document-word-frequency.js"', JSON.stringify(documentWordFrequencyUrl))
  .replaceAll('"./document-input.js"', JSON.stringify(documentInputUrl));
const moduleUrl = `data:text/javascript;base64,${Buffer.from(moduleSource).toString("base64")}`;

function setGlobal(name, value) {
  const previous = Object.getOwnPropertyDescriptor(globalThis, name);
  Object.defineProperty(globalThis, name, { configurable: true, writable: true, value });
  return () => {
    if (previous) Object.defineProperty(globalThis, name, previous);
    else delete globalThis[name];
  };
}

test("API client bootstraps anonymous session and adds CSRF to writes", async () => {
  const calls = [];
  const restoreWindow = setGlobal("window", {});
  const restoreDocument = setGlobal("document", {});
  const restoreFetch = setGlobal("fetch", async (url, options = {}) => {
    calls.push({ url: String(url), options });
    if (String(url).endsWith("/session")) {
      return new Response(JSON.stringify({ session_ready: true, csrf_token: "csrf-test-token", login_required: false }), {
        status: 200, headers: { "Content-Type": "application/json" },
      });
    }
    return new Response(JSON.stringify({ ok: true }), {
      status: 200, headers: { "Content-Type": "application/json" },
    });
  });

  try {
    const api = await import(`${moduleUrl}#${Date.now()}`);
    const response = await api.apiFetch("/api/test-write", { method: "POST", body: "{}" });
    assert.equal(response.status, 200);
    assert.equal(calls.length, 2);
    assert.match(calls[0].url, /\/session$/);
    assert.equal(calls[0].options.credentials, "include");
    assert.equal(calls[1].options.credentials, "include");
    assert.equal(new Headers(calls[1].options.headers).get("X-DocuFlow-CSRF"), "csrf-test-token");
  } finally {
    restoreFetch();
    restoreDocument();
    restoreWindow();
  }
});
