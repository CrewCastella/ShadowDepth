// retouch.js のテスト（Node で実行: node tests/retouch_test.js）。画面や GPU は使わない。
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const R = require(path.join(__dirname, "..", "shadowdepth", "static", "retouch.js"));

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

// 幅 w・高さ h の写真を作る。pix(x, y) -> [r, g, b]、zOf(x, y) -> 深度位置
function sample(w, h, pix, zOf) {
  const rgba = new Uint8ClampedArray(w * h * 4), z = new Float32Array(w * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = y * w + x, [r, g, b] = pix(x, y);
    rgba.set([r, g, b, 255], i * 4);
    z[i] = zOf(x, y);
  }
  return { rgba, z };
}

test("初期値は何もしない状態", () => {
  const v = R.defaults();
  assert.ok(R.isNeutral(v));
  assert.ok(R.isNeutral({ ...v, bgStart: 60 }), "背景の境界だけ変えても描画は変わらない");
  assert.ok(!R.isNeutral({ ...v, exposure: 1 }));
  assert.ok(!R.isNeutral({ ...v, shade: 5 }));
});

test("スライダーの初期値は範囲の中にある", () => {
  for (const [id, , lo, hi, def] of R.ITEMS) assert.ok(lo <= def && def <= hi, id);
});

test("プリセットは既存の調整を置き換え、背景の境界を保つ", () => {
  for (const preset of R.PRESETS) {
    const v = R.applyPreset({ ...R.defaults(), bgStart: 40, exposure: 99 }, preset);
    assert.equal(v.bgStart, 40);
    assert.equal(v.exposure, 0);
    assert.ok(!R.isNeutral(v));
    for (const [id, , lo, hi] of R.ITEMS) assert.ok(v[id] >= lo && v[id] <= hi, id);
    const u = R.uniforms(v);
    for (const value of Object.values(u)) assert.ok(Number.isFinite(value));
  }
});

test("トーン調整はシェーダー用の値に変換される", () => {
  const v = { ...R.defaults(), curveDark: -100, curveMid: 50, curveLight: 100 };
  assert.ok(!R.isNeutral(v));
  const u = R.uniforms(v);
  assert.equal(u.curveDark, -1);
  assert.equal(u.curveMid, 0.5);
  assert.equal(u.curveLight, 1);
});

test("深度位置: ピントが 0、奥が +1、手前が -1", () => {
  assert.equal(R.depthPos(0.5, 0.5, 0, 1), 0);
  assert.equal(R.depthPos(0, 0.5, 0, 1), 1);
  assert.equal(R.depthPos(1, 0.5, 0, 1), -1);
  assert.equal(R.depthPos(0.25, 0.5, 0, 1), 0.5);
  assert.equal(R.depthPos(2, 0.5, 0, 1), -1, "範囲の外は丸める");
});

test("深度位置: ピントが範囲の端でも NaN にならない", () => {
  for (const inv of [0, 0.3, 1]) {
    for (const focus of [0, 1]) assert.ok(Number.isFinite(R.depthPos(inv, focus, 0, 1)), `${inv} ${focus}`);
  }
  assert.equal(R.depthPos(0.3, 0.3, 0.3, 0.3), 0, "範囲が 0 幅でも落ちない");
});

test("背景の度合いは境界から 0.25 かけて 0 → 1", () => {
  assert.equal(R.bgMask(0.1, 0.25), 0);
  assert.equal(R.bgMask(0.5, 0.25), 1);
  assert.ok(R.bgMask(0.375, 0.25) > 0.4 && R.bgMask(0.375, 0.25) < 0.6);
});

test("シェーダーへの値: 明るさ ±100 は ±1.5 段", () => {
  const u = R.uniforms({ ...R.defaults(), exposure: 100, bgBright: -100, contrast: 50 });
  assert.equal(u.ev, 1.5);
  assert.equal(u.bgEv, -1.5);
  assert.equal(u.contrast, 0.5);
  assert.equal(u.bgStart, 0.25);
});

const bounded = (v) => {
  for (const [id, , lo, hi] of R.ITEMS) {
    assert.ok(Number.isInteger(v[id]), `${id} は整数`);
    assert.ok(lo <= v[id] && v[id] <= hi, `${id}=${v[id]} が範囲外`);
  }
};

test("自動: 暗い写真は明るくする", () => {
  const s = sample(32, 18, () => [40, 40, 40], () => 0);
  const { values } = R.suggest(s);
  assert.ok(values.exposure > 20, `exposure=${values.exposure}`);
  assert.equal(values.highlights, 0);
  bounded(values);
});

test("自動: 明るい写真は暗くする", () => {
  const s = sample(32, 18, (x) => [200 + (x % 3), 200, 200], () => 0);
  const { values } = R.suggest(s);
  assert.ok(values.exposure < -20, `exposure=${values.exposure}`);
  bounded(values);
});

test("自動: ほぼ一色の写真はコントラストを触らない。眠たい写真は上げる", () => {
  const flat = sample(32, 18, () => [228, 180, 185], () => 0);
  assert.equal(R.suggest(flat).values.contrast, 0);
  const hazy = sample(32, 18, (x) => (x < 16 ? [90, 90, 90] : [170, 170, 170]), () => 0);
  assert.ok(R.suggest(hazy).values.contrast > 0);
});

