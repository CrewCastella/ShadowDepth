"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../shadowdepth/static/edit-storage.js"), "utf8"), context);
const { validateHistory, captureMask, putMask, persistHistory } = context;
const label = "編集";
const layer = { uid: 1, name: "範囲", group: "", visible: true, rt: { exposure: 2 }, maskId: 12 };
const state = { rt: {}, layers: [layer], selected: 1, aperture: 2, hi: 0, crop: null, focus: null };
const legacy = { version: 1, entries: [{ label, state }], pos: 0, masks: { 12: "data:image/png;base64,dGVzdA==" } };
const defaults = { exposure: 0, contrast: 0 };

const decoded = validateHistory(legacy, defaults).entries[0].state;
assert.equal(decoded.rt.exposure, 0);
assert.equal(decoded.layers[0].rt.exposure, 2);
assert.equal(decoded.layers[0].rt.contrast, 0);
assert.throws(() => validateHistory({ ...legacy, version: 3 }, defaults));
assert.throws(() => validateHistory({ ...legacy, masks: {} }, defaults));
assert.throws(() => validateHistory({ ...legacy, pos: 1 }, defaults));

const pixels = new Uint8ClampedArray([255, 255, 255, 24, 0, 0, 0, 0, 255, 255, 255, 255]);
const snap = captureMask({
  width: 3, height: 1,
  getContext: () => ({ getImageData: () => ({ data: pixels }) }),
});
assert.equal(snap.alpha.byteLength, 3);
assert.deepEqual(Array.from(snap.alpha), [24, 0, 255]);
putMask({
  createImageData: () => ({ data: new Uint8ClampedArray(12) }),
  putImageData: (image) => assert.deepEqual(Array.from(image.data).filter((_, i) => i % 4 === 3), [24, 0, 255]),
}, snap);

async function checkWrites() {
  const photo = { id: "first" };
  const history = (pos, savedLayer = layer) => ({
    pos, entries: Array.from({ length: pos + 1 }, () => ({ label, state: { ...state, layers: [{ ...savedLayer, snap }] } })),
  });
  let release, started;
  const blocked = new Promise((resolve) => { release = resolve; });
  const firstPost = new Promise((resolve) => { started = resolve; });
  const uploads = [], manifests = [];
  Object.assign(context, {
    document: { createElement: () => ({
      getContext: () => ({
        createImageData: () => ({ data: new Uint8ClampedArray(12) }),
        putImageData: () => {},
      }),
      toBlob: (callback) => callback(new Blob()),
    }) },
    fetch: async (url) => { uploads.push(url); return { ok: true }; },
    post: async (url, payload) => {
      manifests.push([url, payload.pos]);
      if (url.endsWith("first") && payload.pos === 0) { started(); await blocked; }
    },
    toast: (message) => { throw new Error(message); },
  });
  const writes = vm.runInContext("editWrites", context);
  persistHistory(photo, history(0));
  await firstPost;
  persistHistory(photo, history(1, { ...layer, maskId: 18 }));
  persistHistory(photo, history(2));
  persistHistory({ id: "second" }, history(0));
  const pending = writes.get(photo.id);
  await writes.get("second");
  release();
  await pending;
  assert.deepEqual(manifests, [["/api/edit?id=first", 0], ["/api/edit?id=second", 0], ["/api/edit?id=first", 2]]);
  assert.deepEqual(uploads, ["/api/edit-mask?id=first&mask=12", "/api/edit-mask?id=second&mask=12"]);
  assert.equal(writes.size, 0);
}

checkWrites().catch((error) => { console.error(error); process.exitCode = 1; });
