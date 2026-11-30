// history.js のテスト（Node で実行: node tests/history_test.js）。画面は使わない。
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const H = require(path.join(__dirname, "..", "shadowdepth", "static", "history.js"));

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

const entry = (value, key = null) => ({ label: `v${value}`, key, state: value, sig: String(value) });
const states = (h) => h.entries.map((e) => e.state);

test("変わった状態だけを記録する", () => {
  const h = H.create(entry(0));
  assert.equal(H.record(h, entry(0), 0), false);
  assert.equal(H.record(h, entry(1), 0), true);
  assert.deepEqual(states(h), [0, 1]);
  assert.equal(h.pos, 1);
});

test("戻して、やり直す。端より先には動かない", () => {
  const h = H.create(entry(0));
  H.record(h, entry(1), 0); H.record(h, entry(2), 5000);
  assert.equal(H.go(h, h.pos - 1).state, 1);
  assert.equal(H.go(h, h.pos + 1).state, 2);
  assert.equal(H.go(h, 99).state, 2);
  assert.equal(H.go(h, -5).state, 0);
});

test("戻してから操作すると、やり直しの先は消える", () => {
  const h = H.create(entry(0));
  H.record(h, entry(1), 0); H.record(h, entry(2), 5000);
  H.go(h, 0);
  H.record(h, entry(3), 10000);
  assert.deepEqual(states(h), [0, 3]);
});

test("同じスライダーを続けて動かすと 1 件にまとまる。時間が空けば別になる", () => {
  const h = H.create(entry(0));
  H.record(h, entry(1, "a"), 0);
  H.record(h, entry(2, "a"), 500);
  H.record(h, entry(3, "a"), 900);
  assert.deepEqual(states(h), [0, 3]);
  H.record(h, entry(4, "a"), 900 + H.MERGE_MS);
  H.record(h, entry(5, "b"), 1000 + H.MERGE_MS);
  assert.deepEqual(states(h), [0, 3, 4, 5]);
});

test("まとめた結果が元の値なら、その件は残さない", () => {
  const h = H.create(entry(0));
  H.record(h, entry(1, "a"), 0);
  H.record(h, entry(0, "a"), 100);
  assert.deepEqual(states(h), [0]);
  assert.equal(h.pos, 0);
});

test("最初の状態には、次の操作をまとめない", () => {
  const h = H.create(entry(0, "a"));
  h.entries[0].time = 0;
  H.record(h, entry(1, "a"), 10);
  assert.deepEqual(states(h), [0, 1]);
});

test("戻った先には、次の操作をまとめない", () => {
  const h = H.create(entry(0));
  H.record(h, entry(1, "a"), 0); H.record(h, entry(2, "b"), 10);
  H.go(h, 1);
  H.record(h, entry(3, "a"), 20);
  assert.deepEqual(states(h), [0, 1, 3]);
});

test("上限を超えたら古いものから忘れる", () => {
  const h = H.create(entry(0));
  for (let i = 1; i <= H.LIMIT + 20; i++) H.record(h, entry(i), i * 5000);
  assert.equal(h.entries.length, H.LIMIT);
  assert.equal(h.pos, H.LIMIT - 1);
  assert.equal(H.current(h).state, H.LIMIT + 20);
  assert.equal(h.entries[0].state, 21);
});

test("rebase は件数を変えずに今の状態を置き換える", () => {
  const h = H.create(entry(0));
  H.record(h, entry(1, "a"), 0);
  H.rebase(h, 9, "9");
  assert.deepEqual(states(h), [0, 9]);
  assert.equal(H.current(h).label, "v1");
  assert.equal(H.record(h, entry(9), 100), false);
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); console.log("ok  ", name); } catch (e) { failed++; console.log("FAIL", name, "\n    ", e.message); }
}
if (failed) { console.log(`${failed} 件失敗`); process.exit(1); }
console.log(`${tests.length} 件成功`);
