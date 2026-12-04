// Viewer extras: a crosshair on/off switch, the slice coordinate in the bottom-left
// corner of each slice, colour bars for the stat overlays, and the camera button, which
// saves the three slices and the colour bars (each with its map's path) as one PNG, and
// the same slices with no overlays as <name>_anat.png. Captures have a transparent
// background (the black around the brain is cleared), and their text is white with a
// dark outline so it reads on light and dark slides alike.
//
// The labels follow the input mode: MNI mm (x, y, z), or voxel indices (i, j, k) on the
// chosen reference grid, with the same 0/1 base as the form. Colour bars run from the
// threshold to the strongest value, labelled in T or p as each layer is thresholded, with
// one bar per shown sign. Every capture is the same size (three square tiles and a band
// for the colour bars) whatever the window size or slice layout, so images line up.
// `altCapture` lets another view (the 3D tab) supply the image instead; it gets
// drawBars so its capture carries the same colour bars.

import { tSf } from "./overlays.js";

const AXES = [  // NiiVue's axCorSag -> the world axis that slice is cut along
  { name: "Axial", axis: 2 },
  { name: "Coronal", axis: 1 },
  { name: "Sagittal", axis: 0 },
];
const TILE = 800;  // px per slice in a capture
const BAND = 200;  // px below the slices for colour bars and the maps' paths
const BARS_PER_ROW = 4;

function invertAffine(a) {
  // 4x4 affine inverse: invert the 3x3 part, then the translation.
  const [[a0, a1, a2], [b0, b1, b2], [c0, c1, c2]] = a;
  const det = a0 * (b1 * c2 - b2 * c1) - a1 * (b0 * c2 - b2 * c0) + a2 * (b0 * c1 - b1 * c0);
  const m = [
    [(b1 * c2 - b2 * c1) / det, (a2 * c1 - a1 * c2) / det, (a1 * b2 - a2 * b1) / det],
    [(b2 * c0 - b0 * c2) / det, (a0 * c2 - a2 * c0) / det, (a2 * b0 - a0 * b2) / det],
    [(b0 * c1 - b1 * c0) / det, (a1 * c0 - a0 * c1) / det, (a0 * b1 - a1 * b0) / det],
  ];
  const t = [a[0][3], a[1][3], a[2][3]];
  return m.map((row) => [...row, -(row[0] * t[0] + row[1] * t[1] + row[2] * t[2])]);
}

const num = (v) => String(+(+v).toFixed(1)).replace("-", "−");

/**
 * Label for one slice: "z = 24 mm" in mm mode; in voxel mode the index whose grid axis
 * runs along that slice's world axis, e.g. "k = 49" (grids may be flipped or permuted).
 */
export function sliceLabel(axCorSag, mm, { mode = "mm", grid = null, base = 1 } = {}) {
  const { axis } = AXES[axCorSag];
  if (mode !== "voxel" || !grid) return `${"xyz"[axis]} = ${num(mm[axis])} mm`;
  const col = [0, 1, 2].reduce((best, c) => (Math.abs(grid.affine[axis][c]) > Math.abs(grid.affine[axis][best]) ? c : best), 0);
  const inv = invertAffine(grid.affine);
  const v = inv[col][0] * mm[0] + inv[col][1] * mm[1] + inv[col][2] * mm[2] + inv[col][3];
  return `${"ijk"[col]} = ${Math.round(v) + base}`;
}

function fmtP(p) {
  return p < 0.001 ? p.toExponential(1) : p.toFixed(3);
}

/**
 * End labels of a colour bar: { unit, lo, hi }, lo at the threshold end. Entries are
 * { sign: "+"|"−", from, to, mode: "t"|"p", df }, with from/to as |T|. p is one-sided
 * and uncorrected, so the − bar shows the same p as the + bar for the same |T|.
 */
