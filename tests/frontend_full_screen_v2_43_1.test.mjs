import assert from "node:assert/strict";
import test from "node:test";

// A small stand-in for the page: only what the full screen button touches.
const node = () => {
  const attributes = {};
  const listeners = {};
  return {
    attributes, listeners, children: [], isConnected: true, hidden: false,
    setAttribute: (name, value) => { attributes[name] = value; },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    addEventListener: (name, handler) => { listeners[name] = handler; },
  };
};
const calls = [];
const page = { ...node(), fullscreenEnabled: true, fullscreenElement: null, createElement: node, createElementNS: node };
page.documentElement = {
  async requestFullscreen() {
    calls.push("enter");
    if (page.refuse) throw new TypeError("not allowed");
    page.fullscreenElement = page.documentElement;
    page.listeners.fullscreenchange();
  },
};
page.exitFullscreen = async () => { calls.push("leave"); page.fullscreenElement = null; page.listeners.fullscreenchange(); };
globalThis.document = page;
Object.defineProperty(globalThis, "navigator", { configurable: true, value: { keyboard: {
  lock: async (keys) => { calls.push(`lock ${keys}`); }, unlock: () => { calls.push("unlock"); },
} } });
const { attachFullScreenButton, canFullScreen, isFullScreen, toggleFullScreen } = await import(new URL("../frontend/src/js/full-screen.js", import.meta.url).href);
const label = (button) => button.children[1].textContent;

test("one click fills the screen, the next one leaves it, and every button follows", async () => {
  const header = node();
  const popup = node();
  attachFullScreenButton(header);
  attachFullScreenButton(popup);
  assert.equal(label(header), "Layar penuh");
  assert.equal(await toggleFullScreen(), true);
  assert.deepEqual([label(header), label(popup)], ["Keluar layar penuh", "Keluar layar penuh"]);
  assert.equal(header.attributes["aria-pressed"], "true");
  // Esc keeps closing menus and popups of the app.
  assert.deepEqual(calls, ["enter", "lock Escape"]);
  assert.equal(await toggleFullScreen(), false);
  assert.equal(label(popup), "Layar penuh");
  assert.deepEqual(calls.slice(2), ["leave", "unlock"]);
});

test("leaving with the keyboard changes the button as well, and a removed card's button is let go", async () => {
  const card = node();
  attachFullScreenButton(card);
  await toggleFullScreen();
  card.isConnected = false;
  page.fullscreenElement = null;
  page.listeners.fullscreenchange();
  assert.equal(isFullScreen(), false);
  assert.equal(label(card), "Keluar layar penuh");
});

test("nothing breaks where full screen is refused or missing", async () => {
  page.refuse = true;
  assert.equal(await toggleFullScreen(), false);
  page.refuse = false;
  page.fullscreenEnabled = false;
  assert.equal(canFullScreen(), false);
  const button = node();
  attachFullScreenButton(button);
  assert.equal(button.hidden, true);
  page.fullscreenEnabled = true;
});
