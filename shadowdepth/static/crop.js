"use strict";
// トリミングの枠の計算。範囲は写真の画素で {x, y, w, h}。ratio は「幅 ÷ 高さ」で、0 は自由。
// どの関数も、写真（W × H）からはみ出さない範囲を返す。画面に依存しないので Node でもテストできる。
const Crop = (() => {
  const MIN = 16;  // これより小さい枠は作らない
  const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  const minW = (W) => Math.min(MIN, W);
  const minH = (H) => Math.min(MIN, H);

  // 比率を固定したときの幅。limit 以下にするが、両辺が MIN 以上になる幅は確保する（写真には必ず収める）
  const ratioWidth = (w, limit, ratio, W, H) => {
    const lo = Math.max(MIN, MIN * ratio);
    return Math.min(clamp(w, lo, Math.max(lo, limit)), W, H * ratio);
  };

  // "free" / "orig" / "16:9" を ratio にする
  function parseRatio(text, W, H) {
    if (text === "orig") return W / H;
    const [a, b] = String(text).split(":").map(Number);
    return a > 0 && b > 0 ? a / b : 0;
  }

  // 指定の比率で写真に入る一番大きい枠を、rect の中心にできるだけ合わせて置く
  function fit(ratio, rect, W, H) {
    const w = Math.min(W, H * ratio), h = w / ratio;
    return { x: clamp(rect.x + rect.w / 2 - w / 2, 0, W - w), y: clamp(rect.y + rect.h / 2 - h / 2, 0, H - h), w, h };
  }

  // 大きさを変えずに動かす
  function move(rect, dx, dy, W, H) {
    return { x: clamp(rect.x + dx, 0, W - rect.w), y: clamp(rect.y + dy, 0, H - rect.h), w: rect.w, h: rect.h };
  }

  // anchor を固定した角にして、point までドラッグした枠
  function drag(anchor, point, ratio, W, H) {
    const ax = clamp(anchor.x, 0, W), ay = clamp(anchor.y, 0, H);
    const right = point.x >= ax, down = point.y >= ay;
    const roomW = right ? W - ax : ax, roomH = down ? H - ay : ay;
    let w = Math.min(Math.abs(point.x - ax), roomW), h = Math.min(Math.abs(point.y - ay), roomH);
    if (ratio) {
      w = ratioWidth(Math.max(w, h * ratio), Math.min(roomW, roomH * ratio), ratio, W, H);
      h = w / ratio;
    } else {
      w = Math.max(w, minW(W));
      h = Math.max(h, minH(H));
    }
    return { x: clamp(right ? ax : ax - w, 0, W - w), y: clamp(down ? ay : ay - h, 0, H - h), w, h };
  }

  // 辺（n s e w）や角（ne nw se sw）をドラッグして大きさを変える。反対側は動かさない
  function resize(rect, handle, point, ratio, W, H) {
    const x1 = rect.x + rect.w, y1 = rect.y + rect.h;
    const west = handle.includes("w"), east = handle.includes("e");
    const north = handle.includes("n"), south = handle.includes("s");
    if ((west || east) && (north || south)) {
      // 角は、向かいの角を固定したドラッグと同じ（向かいを越えたら反対向きに開く）
      return drag({ x: west ? x1 : rect.x, y: north ? y1 : rect.y }, point, ratio, W, H);
    }
    if (!ratio) {
      let left = rect.x, top = rect.y, right = x1, bottom = y1;
      if (west) left = clamp(point.x, 0, Math.max(0, right - minW(W)));
      if (east) right = clamp(point.x, Math.min(W, left + minW(W)), W);
      if (north) top = clamp(point.y, 0, Math.max(0, bottom - minH(H)));
      if (south) bottom = clamp(point.y, Math.min(H, top + minH(H)), H);
      return { x: left, y: top, w: right - left, h: bottom - top };
    }
    // 比率を固定して辺を動かすときは、もう一方の向きを中心から両側に広げる
    const cx = rect.x + rect.w / 2, cy = rect.y + rect.h / 2;
    if (west || east) {
      const roomW = west ? x1 : W - rect.x;
      const w = ratioWidth(west ? x1 - point.x : point.x - rect.x, Math.min(roomW, 2 * Math.min(cy, H - cy) * ratio), ratio, W, H);
      const h = w / ratio;
      return { x: clamp(west ? x1 - w : rect.x, 0, W - w), y: clamp(cy - h / 2, 0, H - h), w, h };
    }
    const roomH = north ? y1 : H - rect.y;
    const wanted = (north ? y1 - point.y : point.y - rect.y) * ratio;
    const w = ratioWidth(wanted, Math.min(roomH * ratio, 2 * Math.min(cx, W - cx)), ratio, W, H);
    const h = w / ratio;
    return { x: clamp(cx - w / 2, 0, W - w), y: clamp(north ? y1 - h : rect.y, 0, H - h), w, h };
  }

  // 画素の整数にする
  function round(rect, W, H) {
    const w = clamp(Math.round(rect.w), 1, W), h = clamp(Math.round(rect.h), 1, H);
    return { x: clamp(Math.round(rect.x), 0, W - w), y: clamp(Math.round(rect.y), 0, H - h), w, h };
  }

  const isFull = (rect, W, H) => rect.x === 0 && rect.y === 0 && rect.w === W && rect.h === H;

  return { MIN, parseRatio, fit, move, drag, resize, round, isFull };
})();
if (typeof module !== "undefined") module.exports = Crop;