export function barEnds({ sign, from, to, mode, df }, minus = "−") {
  if (mode === "p" && df) return { unit: "p", lo: fmtP(tSf(from, df)), hi: fmtP(tSf(to, df)) };
  const s = sign === "−" ? minus : "";
  return { unit: "T", lo: s + from.toFixed(2), hi: s + to.toFixed(2) };
}

/** Clear the black background of RGBA pixels in place: black becomes transparent and the
 * dark rim where the brain fades into black becomes partly transparent, with its colour
 * restored (un-premultiplied), so no dark halo is left. Anything brighter than DARK in
 * any channel (the brain, overlays, text) is untouched. Exported for tests. */
const DARK = 24;
export function clearBlack(px) {
  for (let i = 0; i < px.length; i += 4) {
    const m = Math.max(px[i], px[i + 1], px[i + 2]);
    if (m >= DARK) continue;
    const a = m / DARK;
    px[i + 3] = Math.round(px[i + 3] * a);
    if (a) for (let c = 0; c < 3; c++) px[i + c] = Math.min(255, Math.round(px[i + c] / a));
  }
  return px;
}
function clearBlackIn(ctx, x, y, w, h) {
  const img = ctx.getImageData(x, y, w, h);
  clearBlack(img.data);
  ctx.putImageData(img, x, y);
}
// White text with a dark outline: readable on a transparent background.
function text(ctx, s, x, y) {
  ctx.save();
  ctx.lineJoin = "round"; ctx.strokeStyle = "rgba(0,0,0,0.8)";
  ctx.lineWidth = Math.max(2, parseFloat(ctx.font) * 0.16);
  ctx.strokeText(s, x, y);
  ctx.restore();
  ctx.fillText(s, x, y);
}

