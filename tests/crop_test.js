"use strict";
// crop.js のテスト（Node で実行: node tests/crop_test.js）。画面は使わない。
const assert = require("assert");
const path = require("path");
const C = require(path.join(__dirname, "..", "shadowdepth", "static", "crop.js"));

const W = 1920, H = 1080;
const full = { x: 0, y: 0, w: W, h: H };
const near = (a, b) => Math.abs(a - b) < 1e-6;
const same = (rect, want) => assert.ok(["x", "y", "w", "h"].every((k) => near(rect[k], want[k])), JSON.stringify([rect, want]));
const inside = (r, w = W, h = H) => r.x >= -1e-6 && r.y >= -1e-6 && r.w > 0 && r.h > 0 && r.x + r.w <= w + 1e-6 && r.y + r.h <= h + 1e-6;

assert.strictEqual(C.parseRatio("free", W, H), 0);
assert.ok(near(C.parseRatio("orig", W, H), W / H));
assert.ok(near(C.parseRatio("4:5", W, H), 0.8));

// 比率を選ぶと、写真に入る一番大きい枠になる
same(C.fit(1, full, W, H), { x: 420, y: 0, w: 1080, h: 1080 });
same(C.fit(1, { x: 0, y: 0, w: 100, h: 100 }, W, H), { x: 0, y: 0, w: 1080, h: 1080 });

// 移動は大きさを変えず、端で止まる
same(C.move({ x: 100, y: 100, w: 500, h: 400 }, -900, 5000, W, H), { x: 0, y: 680, w: 500, h: 400 });

// ドラッグ: どの向きでも作れて、写真の外は端に寄せる
same(C.drag({ x: 100, y: 100 }, { x: 400, y: 300 }, 0, W, H), { x: 100, y: 100, w: 300, h: 200 });
same(C.drag({ x: 400, y: 300 }, { x: 100, y: 100 }, 0, W, H), { x: 100, y: 100, w: 300, h: 200 });
same(C.drag({ x: -200, y: -50 }, { x: 5000, y: 3000 }, 0, W, H), full);
same(C.drag({ x: 100, y: 100 }, { x: 400, y: 150 }, 1, W, H), { x: 100, y: 100, w: 300, h: 300 });
same(C.drag({ x: 100, y: 900 }, { x: 1900, y: 2000 }, 1, W, H), { x: 100, y: 900, w: 180, h: 180 });

// 写真の外だけを動いても、比率を固定した枠は潰れない
for (const ratio of [1, 16 / 9, 9 / 16]) {
  const r = C.drag({ x: -100, y: 500 }, { x: -300, y: 700 }, ratio, W, H);
  assert.ok(inside(r) && Math.min(r.w, r.h) >= C.MIN - 1e-6, JSON.stringify(r));
}

// 辺のドラッグ（自由）: 反対側は動かず、最小の大きさより小さくならない
const base = { x: 400, y: 300, w: 600, h: 400 };
same(C.resize(base, "e", { x: 1200, y: 0 }, 0, W, H), { x: 400, y: 300, w: 800, h: 400 });
same(C.resize(base, "w", { x: 5000, y: 0 }, 0, W, H), { x: 1000 - C.MIN, y: 300, w: C.MIN, h: 400 });
same(C.resize(base, "n", { x: 0, y: -100 }, 0, W, H), { x: 400, y: 0, w: 600, h: 700 });
// 角のドラッグ: 向かいの角を固定する
same(C.resize(base, "nw", { x: 300, y: 200 }, 0, W, H), { x: 300, y: 200, w: 700, h: 500 });
// 比率を固定した辺のドラッグ: もう一方は中心から広がる
same(C.resize({ x: 400, y: 300, w: 400, h: 400 }, "e", { x: 900, y: 0 }, 1, W, H), { x: 400, y: 250, w: 500, h: 500 });

// どんなドラッグでも、写真からはみ出さず、固定した比率が保たれる
let seed = 1;
const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
for (let i = 0; i < 4000; i++) {
  const w = i % 5 ? W : 40, h = i % 5 ? H : 30;
  const ratio = [0, 1, 4 / 5, 16 / 9, 9 / 16][i % 5 ? i % 4 + (i % 7 === 0) : i % 3];
  const start = ratio ? C.fit(ratio, { x: random() * w / 2, y: random() * h / 2, w: w / 3, h: h / 3 }, w, h)
    : { x: random() * w / 2, y: random() * h / 2, w: w / 3, h: h / 3 };
  const point = { x: (random() * 3 - 1) * w, y: (random() * 3 - 1) * h };
  const handle = ["n", "s", "e", "w", "ne", "nw", "se", "sw"][i % 8];
  for (const r of [C.resize(start, handle, point, ratio, w, h), C.drag(start, point, ratio, w, h)]) {
    assert.ok(inside(r, w, h), JSON.stringify({ i, handle, ratio, start, point, r }));
    if (ratio) assert.ok(Math.abs(r.w / r.h - ratio) < 1e-6, JSON.stringify({ i, handle, ratio, r }));
    const whole = C.round(r, w, h);
    assert.ok(inside(whole, w, h) && Object.values(whole).every(Number.isInteger), JSON.stringify({ i, r, whole }));
  }
}

assert.ok(C.isFull(C.round({ x: 0.2, y: 0, w: W - 0.3, h: H }, W, H), W, H));
assert.ok(!C.isFull(base, W, H));

console.log("ok");
