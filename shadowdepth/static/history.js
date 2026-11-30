"use strict";
// ShadowDepth の編集の履歴（元に戻す・やり直す）。
// 1 件は { label: 操作名, key: まとめる目印, state: 操作した直後の状態, sig: 状態を比べる文字列 }。
// 状態の中身は index.html が作る。ここは画面に依存しないので Node でもテストできる。
const EditHistory = (() => {
  const LIMIT = 100;       // 「開いたとき」を含めて、覚えておく件数
  const MERGE_MS = 1000;   // 同じスライダーを続けて動かしたら、1 件にまとめる時間

  const create = (first) => ({ entries: [first], pos: 0 });
  const current = (h) => h.entries[h.pos];

  // 状態が変わっていれば記録する。戻した状態から操作すると、その先（やり直し）は消える
  function record(h, entry, now, limit = LIMIT) {
    const last = current(h);
    if (entry.sig === last.sig) return false;
    entry.time = now;
    const merge = !!entry.key && h.pos > 0 && h.pos === h.entries.length - 1
      && last.key === entry.key && now - last.time < MERGE_MS;
    h.entries.length = h.pos + 1;
    if (merge) {
      h.entries.pop(); h.pos--;
      if (entry.sig === current(h).sig) return true;  // まとめた結果、元の値に戻った
    }
    h.entries.push(entry); h.pos++;
    while (h.entries.length > limit) { h.entries.shift(); h.pos--; }
    return true;
  }

  // index 番目に移る。移った先の操作には、次の操作をまとめない
  function go(h, index) {
    h.pos = Math.min(h.entries.length - 1, Math.max(0, index));
    current(h).key = null;
    return current(h);
  }

  // 件数も位置も変えずに、今の状態だけを置き換える（操作ではない変化を取り込む）
  function rebase(h, state, sig) {
    Object.assign(current(h), { state, sig, key: null });
  }

  return { LIMIT, MERGE_MS, create, current, record, go, rebase };
})();
if (typeof module !== "undefined") module.exports = EditHistory;
