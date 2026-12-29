import assert from "node:assert/strict";
import test from "node:test";

const { fitTableZoom, stepTableZoom, addTableZoom } = await import(new URL("../frontend/src/js/table-zoom.js", import.meta.url).href);

test("Pas shows every column, and never makes a narrow table larger", () => {
  assert.equal(fitTableZoom(663, 798), 0.83);
  assert.ok(798 * fitTableZoom(663, 798) <= 663);
  assert.equal(fitTableZoom(940, 940), 1);
  assert.equal(fitTableZoom(1200, 800), 1);
  // By itself an enlarged table stays readable; the button goes further.
  assert.equal(fitTableZoom(663, 1500, 0.7), 0.7);
  assert.equal(fitTableZoom(663, 1500), 0.5);
  // A panel that is not shown has no width yet.
  assert.equal(fitTableZoom(0, 800), 1);
});

test("the buttons go to the next round step, up to their limits", () => {
  assert.equal(stepTableZoom(0.83, 1), 0.9);
  assert.equal(stepTableZoom(0.83, -1), 0.8);
  assert.equal(stepTableZoom(1, 1), 1.1);
  assert.equal(stepTableZoom(1, -1), 0.9);
  assert.equal(stepTableZoom(0.7, -1), 0.6);
  assert.equal(stepTableZoom(0.5, -1), 0.5);
  assert.equal(stepTableZoom(2, 1), 2);
});

test("a browser without CSS zoom keeps its panel as it was", () => {
  assert.equal(addTableZoom({ panel: {}, container: {}, footer: {} }), null);
});