test("自動: 明るくする量には上限がある", () => {
  const black = sample(32, 18, () => [14, 14, 14], () => 0);
  assert.equal(R.suggest(black).values.exposure, 40);
});

test("自動: 白飛びしかけていればハイライトを下げ、黒つぶれならシャドウを上げる", () => {
  const blown = sample(32, 18, (x) => (x < 8 ? [255, 255, 255] : [120, 110, 100]), () => 0);
  assert.ok(R.suggest(blown).values.highlights < 0);
  const crushed = sample(32, 18, (x) => (x < 12 ? [2, 2, 2] : [150, 140, 130]), () => 0);
  assert.ok(R.suggest(crushed).values.shadows > 0);
});

test("自動: 背景が被写体より明るければ背景を暗くし、奥行きを足す", () => {
  const s = sample(40, 20, (x) => (x < 20 ? [90, 70, 60] : [225, 230, 250]), (x) => (x < 20 ? 0 : 0.9));
  const { values, notes } = R.suggest(s);
  assert.ok(values.bgBright < 0, `bgBright=${values.bgBright}`);
  assert.ok(values.shade > 0 && values.split > 0);
  assert.ok(notes.some((t) => t.includes("背景の明るさ")));
  bounded(values);
});

test("自動: 背景が写っていない写真には奥行きレタッチをしない", () => {
  const s = sample(32, 18, () => [120, 110, 100], () => 0);
  const { values } = R.suggest(s);
  for (const id of ["bgBright", "bgSat", "shade", "haze", "split"]) assert.equal(values[id], 0, id);
});

test("自動: 説明は変えたスライダーと一対一", () => {
  const s = sample(40, 20, (x) => (x < 20 ? [40, 30, 30] : [200, 210, 230]), (x) => (x < 20 ? 0 : 0.8));
  const { values, notes } = R.suggest(s, 25);
  const changed = R.ITEMS.filter(([id, , , , def]) => id !== "bgStart" && values[id] !== def);
  assert.equal(notes.length, changed.length);
});

test("自動: 背景の境界は渡した値のまま", () => {
  const s = sample(8, 8, () => [128, 128, 128], () => 0);
  assert.equal(R.suggest(s, 40).values.bgStart, 40);
});

test("霞の色: 暗い写真ほど暗い（下限 0.25、上限 1）", () => {
  const dark = new Uint8ClampedArray(4 * 16).fill(10), light = new Uint8ClampedArray(4 * 16).fill(250);
  assert.equal(R.hazeTone(dark), 0.25);
  assert.equal(R.hazeTone(light), 1);
});

test("拡張レンジ: 端の値に着くと幅が広がり、内側に戻ると元の幅になる", () => {
  assert.deepEqual(R.sliderRange("exposure", 0), [-100, 100]);
  assert.deepEqual(R.sliderRange("exposure", 99), [-100, 100]);
  assert.deepEqual(R.sliderRange("exposure", 100), [-500, 500]);
  assert.deepEqual(R.sliderRange("exposure", -100), [-500, 500]);
  assert.deepEqual(R.sliderRange("exposure", 320), [-500, 500]);
  assert.deepEqual(R.sliderRange("shade", 0), [0, 100], "下限が 0 の項目は、0 では広がらない");
  assert.deepEqual(R.sliderRange("shade", 100), [0, 500]);
  assert.deepEqual(R.sliderRange("saturation", -100), [-100, 100], "彩度は −100 が白黒なので広がらない");
  assert.deepEqual(R.sliderRange("saturation", 100), [-100, 500]);
});

test("拡張レンジ: 範囲の外に意味が無い項目は広げない", () => {
  for (const id of ["hue", "lightness", "bgStart"]) {
    const [, , lo, hi] = R.ITEMS.find((it) => it[0] === id);
    assert.deepEqual(R.limits(id), [lo, hi], id);
    assert.deepEqual(R.sliderRange(id, hi), [lo, hi], id);
  }
});

test("数値の直接入力: 全角や記号を受け付け、限界に丸める", () => {
  assert.equal(R.parseValue("exposure", "250"), 250);
  assert.equal(R.parseValue("exposure", "+１２０"), 120);
  assert.equal(R.parseValue("exposure", "−30"), -30);
  assert.equal(R.parseValue("exposure", "ー４０"), -40);
  assert.equal(R.parseValue("exposure", "9999"), 500);
  assert.equal(R.parseValue("lightness", "300"), 100);
  assert.equal(R.parseValue("hue", "-90°"), -90);
  assert.equal(R.parseValue("contrast", "12.6"), 13);
  for (const bad of ["", "  ", "abc", "1/2", "Infinity"]) assert.equal(R.parseValue("exposure", bad), null, bad);
});

test("色相・明度はシェーダー用の値に変換され、何もしない状態から外れる", () => {
  const u = R.uniforms({ ...R.defaults(), hue: 180, lightness: -50 });
  assert.equal(u.hue, 0.5);
  assert.equal(u.light, -0.5);
  assert.ok(!R.isNeutral({ ...R.defaults(), hue: 1 }));
  assert.ok(!R.isNeutral({ ...R.defaults(), lightness: -1 }));
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); console.log("ok  ", name); } catch (e) { failed++; console.log("FAIL", name, "\n    ", e.message); }
}
if (failed) { console.log(`${failed} 件失敗`); process.exit(1); }
console.log(`${tests.length} 件成功`);
