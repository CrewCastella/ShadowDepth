"use strict";
// ShadowDepth のレタッチ。
//   - スライダーの定義と、シェーダーに渡す値への変換
//   - 深度の位置（ピントより手前か奥か）の計算
//   - 自動レタッチ（写真を解析して、スライダーの値を決める）
// 実際の描画は index.html の WebGL（pass2）で行う。ここは画面に依存しないので Node でもテストできる。
const Retouch = (() => {
  const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  const smoothstep = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };

  // [id, 表示名, 最小, 最大, 初期値, 説明]
  const GROUPS = [
    { id: "depth", title: "奥行きレタッチ", items: [
      ["bgStart", "背景の境界", 0, 80, 25, "ピントの位置からどれだけ奥を「背景」とみなすか。小さいほど手前まで背景になります（明るさ・鮮やかさ・色味の対象）"],
      ["bgBright", "背景の明るさ", -100, 100, 0, "背景だけ明るく／暗くします"],
      ["bgSat", "背景の彩度", -100, 100, 0, "背景だけ鮮やかに／くすませます"],
      ["bgTemp", "背景の色味", -100, 100, 0, "背景だけ寒色（−）／暖色（＋）に寄せます"],
      ["shade", "奥の影づけ", 0, 100, 0, "奥にいくほど暗くして、奥行きを強めます"],
      ["haze", "奥のかすみ", 0, 100, 0, "奥にいくほど霞ませて、空気感を出します"],
      ["split", "手前暖色／奥寒色", 0, 100, 0, "手前を暖かく、奥を冷たい色にして距離感を出します"],
    ] },
    { id: "tone", title: "トーンカーブ", items: [
      ["curveDark", "暗部", -100, 100, 0, "暗い部分の階調を上下します"],
      ["curveMid", "中間調", -100, 100, 0, "中間の明るさを上下します"],
      ["curveLight", "明部", -100, 100, 0, "明るい部分の階調を上下します"],
    ] },
    { id: "color", title: "色相・彩度・明度", items: [
      ["hue", "色相", -180, 180, 0, "色味を色の輪に沿って回します（度）。±180 で反対の色になります"],
      ["saturation", "彩度", -100, 100, 0, "色の鮮やかさ。−100 で白黒になります"],
      ["lightness", "明度", -100, 100, 0, "＋で白に、−で黒に近づけます（±100 で真っ白／真っ黒）"],
    ] },
    { id: "basic", title: "基本調整", items: [
      ["exposure", "明るさ", -100, 100, 0, "全体の明るさ（±100 で約 ±1.5 段）"],
      ["contrast", "コントラスト", -100, 100, 0, ""],
      ["temp", "色温度", -100, 100, 0, "寒色（−）／暖色（＋）"],
      ["highlights", "ハイライト", -100, 100, 0, "明るい部分だけ暗く（−）／明るく（＋）"],
      ["shadows", "シャドウ", -100, 100, 0, "暗い部分だけ明るく（＋）／暗く（−）"],
      ["vignette", "周辺減光", 0, 100, 0, "四隅を暗くします"],
    ] },
  ];
  const ITEMS = GROUPS.flatMap((g) => g.items);
  const defaults = () => Object.fromEntries(ITEMS.map((it) => [it[0], it[4]]));
  // 拡張レンジ: つまみが端（±100）に着くと、スライダーの幅が ±WIDE に広がる。
  const WIDE = 500;
  const NOT_WIDENED = new Set(["bgStart", "hue", "lightness"]);  // 範囲の外に意味が無い項目
  const itemOf = (id) => ITEMS.find((it) => it[0] === id);
  // そのスライダーで入力できる限界 [最小, 最大]
  function limits(id) {
    const [, , lo, hi] = itemOf(id);
    if (NOT_WIDENED.has(id)) return [lo, hi];
    // 彩度は −100 で白黒になるので、それより下は無い（背景の彩度は、全体の彩度を打ち消せるので広げる）
    return [lo < 0 && id !== "saturation" ? -WIDE : lo, WIDE];
  }
  // 今の値で表示するスライダーの幅 [最小, 最大]
  function sliderRange(id, value) {
    const [, , lo, hi] = itemOf(id), [min, max] = limits(id);
    const wide = (max > hi && value >= hi) || (min < lo && value <= lo);
    return wide ? [min, max] : [lo, hi];
  }
  // 数値の直接入力。全角や「−」も受け付ける。数でなければ null
  function parseValue(id, text) {
    const s = String(text).normalize("NFKC").replace(/[−ー―‐]/g, "-").replace(/[\s°+]/g, "");
    const n = Number(s);
    if (s === "" || !Number.isFinite(n)) return null;
    const [min, max] = limits(id);
    return clamp(Math.round(n), min, max);
  }

  const PRESETS = [
    { name: "やわらか", values: { contrast: -14, saturation: -8, curveDark: 35, curveLight: -18, temp: 8 } },
    { name: "鮮やか", values: { contrast: 16, saturation: 22, curveDark: -18, curveLight: 18 } },
    { name: "シネマ", values: { contrast: 12, saturation: -18, temp: -10, curveDark: 20, curveLight: -15, vignette: 18 } },
    { name: "モノクロ", values: { saturation: -100, contrast: 18, curveDark: -12, curveLight: 12 } },
  ];
  const applyPreset = (values, preset) => ({ ...defaults(), bgStart: values.bgStart, ...preset.values });

  // 「背景の境界」以外がすべて初期値（0）なら、レタッチは何もしない（描画も飛ばす）
  const isNeutral = (v) => ITEMS.every(([id,,,, def]) => id === "bgStart" || v[id] === def);

  // 深度の位置 z: ピントの位置が 0、いちばん奥が +1、いちばん手前が -1（逆深度の差を、範囲 lo..hi に合わせた比）。
  // index.html の GLSL（zpos）と同じ式。
  const EV_PER_UNIT = 0.015;
  function depthPos(inv, focus, lo, hi) {
    const floor = Math.max(0.1 * (hi - lo), 1e-4);
    return inv <= focus
      ? clamp((focus - inv) / Math.max(focus - lo, floor), 0, 1)
      : -clamp((inv - focus) / Math.max(hi - focus, floor), 0, 1);
  }
  // 背景の度合い（0..1）。GLSL でも同じ式
  const bgMask = (z, start) => smoothstep(start, start + 0.25, z);

  // スライダーの値（-100..100 など）→ シェーダーに渡す値
  function uniforms(v) {
    return {
      ev: v.exposure * EV_PER_UNIT, bgEv: v.bgBright * EV_PER_UNIT,
      contrast: v.contrast / 100, sat: v.saturation / 100, bgSat: v.bgSat / 100,
      temp: v.temp / 100, bgTemp: v.bgTemp / 100, split: v.split / 100,
      hl: v.highlights / 100, sh: v.shadows / 100, vig: v.vignette / 100,
      shade: v.shade / 100, haze: v.haze / 100, bgStart: v.bgStart / 100,
      hue: v.hue / 360, light: v.lightness / 100,  // hue は色の輪の何周分か
      curveDark: v.curveDark / 100, curveMid: v.curveMid / 100, curveLight: v.curveLight / 100,
    };
  }

  // ---------- 解析 ----------
  // 画像を縮小した RGBA（0..255）を作る。canvas 版（ブラウザ）と配列版（テスト）で共通の入り口
  function lumaOf(r, g, b) { return 0.2126 * r + 0.7152 * g + 0.0722 * b; }

  // 霞の色の明るさ。暗い写真では霞も暗くする（真っ暗な夜景が白く煙らないように）
  function hazeTone(rgba) {
    let sum = 0, n = rgba.length / 4;
    for (let i = 0; i < rgba.length; i += 4) sum += lumaOf(rgba[i], rgba[i + 1], rgba[i + 2]) / 255;
    return clamp((sum / n) * 1.6, 0.25, 1);
  }

  const round = (x) => Math.round(x);
  const sign = (n) => (n > 0 ? "+" : "") + n;

  // sample: { rgba: Uint8ClampedArray, z: Float32Array(各画素の深度位置) }。
  // 戻り値: { values: 全スライダーの値, notes: 何をなぜ変えたかの説明（日本語） }
  function suggest(sample, bgStart = 25) {
    const { rgba, z } = sample;
    const n = z.length;
    const v = defaults();
    v.bgStart = bgStart;
    const notes = [];
    const set = (id, value, why) => {
      value = round(value);
      if (value === 0) return;
      v[id] = value;
      notes.push(`${ITEMS.find((it) => it[0] === id)[1]} ${sign(value)}（${why}）`);
    };

    const hist = new Float64Array(64);  // 全体の明るさの分布
    let sW = 0, sY = 0, sS = 0, bW = 0, bY = 0, bS = 0;  // 被写体側 / 背景側の重み・明るさ・鮮やかさ
    let clip = 0, crush = 0, farW = 0, castN = 0, castSum = 0, ySum = 0;
    for (let i = 0; i < n; i++) {
      const r = rgba[i * 4] / 255, g = rgba[i * 4 + 1] / 255, b = rgba[i * 4 + 2] / 255;
      const y = lumaOf(r, g, b), mx = Math.max(r, g, b), mn = Math.min(r, g, b);
      const s = mx > 0 ? (mx - mn) / mx : 0;
      const bg = bgMask(z[i], bgStart / 100);
      hist[Math.min(63, (y * 64) | 0)]++;
      ySum += y;
      sW += 1 - bg; sY += y * (1 - bg); sS += s * (1 - bg);
      bW += bg; bY += y * bg; bS += s * bg;
      if (y > 0.96) clip++;
      if (y < 0.06) crush++;
      if (z[i] > 0.6) farW++;
      if (s < 0.18 && y > 0.25 && y < 0.85) { castN++; castSum += r - b; }
    }
    const pct = (p) => { let acc = 0; for (let k = 0; k < 64; k++) { acc += hist[k]; if (acc >= p * n) return (k + 0.5) / 64; } return 1; };
    const subjectFrac = sW / n, bgFrac = bW / n;
    const subjY = subjectFrac > 0.05 ? sY / sW : ySum / n;
    const subjS = subjectFrac > 0.05 ? sS / sW : 0.4;

    // 明るさ: 被写体の明るさを、見やすい中間（0.46）へ寄せる。やり過ぎないよう半分だけ寄せ、
    // ほぼ適正（0.5 段以内）なら触らない
    if (subjY > 0.02) {
      const full = 2.2 * Math.log2(0.46 / subjY);  // 完全に合わせるのに要る段数
      if (Math.abs(full) > 0.5) {
        const ev = clamp(full * 0.5, -0.5, 0.6);  // 暗い雰囲気の写真を明るくし過ぎないよう上げ幅は控えめに
        set("exposure", ev / EV_PER_UNIT, ev > 0 ? "被写体が暗めなので" : "被写体が明るめなので");
      }
    }
    const span = pct(0.99) - pct(0.01);
    // ほぼ一色の写真（差が 0.2 未満）は、コントラストを上げても意味が無いので触らない
    if (span >= 0.2 && span < 0.8) set("contrast", clamp((0.8 - span) * 80, 0, 35), "全体が眠たい（明暗の差が小さい）ので");
    const clipFrac = clip / n, crushFrac = crush / n;
    if (clipFrac > 0.02) set("highlights", -clamp(clipFrac * 600, 0, 40), "白飛びしかけた所があるので");
    if (crushFrac > 0.1) set("shadows", clamp((crushFrac - 0.1) * 150 + 10, 10, 35), "黒つぶれしかけた所があるので");
    if (subjS < 0.3) set("saturation", clamp((0.3 - subjS) / 0.3 * 50, 0, 30), "被写体の色が淡いので");
    else if (subjS > 0.6) set("saturation", -clamp((subjS - 0.6) * 100, 0, 20), "被写体の色が濃すぎるので");
    if (castN > 0.03 * n) {
      const cast = castSum / castN;  // + なら暖色寄り
      if (Math.abs(cast) > 0.04) set("temp", -clamp(cast * 150, -15, 15), cast > 0 ? "白っぽい所が暖色寄りなので" : "白っぽい所が寒色寄りなので");
    }

    // 奥行き: 背景がある程度（15%以上）写っていて、被写体側も残っているときだけ
    if (bgFrac > 0.15 && subjectFrac > 0.1) {
      const bgYm = bY / bW, bgSm = bS / bW;
      const d = bgYm - subjY;
      if (d > 0.08) set("bgBright", -clamp(d * 120, 0, 35), "背景が被写体より明るいので");
      else if (d < -0.35) set("bgBright", clamp((-d - 0.35) * 100, 0, 15), "背景がとても暗いので");
      if (bgSm > subjS + 0.05) set("bgSat", -clamp((bgSm - subjS) * 80, 0, 30), "背景の色が被写体より濃いので");
      set("shade", bgFrac > 0.4 ? 20 : 12, "奥行きを強めるため");
      if (bgFrac > 0.3 && farW / n > 0.15) set("haze", 8, "遠景があるので空気感を足す");
      set("split", 15, "手前と奥で色に差をつけるため");
    }
    set("vignette", ySum / n > 0.25 ? 15 : 8, "視線を中央に集めるため");
    return { values: v, notes };
  }

  return { GROUPS, ITEMS, PRESETS, limits, sliderRange, parseValue, defaults, applyPreset, isNeutral, depthPos, bgMask, uniforms, hazeTone, suggest, EV_PER_UNIT };
})();
if (typeof module !== "undefined") module.exports = Retouch;