export function createViewerTools({ getNv, getCoords, getLegend, isQuiz, store, wrap, toggle, button, setHint, altCapture, barsHost, barHost }) {
  const nv = getNv();
  const box = document.createElement("div");
  box.className = "slice-labels";
  wrap.append(box);
  const bars = document.createElement("div");
  bars.className = "cbars lookup-only";
  if (barsHost) barsHost.append(bars); else wrap.after(bars);
  toggle.checked = store.get("crosshair", true);

  // Hook drawScene so labels and the crosshair setting follow every redraw (clicks,
  // resizes, layout changes). The quiz always needs the crosshair.
  // While capturing, the crosshair and the orientation letters (A, P, S, ...) are hidden.
  const draw = nv.drawScene.bind(nv);
  let capturing = false;
  nv.drawScene = () => {
    nv.opts.crosshairWidth = !capturing && (toggle.checked || isQuiz()) ? 1 : 0;
    nv.opts.isOrientationTextVisible = !capturing;
    const r = draw();
    labels();
    legend();
    return r;
  };
  toggle.addEventListener("change", () => { store.set("crosshair", toggle.checked); nv.drawScene(); });

  const mm = () => Array.from(nv.frac2mm(nv.scene.crosshairPos)).slice(0, 3);
  const slices = () => nv.screenSlices.filter((s) => s.axCorSag in AXES);

  function labels() {
    const c = nv.canvas, scale = c.width / (c.clientWidth || c.width);
    const opts = getCoords(), p = mm();
    const html = slices().map(({ axCorSag, leftTopWidthHeight: [l, t, , h] }) =>
      `<span style="left:${l / scale + 6}px;top:${(t + h) / scale - 6}px">${sliceLabel(axCorSag, p, opts)}</span>`).join("");
    if (box.innerHTML !== html) box.innerHTML = html;
  }

  // 256 RGB entries of a NiiVue colormap; sampled for CSS gradients and the capture.
  const lut = (name) => {
    const t = nv.colormap(name);
    return Array.from({ length: 256 }, (_, i) => [t[i * 4], t[i * 4 + 1], t[i * 4 + 2]]);
  };
  const gradient = (name, n = 12) => {
    const c = lut(name);
    return Array.from({ length: n }, (_, i) => `rgb(${c[Math.round(i * 255 / (n - 1))].join(",")})`).join(",");
  };

  // Colour bars with editable ends: min is the threshold, max the top of the colour
  // range (blank = the data's strongest value). The DOM is rebuilt only when the set of
  // bars changes, so typing in a box is never interrupted by the redraws it causes.
  // barHost(entry) may give a bar its own container (e.g. its row in a layer list);
  // the rest go in the shared one.
  let shown = new Map(), shape = "", els = new Map();
  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
  const id = (e) => e.key + e.sign;

  function legend() {
    const list = getLegend();
    shown = new Map(list.map((e) => [id(e), e]));
    const next = list.map((e) => id(e) + e.cmap).join("|");
    // Also rebuild when a host re-rendered and dropped its bars.
    if (next !== shape || [...els.values()].some((el) => !el.isConnected)) {
      shape = next;
      for (const el of els.values()) el.remove();
      els = new Map();
      for (const e of list) {
        const el = document.createElement("div");
        el.className = "cbar";
        el.dataset.id = id(e);
        el.innerHTML = `<span class="cbar-name">${esc(e.name)}</span>
          <span class="cbar-row"><b class="cbar-sign">${e.sign}</b><span class="cbar-unit"></span>
            <input type="number" step="any" data-end="from" aria-label="Colour bar minimum (threshold)">
            <i style="background:linear-gradient(to right,${gradient(e.cmap)})"></i>
            <input type="number" step="any" data-end="to" aria-label="Colour bar maximum">
            <button type="button" class="linkish" data-end="auto" title="Back to the data maximum">auto</button></span>`;
        el.addEventListener("input", (ev) => edit(ev, false));
        el.addEventListener("change", (ev) => edit(ev, true));
        el.addEventListener("click", (ev) => ev.target.dataset.end === "auto" && edit(ev, true));
        (barHost?.(e) || bars).append(el);
        els.set(id(e), el);
      }
    }
    for (const e of list) {
      const row = els.get(id(e));
      const { unit, lo, hi } = barEnds(e, "-");
      row.title = `${e.name} (${e.sign})${unit === "p" ? " · p one-sided, uncorrected" : ""}`;
      row.querySelector(".cbar-unit").textContent = unit;
      for (const [end, v] of [["from", lo], ["to", hi]]) {
        const input = row.querySelector(`input[data-end=${end}]`);
        if (input !== document.activeElement) input.value = v;
      }
      row.querySelector("[data-end=auto]").hidden = e.auto;
    }
  }

  const edit = (ev, commit) => {
    const end = ev.target.dataset.end, e = shown.get(ev.target.closest(".cbar")?.dataset.id);
    if (!e || !end) return;
    if (end === "auto") return commit && e.setTo(null);
    const raw = ev.target.value.trim();
    if (end === "to" && raw === "") return commit && e.setTo(null);
    const v = +raw;
    if (!raw || !isFinite(v) || v === 0) return;
    end === "from" ? e.setFrom(v) : e.setTo(v);
  };

  function drawBars(ctx, y0) {
    const list = getLegend();
    if (!list.length) return;
    const cols = Math.min(list.length, BARS_PER_ROW), rows = Math.ceil(list.length / BARS_PER_ROW);
    const cw = (TILE * 3) / cols, ch = BAND / rows, pad = cw * 0.06;
    const font = Math.round(Math.min(ch * 0.2, 28));
    ctx.font = `${font}px -apple-system, "Segoe UI", sans-serif`;
    list.forEach((e, n) => {
      const x = (n % cols) * cw + pad, y = y0 + Math.floor(n / cols) * ch, w = cw - 2 * pad;
      const { unit, lo, hi } = barEnds(e);
      let name = `${e.name} (${e.sign})`;
      while (name.length > 4 && ctx.measureText(name).width > w) name = name.slice(0, -2) + "…";
      ctx.fillStyle = "#fff"; ctx.textAlign = "left"; ctx.textBaseline = "top";
      text(ctx, name, x, y + ch * 0.08);
      const by = y + ch * 0.08 + font * 1.25, bh = ch * 0.2;
      lut(e.cmap).forEach((c, i) => {
        ctx.fillStyle = `rgb(${c.join(",")})`;
        ctx.fillRect(x + (w * i) / 256, by, w / 256 + 1, bh);
      });
      ctx.fillStyle = "#fff";
      text(ctx, `${unit} ${lo}`, x, by + bh + font * 0.25);
      ctx.textAlign = "right";
      text(ctx, hi, x + w, by + bh + font * 0.25);
      if (e.path) {  // where the map came from; long paths keep their end (the file name)
        ctx.textAlign = "left"; ctx.fillStyle = "#bbb";
        ctx.font = `${Math.round(font * 0.72)}px -apple-system, "Segoe UI", sans-serif`;
        let path = e.path;
        while (path.length > 4 && ctx.measureText(path).width > w) path = "…" + path.slice(2);
        text(ctx, path, x, by + bh + font * 1.45);
        ctx.font = `${font}px -apple-system, "Segoe UI", sans-serif`;
      }
    });
    ctx.textAlign = "left";
  }

  // The canvas is WebGL without preserveDrawingBuffer, so copy it right after a redraw,
  // in the same task, before the browser clears it.
  function capture({ bars = true } = {}) {
    capturing = true;
    nv.drawScene();
    const src = nv.canvas, out = document.createElement("canvas");
    out.width = TILE * 3; out.height = TILE + BAND;
    const ctx = out.getContext("2d");
    const opts = getCoords(), p = mm();
    ctx.font = `${Math.round(TILE * 0.035)}px -apple-system, "Segoe UI", sans-serif`;
    ctx.fillStyle = "#fff"; ctx.textBaseline = "bottom";
    for (const { axCorSag, leftTopWidthHeight: [l, t, w, h] } of slices()) {
      const k = Math.min(TILE / w, TILE / h), x0 = axCorSag * TILE;
      ctx.drawImage(src, l, t, w, h, x0 + (TILE - w * k) / 2, (TILE - h * k) / 2, w * k, h * k);
    }
    capturing = false;
    nv.drawScene();
    clearBlackIn(ctx, 0, 0, out.width, TILE);  // before any text, which must stay opaque
    for (const { axCorSag } of slices()) text(ctx, sliceLabel(axCorSag, p, opts), axCorSag * TILE + TILE * 0.03, TILE * 0.97);
    if (bars) drawBars(ctx, TILE);
    return new Promise((resolve) => out.toBlob(resolve, "image/png"));
  }

  // The same slices with only the template brain: every overlay hidden for one draw.
  function captureAnat() {
    const layers = nv.volumes.slice(1).map((v) => [v, v.opacity]);
    for (const [v] of layers) v.opacity = 0;
    nv.updateGLVolume();
    const image = capture({ bars: false });
    for (const [v, o] of layers) v.opacity = o;
    nv.updateGLVolume();
    return image;
  }
  const post = (image, query = "") =>
    fetch("/api/screenshot" + query, { method: "POST", headers: { "Content-Type": "image/png" }, body: image })
      .then(async (r) => ({ ok: r.ok, d: await r.json() }));

  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const alt = await altCapture?.(drawBars, clearBlackIn);  // the 3D tab: one image, no anatomy twin
      const anat = alt ? null : captureAnat();   // drawn now, before anything else redraws
      const { ok, d } = await post(alt || (await capture()));
      if (!ok) return setHint(`Could not save: ${d.detail}`);
      const twin = anat && (await post(await anat, "?pair=" + encodeURIComponent(d.stem)));
      setHint(`Saved ${d.file}${twin?.ok ? ` and ${twin.d.file}` : ""} in ${d.folder} (opened in your file manager)`);
    } catch (e) {
      setHint(`Could not save: ${e.message}`);
    } finally {
      button.disabled = false;
    }
  });

  nv.drawScene();
  return { capture, labels, legend, drawBars, refreshLegend: () => { shape = ""; legend(); } };
}
