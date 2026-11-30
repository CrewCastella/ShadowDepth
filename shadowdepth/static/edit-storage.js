"use strict";
// 書き込み中に編集が続いたら、次は最後に要求された状態だけを保存する。
const editWrites = new Map();
const queuedEdits = new Map();
const storedMasks = new WeakMap();
const editQuery = (photo) => `id=${encodeURIComponent(photo.id)}`;
const maskUrl = (photo, id) => `/api/edit-mask?${editQuery(photo)}&mask=${encodeURIComponent(id)}`;

function persistHistory(photo, history) {
  if (!photo || !history) return;
  queuedEdits.set(photo.id, { photo, pos: history.pos, entries: history.entries.map(({ label, state }) => ({ label, state })) });
  if (editWrites.has(photo.id)) return;
  const pending = Promise.resolve().then(async () => {
    while (queuedEdits.has(photo.id)) {
      const next = queuedEdits.get(photo.id);
      queuedEdits.delete(photo.id);
      try {
        await writeHistory(next);
      } catch (error) {
        storedMasks.delete(next.photo);
        toast("編集状態を保存できませんでした。 " + error.message, true);
      }
    }
    editWrites.delete(photo.id);
  });
  editWrites.set(photo.id, pending);
}

async function writeHistory({ photo, entries, pos }) {
  const masks = new Map();
  const metadata = entries.map(({ label, state }) => ({
    label, state: { ...state, layers: state.layers.map(({ snap, ...layer }) => {
      masks.set(String(layer.maskId), snap);
      return layer;
    }) },
  }));
  const stored = storedMasks.get(photo);
  for (const [id, snap] of masks) {
    if (stored?.has(id)) continue;
    const png = await new Promise((resolve) => maskCanvas(snap).toBlob(resolve, "image/png"));
    if (!png) throw new Error("範囲を PNG に変換できませんでした");
    const response = await fetch(maskUrl(photo, id), { method: "POST", body: png });
    if (!response.ok) throw new Error((await response.json()).error);
  }
  await post(`/api/edit?${editQuery(photo)}`, { version: 2, pos, entries: metadata });
  storedMasks.set(photo, new Set(masks.keys()));
}

function validateHistory(saved, defaults) {
  const invalid = () => { throw new Error("編集データの形式が正しくありません"); };
  const object = (value) => !!value && typeof value === "object" && !Array.isArray(value);
  const rt = (value) => {
    if (!object(value) || Object.keys(defaults).some((key) => Object.hasOwn(value, key) && !Number.isFinite(value[key]))) invalid();
    return { ...defaults, ...value };
  };
  if (!object(saved) || ![1, 2].includes(saved.version) || !Array.isArray(saved.entries)
      || !Number.isInteger(saved.pos) || saved.pos < 0 || saved.pos >= saved.entries.length
      || (saved.version === 1 && !object(saved.masks))) invalid();
  const ids = new Set();
  const entries = saved.entries.map((entry) => {
    if (!object(entry) || typeof entry.label !== "string" || !object(entry.state)) invalid();
    const state = entry.state;
    if (!Array.isArray(state.layers) || !Number.isSafeInteger(state.selected)
        || !Number.isFinite(state.aperture) || !Number.isFinite(state.hi)
        || (state.focus != null && (!Array.isArray(state.focus) || state.focus.length !== 2 || !state.focus.every(Number.isFinite)))
        || (state.crop != null && (!object(state.crop) || !["x", "y", "w", "h"].every((key) => Number.isFinite(state.crop[key]))
          || state.crop.w <= 0 || state.crop.h <= 0))) invalid();
    const uids = new Set();
    const layers = state.layers.map((layer) => {
      if (!object(layer) || !Number.isSafeInteger(layer.uid) || uids.has(layer.uid)
          || typeof layer.name !== "string" || typeof layer.group !== "string" || typeof layer.visible !== "boolean"
          || !["string", "number"].includes(typeof layer.maskId)
          || !/^(?:[0-9]{1,16}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/.test(String(layer.maskId))) invalid();
      const id = String(layer.maskId);
      if (saved.version === 1 && (!Object.hasOwn(saved.masks, id)
          || typeof saved.masks[id] !== "string" || !saved.masks[id].startsWith("data:image/png;base64,"))) invalid();
      uids.add(layer.uid);
      ids.add(id);
      return { ...layer, rt: rt(layer.rt) };
    });
    return { label: entry.label, state: { ...state, rt: rt(state.rt), layers } };
  });
  return { entries, ids };
}

async function readHistory(photo, makeSignature, signal) {
  const response = await fetch(`/api/edit?${editQuery(photo)}`, { cache: "no-store", signal });
  if (!response.ok) throw new Error("編集データを読み込めません");
  const saved = await response.json();
  if (saved === null) return null;
  const { entries, ids } = validateHistory(saved, Retouch.defaults());
  const masks = new Map();
  for (const id of ids) {
    const url = saved.version === 2 ? maskUrl(photo, id) : saved.masks[id];
    const response = await fetch(url, { signal });
    if (!response.ok) throw new Error("編集データの範囲が見つかりません");
    const bitmap = await createImageBitmap(await response.blob());
    try {
      if (bitmap.width > 2048 || bitmap.height > 2048) throw new Error("編集データの範囲が大きすぎます");
      const canvas = document.createElement("canvas");
      canvas.width = bitmap.width; canvas.height = bitmap.height;
      canvas.getContext("2d").drawImage(bitmap, 0, 0);
      masks.set(id, captureMask(canvas));
    } finally {
      bitmap.close();
    }
  }
  for (const entry of entries) {
    for (const layer of entry.state.layers) layer.snap = masks.get(String(layer.maskId));
    entry.sig = makeSignature(entry.state);
    entry.key = null;
  }
  if (saved.version === 2) storedMasks.set(photo, ids);
  return { entries, pos: saved.pos };
}

// 範囲は白の不透明度だけで表せるため、履歴には画素あたり 1 バイトを保持する。
function captureMask(canvas) {
  const { width, height } = canvas;
  const rgba = canvas.getContext("2d").getImageData(0, 0, width, height).data;
  const alpha = new Uint8Array(width * height);
  for (let i = 0; i < alpha.length; i++) alpha[i] = rgba[i * 4 + 3];
  return { width, height, alpha };
}

function putMask(ctx, { width, height, alpha }) {
  const image = ctx.createImageData(width, height);
  for (let i = 0; i < alpha.length; i++) {
    const at = i * 4;
    image.data[at] = image.data[at + 1] = image.data[at + 2] = 255;
    image.data[at + 3] = alpha[i];
  }
  ctx.putImageData(image, 0, 0);
}

function maskCanvas(snap) {
  const canvas = document.createElement("canvas");
  canvas.width = snap.width; canvas.height = snap.height;
  putMask(canvas.getContext("2d"), snap);
  return canvas;
}
