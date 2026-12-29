import assert from "node:assert/strict";
import test from "node:test";

const { dropHint, planDrop } = await import(new URL("../frontend/src/js/drop-files.js", import.meta.url).href);
const file = (name, type = "") => ({ name, type });
const ids = (plan) => plan.choices.map((choice) => choice.id);

test("one document opens right away when nothing is open", () => {
  for (const mode of ["single", "pages", "multi", "snip", "history"]) {
    const plan = planDrop([file("contoh.pdf")], { mode });
    assert.equal(plan.action, "open", mode);
    assert.deepEqual(plan.files.map((item) => item.name), ["contoh.pdf"]);
    assert.equal(plan.note, "");
  }
});

test("an open document is only replaced after asking", () => {
  const plan = planDrop([file("baru.pdf")], { mode: "single", open: { name: "lama.pdf", busy: false } });
  assert.equal(plan.action, "ask");
  assert.deepEqual(ids(plan), ["open"]);
  assert.match(plan.text, /baru\.pdf akan dibuka di Single PDF\. lama\.pdf ditutup, hasilnya tetap ada di Riwayat/);
  const busy = planDrop([file("baru.pdf")], { mode: "pages", open: { name: "lama.pdf", busy: true } });
  assert.match(busy.text, /Digital \/ Scan\. lama\.pdf masih diproses; prosesnya dihentikan/);
});

test("several documents are offered to Multi-document, not cut to the first one", () => {
  const plan = planDrop([file("a.pdf"), file("b.docx"), file("c.png")], { mode: "single" });
  assert.equal(plan.action, "ask");
  assert.deepEqual(ids(plan), ["multi", "first"]);
  assert.equal(plan.files.length, 3);
  assert.match(plan.text, /ketiganya sekaligus, pakai Multi-document/);
  assert.match(plan.choices[1].label, /Buka a\.pdf saja/);
});

test("Multi-document asks whether to add or replace, Snip always adds", () => {
  assert.equal(planDrop([file("a.pdf"), file("b.pdf")], { mode: "multi" }).action, "open");
  const plan = planDrop([file("c.pdf")], { mode: "multi", open: { count: 2, busy: true } });
  assert.deepEqual(ids(plan), ["append", "replace"]);
  assert.match(plan.text, /sedang memuat 2 dokumen.*proses yang masih berjalan dihentikan/);
  assert.equal(planDrop([file("a.pdf"), file("b.pdf")], { mode: "snip" }).action, "open");
});

test("files that cannot be opened are named and the open document stays", () => {
  const none = planDrop([file("catatan.txt", "text/plain")], { mode: "single", open: { name: "lama.pdf", busy: false } });
  assert.equal(none.action, "none");
  assert.match(none.note, /catatan\.txt dilewati: format belum didukung/);
  const some = planDrop([file("a.pdf"), file("b.xlsx"), file("c.zip")], { mode: "single" });
  assert.equal(some.action, "open");
  assert.match(some.note, /b\.xlsx, c\.zip dilewati/);
  assert.equal(planDrop([], { mode: "single" }).action, "none");
});

test("a dropped folder is explained, not treated as a document", () => {
  const plan = planDrop([file("Invoice Agustus")], { mode: "multi", folders: ["Invoice Agustus"] });
  assert.equal(plan.action, "none");
  assert.match(plan.note, /Folder dilewati\. Buka foldernya/);
  assert.equal(planDrop([file("Invoice Agustus"), file("a.pdf")], { mode: "multi", folders: ["Invoice Agustus"] }).action, "open");
});

test("the hint names the tab the files go to", () => {
  assert.equal(dropHint("single"), "Lepas untuk membuka di Single PDF");
  assert.equal(dropHint("history"), "Lepas untuk membuka di Single PDF");
  assert.equal(dropHint("snip"), "Lepas untuk menambahkan ke Snip");
});
