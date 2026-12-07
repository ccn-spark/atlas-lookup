// Local overlays: NIfTI stat maps picked from this computer and drawn over the template.
//
// Files are read by the browser (file picker or drag and drop) and handed straight to
// NiiVue; nothing is uploaded to the server or stored, so this works for maps outside
// the results folder without opening another way into the filesystem.
//
// Each layer has its own threshold (as T, or as a p converted to T with the df from
// the header), sign, colormaps and opacity. Voxels below threshold are transparent.
// Every control applies on input, so dragging a slider updates the slices live.
// The list is drawn front to back: the top layer is painted last, over the others.
//
// p values are uncorrected and one-sided (in the direction of each sign), as in the
// rest of the app.

// Colormaps offered for each sign, defaults first. NiiVue has "hot" but no "cold", so
// addColdColormap() registers one: hot with red and blue swapped (black, blue, cyan, white).
export const POS_MAPS = ["hot", "warm", "red", "redyell", "green", "blue", "violet", "plasma", "viridis", "inferno", "magma", "actc"];
export const NEG_MAPS = ["cold", "winter", "cool", "blue", "blue2cyan", "electric_blue", "green", "violet", "viridis"];
export const [DEFAULT_CMAP, DEFAULT_CMAP_NEG] = [POS_MAPS[0], NEG_MAPS[0]];
const COLD = { R: [0, 0, 0, 255], G: [0, 0, 255, 255], B: [3, 255, 255, 255], A: [0, 48, 96, 128], I: [0, 95, 191, 255] };

/** Register "cold" (NiiVue keeps colormaps globally, so once covers every viewer). */
export function addColdColormap(nv) {
  if (!nv.colormaps().includes("cold")) nv.addColormap("cold", COLD);
}
const P_SLIDER = { min: -8, max: -1 };  // log10 p range of the slider in p mode

// --- t distribution (pure, exported for tests) --------------------------------------

function lnGamma(x) {
  // Lanczos approximation (g = 7, n = 9); accurate to ~1e-15 for x > 0.
  const c = [0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313,
    -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];
  if (x < 0.5) return Math.log(Math.PI / Math.sin(Math.PI * x)) - lnGamma(1 - x);
  x -= 1;
  let a = c[0];
  const t = x + 7.5;
  for (let i = 1; i < 9; i++) a += c[i] / (x + i);
  return 0.5 * Math.log(2 * Math.PI) + (x + 0.5) * Math.log(t) - t + Math.log(a);
}

function betaCF(a, b, x) {
  // Continued fraction for the incomplete beta (modified Lentz).
  const tiny = 1e-300;
  let c = 1, d = 1 - (a + b) * x / (a + 1);
  if (Math.abs(d) < tiny) d = tiny;
  d = 1 / d;
  let h = d;
  for (let m = 1; m <= 300; m++) {
    const m2 = 2 * m;
    let aa = m * (b - m) * x / ((a + m2 - 1) * (a + m2));
    d = 1 + aa * d; if (Math.abs(d) < tiny) d = tiny;
    c = 1 + aa / c; if (Math.abs(c) < tiny) c = tiny;
    d = 1 / d; h *= d * c;
    aa = -(a + m) * (a + b + m) * x / ((a + m2) * (a + m2 + 1));
    d = 1 + aa * d; if (Math.abs(d) < tiny) d = tiny;
    c = 1 + aa / c; if (Math.abs(c) < tiny) c = tiny;
    d = 1 / d;
    const del = d * c;
    h *= del;
    if (Math.abs(del - 1) < 1e-15) break;
  }
  return h;
}

// Regularized incomplete beta I_x(a, b).
function incBeta(x, a, b) {
  if (x <= 0) return 0;
  if (x >= 1) return 1;
  const front = Math.exp(lnGamma(a + b) - lnGamma(a) - lnGamma(b) + a * Math.log(x) + b * Math.log(1 - x));
  return x < (a + 1) / (a + b + 2) ? front * betaCF(a, b, x) / a : 1 - front * betaCF(b, a, 1 - x) / b;
}

/** P(T >= t) for Student's t with df degrees of freedom. */
export function tSf(t, df) {
  const tail = 0.5 * incBeta(df / (df + t * t), df / 2, 0.5);
  return t >= 0 ? tail : 1 - tail;
}

/** The t with P(T >= t) = p, for 0 < p < 0.5 (bisection; tSf is monotone). */
export function tFromP(p, df) {
  if (!(p > 0 && p < 0.5) || !(df > 0)) return NaN;
  let lo = 0, hi = 1;
  while (tSf(hi, df) > p && hi < 1e6) { lo = hi; hi *= 2; }
  for (let i = 0; i < 200 && hi - lo > 1e-9 * hi; i++) {
    const mid = (lo + hi) / 2;
    if (tSf(mid, df) > p) lo = mid; else hi = mid;
  }
  return (lo + hi) / 2;
}

/** df of a T map: SPM's "SPM{T_[df]}" description, else the NIfTI t-test intent. */
export function dfFromHeader(hdr) {
  const m = /SPM\{T_\[([\d.]+)\]\}/.exec(hdr?.description || "");
  if (m && +m[1] > 0) return +m[1];
  if (hdr?.intent_code === 3 && hdr.intent_p1 > 0) return hdr.intent_p1;  // NIFTI_INTENT_TTEST
  return null;
}

/**
 * Set NaN voxels to 0, in place. SPM writes NaN outside its analysis mask, and NiiVue
 * paints NaN with the top of the colour map, so the whole box around the brain would
 * show up in full colour. Returns how many voxels changed.
 */
export function zeroNaN(vol) {
  const img = vol?.img;
  if (!(img instanceof Float32Array || img instanceof Float64Array)) return 0;
  let n = 0;
  for (let i = 0; i < img.length; i++) if (img[i] !== img[i]) { img[i] = 0; n++; }
  return n;
}

// The 18 neighbours SPM uses for clusters: faces and edges, not corners.
const N18 = [];
for (let dz = -1; dz <= 1; dz++) for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
  const n = Math.abs(dx) + Math.abs(dy) + Math.abs(dz);
  if (n === 1 || n === 2) N18.push([dx, dy, dz]);
}

/** Blank (in place) the voxels of clusters smaller than k voxels, so the slices show only
 * the clusters the cluster table lists. Clusters are |T| >= threshold per sign with
 * 18-connectivity, as on the server (results._clusters). Returns how many voxels were
 * blanked. Exported for tests. */
export function dropSmallClusters(img, dims, threshold, sign, k, slope = 1, inter = 0) {
  if (!img || !(k > 1)) return 0;
  const [nx, ny, nz] = dims, n = nx * ny * nz, zero = slope ? -inter / slope : 0;
  const src = img.slice(), seen = new Uint8Array(n), queue = new Int32Array(n);
  let blanked = 0;
  // The two signs never share a voxel (threshold > 0), so one `seen` serves both.
  for (const s of sign === "both" ? [1, -1] : [sign === "neg" ? -1 : 1]) {
    const inside = (i) => s * (src[i] * slope + inter) >= threshold;
    for (let start = 0; start < n; start++) {
      if (seen[start] || !inside(start)) continue;
      let head = 0, tail = 0;
      queue[tail++] = start; seen[start] = 1;
      while (head < tail) {
        const i = queue[head++], x = i % nx, y = ((i / nx) | 0) % ny, z = (i / (nx * ny)) | 0;
        for (const [dx, dy, dz] of N18) {
          const X = x + dx, Y = y + dy, Z = z + dz;
          if (X < 0 || Y < 0 || Z < 0 || X >= nx || Y >= ny || Z >= nz) continue;
          const j = X + nx * (Y + ny * Z);
          if (!seen[j] && inside(j)) { seen[j] = 1; queue[tail++] = j; }
        }
      }
      if (tail < k) { for (let q = 0; q < tail; q++) img[queue[q]] = zero; blanked += tail; }
    }
  }
  return blanked;
}

// --- clusters and peaks of an imported map (pure, exported for tests) -----------------
// The same clusters, order and peaks as the server gives a results-folder map
// (results._clusters and Results.peak), computed here because an imported map never
// leaves the browser. Voxel index i = x + nx * (y + ny * z), as in the NIfTI file.

// x, y, z of voxel index i, and whether voxel a comes before b in numpy's C order of
// data[x, y, z] (x slowest): the server breaks ties by that order.
const xyzOf = (i, nx, ny) => [i % nx, ((i / nx) | 0) % ny, (i / (nx * ny)) | 0];
function cBefore(a, b, nx, ny) {
  const [ax, ay, az] = xyzOf(a, nx, ny), [bx, by, bz] = xyzOf(b, nx, ny);
  return ax !== bx ? ax < bx : ay !== by ? ay < by : az < bz;
}

/** Voxel (x, y, z) to mm with a 4x4 affine (rows), and back. */
export function vox2mm(affine, v) {
  return [0, 1, 2].map((r) => affine[r][0] * v[0] + affine[r][1] * v[1] + affine[r][2] * v[2] + affine[r][3]);
}
export function mm2vox(affine, mm) {
  const [[a, b, c], [d, e, f], [g, h, k]] = affine;
  const det = a * (e * k - f * h) - b * (d * k - f * g) + c * (d * h - e * g);
  const inv = [[e * k - f * h, c * h - b * k, b * f - c * e], [f * g - d * k, a * k - c * g, c * d - a * f],
               [d * h - e * g, b * g - a * h, a * e - b * d]].map((r) => r.map((x) => x / det));
  const t = [mm[0] - affine[0][3], mm[1] - affine[1][3], mm[2] - affine[2][3]];
  return inv.map((r) => r[0] * t[0] + r[1] * t[1] + r[2] * t[2]);
}

/**
 * Clusters at |T| >= threshold for each shown sign (18-connectivity, as in SPM), with at
 * least k voxels, strongest peak first. Returns { clusters, labels }: each cluster is
 * { sign: "pos"|"neg", voxels, peak (voxel index), peakT }, and labels holds, per voxel,
 * 0 outside every listed cluster or the cluster's rank + 1.
 */
export function findClusters(img, dims, threshold, sign, k = 1, slope = 1, inter = 0) {
  const [nx, ny, nz] = dims, n = nx * ny * nz;
  const labels = new Int32Array(n), queue = new Int32Array(n), found = [];
  const val = (i) => img[i] * slope + inter;
  for (const s of sign === "both" ? [1, -1] : [sign === "neg" ? -1 : 1]) {
    const inside = (i) => s * val(i) >= threshold;
    const tag = new Int32Array(n);  // per sign: 0 unvisited, else cluster number
    let num = 0;
    for (let start = 0; start < n; start++) {
      if (tag[start] || !inside(start)) continue;
      num++;
      let head = 0, tail = 0, peak = start, first = start;
      queue[tail++] = start; tag[start] = num;
      while (head < tail) {
        const i = queue[head++], [x, y, z] = xyzOf(i, nx, ny);
        if (s * val(i) > s * val(peak) || (val(i) === val(peak) && cBefore(i, peak, nx, ny))) peak = i;
        if (cBefore(i, first, nx, ny)) first = i;
        for (const [dx, dy, dz] of N18) {
          const X = x + dx, Y = y + dy, Z = z + dz;
          if (X < 0 || Y < 0 || Z < 0 || X >= nx || Y >= ny || Z >= nz) continue;
          const j = X + nx * (Y + ny * Z);
          if (!tag[j] && inside(j)) { tag[j] = num; queue[tail++] = j; }
        }
      }
      if (tail >= k) found.push({ sign: s > 0 ? "pos" : "neg", voxels: tail, peak, peakT: val(peak),
                                  first, members: queue.slice(0, tail) });
    }
  }
  // Strongest first; ties keep the server's order (positive first, then scan order).
  const r3 = (t) => Math.round(Math.abs(t) * 1000);
  found.sort((a, b) => r3(b.peakT) - r3(a.peakT) || (a.sign === b.sign ? (cBefore(a.first, b.first, nx, ny) ? -1 : 1)
                                                                          : a.sign === "pos" ? -1 : 1));
  found.forEach((c, rank) => { for (const i of c.members) labels[i] = rank + 1; delete c.members; delete c.first; });
  return { clusters: found, labels };
}

/**
 * The peak of the listed cluster at voxel v (x, y, z, rounded): "global" is the cluster's
 * strongest voxel; "local" climbs from v to ever stronger 26-neighbours inside the
 * cluster. A point up to `reach` voxels outside every cluster (the viewer's smoothed
 * colour spills past the edges) starts from the nearest cluster voxel in mm. Returns
 * { cluster (rank, 0-based), peak (voxel index) } or null, as Results.peak.
 */
export function clusterPeak(found, img, dims, affine, v, kind = "local", slope = 1, inter = 0, reach = 2) {
  const [nx, ny, nz] = dims, { clusters, labels } = found;
  const ok = (x, y, z) => x >= 0 && y >= 0 && z >= 0 && x < nx && y < ny && z < nz;
  let [x0, y0, z0] = v.map(Math.round);
  if (!ok(x0, y0, z0)) return null;
  let start = x0 + nx * (y0 + ny * z0);
  if (!labels[start]) {
    const offs = [];
    for (let i = -reach; i <= reach; i++) for (let j = -reach; j <= reach; j++) for (let l = -reach; l <= reach; l++) {
      const d = [0, 1, 2].map((r) => affine[r][0] * i + affine[r][1] * j + affine[r][2] * l);
      offs.push({ o: [i, j, l], d: Math.hypot(...d) });
    }
    offs.sort((a, b) => a.d - b.d);  // stable: ties keep the server's order
    start = -1;
    for (const { o: [i, j, l] } of offs.slice(1)) {
      const X = x0 + i, Y = y0 + j, Z = z0 + l;
      if (ok(X, Y, Z) && labels[X + nx * (Y + ny * Z)]) { start = X + nx * (Y + ny * Z); break; }
    }
    if (start < 0) return null;
  }
  const rank = labels[start] - 1, c = clusters[rank];
  if (kind === "global") return { cluster: rank, peak: c.peak };
  const s = c.sign === "pos" ? 1 : -1, str = (i) => s * (img[i] * slope + inter);
  let peak = start;
  for (;;) {
    const [x, y, z] = xyzOf(peak, nx, ny);
    let best = -1;
    for (let i = -1; i <= 1; i++) for (let j = -1; j <= 1; j++) for (let l = -1; l <= 1; l++) {
      if (!i && !j && !l) continue;
      const X = x + i, Y = y + j, Z = z + l;
      if (!ok(X, Y, Z)) continue;
      const q = X + nx * (Y + ny * Z);
      if (labels[q] === rank + 1 && (best < 0 || str(q) > str(best))) best = q;
    }
    if (best < 0 || str(best) <= str(peak)) break;
    peak = best;
  }
  return { cluster: rank, peak };
}

// Python's f"{p:.3g}", as the results-folder CSV writes p.
function fmt3g(p) {
  if (p >= 1e-4) return String(+p.toPrecision(3));
  const [m, e] = p.toExponential(2).split("e");
  return `${+m}e${e[0]}${e.slice(1).padStart(2, "0")}`;
}

function fmtP(p) {
  if (p == null || !isFinite(p)) return "–";
  return p < 0.001 ? p.toExponential(1) : p.toFixed(3);
}

// --- layers ------------------------------------------------------------------------

// `head` holds the Add button (in the viewer's toolbar); `list` the layer controls, kept
// below the slices so adding layers doesn't push the brain down the page.
// `labelsFor(points, set)` gives the regions at the cluster peaks (only the coordinates
// go to the server) and `goTo(mm)` moves the crosshair there and looks the point up.
export function createOverlays({ NVImage, getNv, esc, head, list, labelsFor = null, goTo = null, decimals = () => false, onVoxels = null }) {
  const layers = [];  // front (index 0) to back
  let nextId = 1, lastMM = null;
  const nv = () => getNv();
  const names = (all) => {
    const have = new Set(nv()?.colormaps() || []);
    return all.filter((c) => have.has(c));
  };

  head.innerHTML = `
    <button type="button" class="btn small primary" data-act="pick"
      title="Import a NIfTI map from this computer, from outside the results folder (or drop .nii files on the brain). Read in this browser, never uploaded; assumed MNI.">⤓ Import new map…</button>
    <input type="file" accept=".nii,.nii.gz,.gz" multiple hidden>
    <span class="hint" style="margin:0" data-k="count"></span>`;
  const input = head.querySelector("input[type=file]");
  head.querySelector("[data-act=pick]").addEventListener("click", () => input.click());
  input.addEventListener("change", () => { addFiles(input.files); input.value = ""; });
  const hint = head.querySelector("[data-k=count]"), hintText = hint.textContent;

  async function addFiles(files) {
    for (const file of files) {
      if (!/\.nii(\.gz)?$/i.test(file.name)) continue;
      try {
        const vol = await NVImage.loadFromFile({ file, name: file.name, colormap: DEFAULT_CMAP, opacity: 0.9 });
        zeroNaN(vol);
        const df = dfFromHeader(vol.hdr);
        const maxPos = Math.max(+vol.global_max || 0, 0), maxNeg = Math.max(-(+vol.global_min) || 0, 0);
        const h = vol.hdr;
        const L = {
          id: nextId++, name: file.name, vol, df, dfFromFile: df != null, maxPos, maxNeg,
          mode: "t", t: 3, p: 0.001, max: null, sign: maxNeg > 0 && maxPos > 0 ? "both" : maxNeg > 0 ? "neg" : "pos",
          cmap: DEFAULT_CMAP, cmapNeg: DEFAULT_CMAP_NEG, opacity: 0.9, visible: true, error: null,
          // Clusters: k thins the picture as for results-folder maps, so the untouched
          // data is kept in orig and img is rebuilt from it.
          k: 5, orig: vol.img.slice(), dims: [h.dims[1], h.dims[2], h.dims[3]], affine: h.affine,
          slope: h.scl_slope || 1, inter: h.scl_inter || 0, found: null, tableOpen: true, tableHtml: "", peakMsg: "",
        };
        layers.unshift(L);
        recluster(L, false);
      } catch (e) {
        layers.unshift({ id: nextId++, name: file.name, error: e.message || String(e) });
      }
    }
    sync();
    render();
  }

  function thresholdT(L) {
    return L.mode === "p" ? tFromP(L.p, L.df) : L.t;
  }

  // Push one layer's settings into its NiiVue volume. Hiding a sign pushes its window
  // beyond the data, as the results-folder stat map does.
  function range(L) {
    const thr = thresholdT(L);
    const ok = isFinite(thr) && thr > 0;
    // The colour range runs from the threshold to max: the data's strongest value unless
    // set on the colour bar (L.max, as |T|).
    const top = Math.max(L.max ?? Math.max(L.maxPos, L.maxNeg), (ok ? thr : 0) + 0.01);
    return { thr, ok, top, showPos: ok && L.sign !== "neg", showNeg: ok && L.sign !== "pos" };
  }

  function apply(L, redraw = true) {
    if (!L.vol) return;
    const { thr, ok, top, showPos, showNeg } = range(L);
    L.vol.colormap = L.cmap;  // the setter recomputes cal_min/max, so set it first
    L.vol.cal_min = showPos ? thr : top + 1;
    L.vol.cal_max = showPos ? top : top + 2;
    L.vol.colormapNegative = showNeg ? L.cmapNeg : "";
    L.vol.cal_minNeg = ok ? -thr : -top - 1;
    L.vol.cal_maxNeg = -top;
    L.vol.opacity = L.opacity;
    if (redraw && nv()?.volumes.includes(L.vol)) nv().updateGLVolume();
    describe(L);
    if (redraw) schedule(L);
  }

  // --- clusters, peaks and the cluster table of a layer --------------------------------

  // The cluster key: a change of threshold, sign or k needs new clusters.
  const clusterKey = (L) => `${thresholdT(L)}|${L.sign}|${L.k}`;
  const timers = new Map();
  function schedule(L) {  // after a pause in dragging the slider
    if (L.found && L.foundKey === clusterKey(L)) return;
    clearTimeout(timers.get(L.id));
    timers.set(L.id, setTimeout(() => recluster(L), 200));
  }

  // Find the clusters at the layer's settings, drop the voxels of clusters smaller than k
  // from the picture, and rebuild the cluster table.
  function recluster(L, redraw = true) {
    if (!L.vol) return;
    clearTimeout(timers.get(L.id));
    const { thr, ok } = range(L);
    L.vol.img.set(L.orig);
    L.found = ok ? findClusters(L.orig, L.dims, thr, L.sign, L.k, L.slope, L.inter) : null;
    L.foundKey = clusterKey(L);
    if (L.found && L.k > 1) {
      const { labels } = L.found, img = L.vol.img, zero = -L.inter / L.slope;
      const pos = L.sign !== "neg", neg = L.sign !== "pos";
      for (let i = 0; i < img.length; i++) {
        if (labels[i]) continue;
        const v = img[i] * L.slope + L.inter;
        if ((pos && v >= thr) || (neg && -v >= thr)) img[i] = zero;
      }
    }
    if (redraw && nv()?.volumes.includes(L.vol)) { nv().updateGLVolume(); onVoxels?.(); }
    L.peakMsg = "";
    const info = el(L, ".ov-peak");
    if (info) info.hidden = true;
    table(L);
  }

  const TABLE_ROWS = 50;  // as the results-folder cluster table
  const peakMM = (L, i) => vox2mm(L.affine, [i % L.dims[0], ((i / L.dims[0]) | 0) % L.dims[1], (i / (L.dims[0] * L.dims[1])) | 0])
    .map((v) => Math.round(v * 10) / 10);
  const peakP = (L, t) => (L.df && t ? tSf(Math.abs(t), L.df) : null);
  const vmm3 = (L) => Math.abs(L.affine[0][0] * (L.affine[1][1] * L.affine[2][2] - L.affine[1][2] * L.affine[2][1])
    - L.affine[0][1] * (L.affine[1][0] * L.affine[2][2] - L.affine[1][2] * L.affine[2][0])
    + L.affine[0][2] * (L.affine[1][0] * L.affine[2][1] - L.affine[1][1] * L.affine[2][0]));

  async function table(L) {
    const f = L.found, thr = thresholdT(L);
    if (!f) { L.tableHtml = ""; L.count = null; showTable(L); return; }
    L.count = f.clusters.length;
    const shown = f.clusters.slice(0, TABLE_ROWS), key = L.foundKey;
    let lab = { atlases: [], labels: [] };
    if (labelsFor && shown.length) {
      L.tableHtml = `<div class="hint">Labelling ${shown.length} peaks…</div>`; showTable(L);
      lab = await labelsFor(shown.map((c) => peakMM(L, c.peak)), "table").catch(() => lab);
      if (L.foundKey !== key || !layers.includes(L)) return;  // settings changed meanwhile
    }
    const cols = lab.atlases, mm3 = vmm3(L);
    const sym = L.sign === "neg" ? "≤ −" : L.sign === "pos" ? "≥ " : "≥ ±";
    L.tableHtml = `<div class="hint">${f.clusters.length} clusters at T ${sym}${+thr.toFixed(3)}, k ≥ ${L.k}`
      + `${f.clusters.length > shown.length ? ` (top ${shown.length} shown)` : ""} · click a row to go to its peak · p values are uncorrected</div>`
      + (shown.length ? `<table><thead><tr><th>#</th><th></th><th>Size</th><th>Peak T</th><th>p</th><th>MNI peak</th>
        ${cols.map((a) => `<th title="${esc(a.name)}">${esc(a.role)}</th>`).join("")}</tr></thead><tbody>`
        + shown.map((c, i) => `<tr data-i="${i}"><td class="num">${i + 1}</td>
          <td class="sign ${c.sign}">${c.sign === "pos" ? "+" : "−"}</td>
          <td class="num">${c.voxels}<span class="muted"> · ${Math.round(c.voxels * mm3)} mm³</span></td>
          <td class="num">${c.peakT.toFixed(2)}</td><td class="num">${fmtP(peakP(L, c.peakT))}</td>
          <td class="num">(${peakMM(L, c.peak).map((v) => Math.round(v)).join(", ")})</td>
          ${cols.map((a) => `<td>${esc(lab.labels[i]?.[a.id] || "—")}</td>`).join("")}</tr>`).join("")
        + `</tbody></table>` : "");
    showTable(L);
  }

  function showTable(L) {
    const box = el(L, ".ov-clusters"), btn = el(L, "[data-act=table]");
    if (btn) btn.textContent = L.count == null ? "Clusters" : `${L.tableOpen ? "Hide" : "Show"} clusters (${L.count})`;
    if (!box) return;
    box.hidden = !L.tableOpen || !L.tableHtml;
    box.innerHTML = L.tableHtml;
    highlight(L);
  }

  // The rank (0-based) of the listed cluster at mm, or null.
  function clusterAt(L, mm) {
    if (!L.found || !mm) return null;
    const [x, y, z] = mm2vox(L.affine, mm).map(Math.round), [nx, ny, nz] = L.dims;
    if (x < 0 || y < 0 || z < 0 || x >= nx || y >= ny || z >= nz) return null;
    const rank = L.found.labels[x + nx * (y + ny * z)];
    return rank ? rank - 1 : null;
  }
  function highlight(L) {
    const at = clusterAt(L, lastMM);
    for (const tr of list.querySelectorAll(`.ov-layer[data-id="${L.id}"] .ov-clusters tr[data-i]`)) tr.classList.toggle("active", +tr.dataset.i === at);
  }

  async function goToPeak(L, kind) {
    const info = el(L, ".ov-peak");
    if (!lastMM || !L.found) return;
    const p = clusterPeak(L.found, L.orig, L.dims, L.affine, mm2vox(L.affine, lastMM), kind, L.slope, L.inter);
    if (!p) {
      L.peakMsg = `The crosshair is not in a cluster of this map (at its T, sign and k)`;
    } else {
      const mm = peakMM(L, p.peak), t = L.orig[p.peak] * L.slope + L.inter, pv = peakP(L, t);
      L.peakMsg = `${kind === "local" ? "Local" : "Global"} peak of cluster ${p.cluster + 1}: MNI (${mm.map((v) => (decimals() ? v : Math.round(v))).join(", ")}) · `
        + `T = ${t.toFixed(2)}` + (pv == null ? " · no p (no df)" : ` · p = ${fmtP(pv)} (one-sided, uncorrected)`);
      if (goTo) await goTo(mm);
    }
    const box = el(L, ".ov-peak");
    if (box) { box.hidden = false; box.textContent = L.peakMsg; }
  }

  // Every cluster above k (not only the rows shown) as CSV, with the CSV's atlases, as
  // the results-folder Save CSV writes it.
  async function saveCsv(L) {
    const f = L.found;
    if (!f) return;
    const thr = thresholdT(L), pts = f.clusters.map((c) => peakMM(L, c.peak));
    const lab = labelsFor && pts.length ? await labelsFor(pts, "csv").catch(() => ({ atlases: [], labels: [] })) : { atlases: [], labels: [] };
    const q = (v) => (/[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
    const lines = [`map: ${L.name} (imported)`, `df: ${L.df || "none (no df in the header)"}`,
      `threshold: |T| >= ${+thr.toFixed(4)} (${{ both: "positive and negative", pos: "positive", neg: "negative" }[L.sign]}), cluster size k >= ${L.k} voxels`,
      "p: uncorrected, one-sided", "regions: the label at the peak (probability for probabilistic atlases), else the nearest within 5 mm"]
      .map((l) => q(`# ${l}`));
    lines.push(["cluster", "sign", "x", "y", "z", "T", "p_unc", "k_voxels", "volume_mm3", "side", ...lab.atlases.map((a) => a.name)].map(q).join(","));
    const mm3 = vmm3(L);
    f.clusters.forEach((c, i) => {
      const [x, y, z] = pts[i], p = peakP(L, c.peakT);
      lines.push([i + 1, c.sign === "pos" ? "+" : "-", Math.round(x), Math.round(y), Math.round(z), +c.peakT.toFixed(3),
        p ? fmt3g(p) : "", c.voxels, Math.round(c.voxels * mm3), x < 0 ? "L" : x > 0 ? "R" : "midline",
        ...lab.atlases.map((a) => lab.labels[i]?.[a.id] || "")].map(q).join(","));
    });
    const stem = L.name.replace(/\.nii(\.gz)?$/i, "").replace(/[^\w.-]+/g, "_");
    const a = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(new Blob([lines.join("\n") + "\n"], { type: "text/csv" })),
      download: `${stem}_T${+thr.toFixed(4)}_${L.sign}_k${L.k}_clusters.csv`,
    });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // Re-add this module's volumes on top of whatever the page has loaded, in list order.
  // Called after the page rebuilds its own overlays (which removes everything but the
  // template) and whenever layers are added, removed, hidden or reordered.
  function sync() {
    const v = nv();
    if (!v?.volumes.length) return;
    for (const L of layers) if (L.vol && v.volumes.includes(L.vol)) v.removeVolume(L.vol);
    for (const L of [...layers].reverse()) {
      if (!L.vol || !L.visible) continue;
      apply(L, false);
      v.addVolume(L.vol);
    }
    v.updateGLVolume();
  }

  function render() {
    const pos = names(POS_MAPS), neg = names(NEG_MAPS);
    const opts = (all, cur) => all.map((c) => `<option ${c === cur ? "selected" : ""}>${esc(c)}</option>`).join("");
    const n = layers.filter((L) => L.vol).length;
    hint.textContent = n ? `${n} loaded · controls below the brain` : hintText;
    list.hidden = !layers.length;
    list.innerHTML =layers.map((L, i) => L.error ? `
      <div class="ov-layer" data-id="${L.id}"><div class="ov-row">
        <span class="ov-name err" title="${esc(L.name)}">${esc(L.name)}: could not read (${esc(L.error)})</span>
        <button type="button" class="btn small" data-act="remove" aria-label="Remove">✕</button></div></div>` : `
      <div class="ov-layer${L.visible ? "" : " off"}" data-id="${L.id}">
        <div class="ov-row">
          <input type="checkbox" data-k="visible" ${L.visible ? "checked" : ""} aria-label="Show ${esc(L.name)}">
          <span class="ov-name" title="${esc(L.name)}">${esc(L.name)}</span>
          ${i === 0 ? `<span class="badge">front</span>` : ""}
          <span class="grow"></span>
          <span class="ov-btns">
            <button type="button" class="btn small" data-act="front" ${i === 0 ? "disabled" : ""} title="Bring to front">⤒</button>
            <button type="button" class="btn small" data-act="up" ${i === 0 ? "disabled" : ""} title="Move forward">▲</button>
            <button type="button" class="btn small" data-act="down" ${i === layers.length - 1 ? "disabled" : ""} title="Move backward">▼</button>
            <button type="button" class="btn small" data-act="remove" title="Remove">✕</button>
          </span>
        </div>
        <div class="ov-row">
          <div class="seg ov-mode"><button type="button" data-mode="t" class="${L.mode === "t" ? "on" : ""}">T ≥</button><button type="button" data-mode="p" class="${L.mode === "p" ? "on" : ""}" ${L.df ? "" : "disabled title=\"Needs df\""}>p &lt;</button></div>
          <input type="number" data-k="value" step="${L.mode === "t" ? 0.1 : 0.0001}" min="${L.mode === "t" ? 0 : 1e-12}" ${L.mode === "p" ? 'max="0.5"' : ""} value="${L.mode === "t" ? L.t : L.p}" aria-label="Threshold">
          <input type="range" data-k="slider" class="grow" aria-label="Threshold slider">
          <select data-k="sign" aria-label="Sign">
            <option value="both" ${L.sign === "both" ? "selected" : ""}>± both</option>
            <option value="pos" ${L.sign === "pos" ? "selected" : ""}>+ positive</option>
            <option value="neg" ${L.sign === "neg" ? "selected" : ""}>− negative</option>
          </select>
        </div>
        <div class="ov-row">
          <label>+ <select data-k="cmap">${opts(pos, L.cmap)}</select></label>
          <label>− <select data-k="cmapNeg">${opts(neg, L.cmapNeg)}</select></label>
          <label class="grow ov-opacity">Opacity <input type="range" data-k="opacity" min="0" max="1" step="0.05" value="${L.opacity}"></label>
          <label title="Degrees of freedom${L.dfFromFile ? " (from the file header)" : ""}">df <input type="number" data-k="df" min="1" step="1" value="${L.df ?? ""}" placeholder="?"></label>
        </div>
        <div class="hint ov-info"></div>
        <div class="ov-row">
          <label title="Minimum cluster size (voxels): smaller clusters are left out of the picture and the table">k ≥ <input type="number" data-k="k" min="1" step="1" value="${L.k}"></label>
          <span class="peak-go" role="group" aria-label="Go to a peak of the cluster at the crosshair">
            <button type="button" class="btn small" data-act="peak" data-peak="local" title="Climb from the crosshair to the nearest local maximum of its cluster">Local peak</button>
            <button type="button" class="btn small" data-act="peak" data-peak="global" title="The strongest voxel of the cluster at the crosshair">Global peak</button></span>
          <span class="grow"></span>
          <button type="button" class="btn small" data-act="table" title="Show or hide this map's cluster table">Clusters</button>
          <button type="button" class="btn small" data-act="csv" title="Every cluster at this threshold, k and sign, with the regions at each peak">Save CSV</button>
        </div>
        <div class="peak-info ov-peak" ${L.peakMsg ? "" : "hidden"}>${esc(L.peakMsg)}</div>
        <div class="ov-clusters" hidden></div>
      </div>`).join("");
    for (const L of layers) if (L.vol) { setSlider(L); describe(L); showTable(L); }
  }

  const el = (L, sel) => list.querySelector(`.ov-layer[data-id="${L.id}"] ${sel}`);
  function setSlider(L) {
    const s = el(L, "[data-k=slider]");
    if (!s) return;
    if (L.mode === "t") {
      Object.assign(s, { min: 0, max: Math.max(L.maxPos, L.maxNeg, 1).toFixed(2), step: 0.01 });
      s.value = L.t;
    } else {
      Object.assign(s, { min: P_SLIDER.min, max: P_SLIDER.max, step: 0.01 });
      s.value = Math.log10(L.p);  // slider runs from strict (left) to lenient (right)
    }
  }

  function describe(L) {
    const info = el(L, ".ov-info");
    if (!info) return;
    const thr = thresholdT(L);
    const max = `max ${L.maxPos.toFixed(2)} / min ${L.maxNeg ? "−" + L.maxNeg.toFixed(2) : "0"}`;
    if (!isFinite(thr) || thr <= 0) { info.textContent = `Enter a threshold above 0 · ${max}`; return; }
    const p = L.df ? tSf(thr, L.df) : null;
    info.innerHTML = `T ≥ ${thr.toFixed(2)}` + (L.df ? ` ≈ p < ${fmtP(p)} (df ${+L.df.toFixed(2)}), one-sided, uncorrected` :
      ` · no df in the header: enter df for p values`) + ` · ${max}<span class="ov-here"></span>`;
    here(L);
  }

  // The layer's value at the crosshair.
  function here(L) {
    const span = lastMM && L.vol && el(L, ".ov-here");
    if (!span) return;
    const [x, y, z] = L.vol.mm2vox(lastMM);
    const d = L.vol.hdr.dims;
    const inside = x >= 0 && y >= 0 && z >= 0 && x < d[1] && y < d[2] && z < d[3];
    const t = inside ? L.vol.getValue(x, y, z) : NaN;
    span.textContent = !isFinite(t) ? " · here: outside" :
      ` · here: ${t.toFixed(2)}` + (L.df && Math.abs(t) >= 0.005 ? ` (p = ${fmtP(tSf(Math.abs(t), L.df))})` : "");
  }

  function readout(mm) {
    lastMM = mm;
    for (const L of layers) { here(L); highlight(L); }
  }

  const layerOf = (e) => layers.find((L) => L.id === +e.target.closest(".ov-layer")?.dataset.id);

  list.addEventListener("click", (e) => {
    const L = layerOf(e);
    if (!L) return;
    const act = e.target.closest("[data-act]")?.dataset.act;
    const mode = e.target.closest("[data-mode]")?.dataset.mode;
    if (mode && mode !== L.mode && !e.target.disabled) {
      // Keep the same effective threshold when switching between T and p.
      const thr = thresholdT(L);
      if (mode === "p" && isFinite(thr) && thr > 0) L.p = +tSf(thr, L.df).toPrecision(2);
      if (mode === "t" && isFinite(thr)) L.t = +thr.toFixed(2);
      L.mode = mode; apply(L); render(); return;
    }
    const row = e.target.closest(".ov-clusters tr[data-i]");
    if (row && L.found) { const c = L.found.clusters[+row.dataset.i]; if (c && goTo) goTo(peakMM(L, c.peak)); return; }
    if (act === "peak") { goToPeak(L, e.target.closest("[data-peak]").dataset.peak); return; }
    if (act === "table") { L.tableOpen = !L.tableOpen; showTable(L); return; }
    if (act === "csv") { saveCsv(L); return; }
    if (!act) return;
    const i = layers.indexOf(L);
    if (act === "remove") { layers.splice(i, 1); if (L.vol && nv()?.volumes.includes(L.vol)) nv().removeVolume(L.vol); }
    else if (act === "front") layers.unshift(...layers.splice(i, 1));
    else if (act === "up" && i > 0) [layers[i - 1], layers[i]] = [layers[i], layers[i - 1]];
    else if (act === "down" && i < layers.length - 1) [layers[i + 1], layers[i]] = [layers[i], layers[i + 1]];
    else return;
    sync(); render();
  });

  // Live updates: number fields and sliders apply on every input event.
  list.addEventListener("input", (e) => {
    const L = layerOf(e), k = e.target.dataset.k;
    if (!L?.vol || !k) return;
    const v = e.target.value;
    if (k === "value" && v !== "" && +v > 0) { L.mode === "t" ? (L.t = +v) : (L.p = Math.min(+v, 0.499)); setSlider(L); }
    else if (k === "slider") {
      L.mode === "t" ? (L.t = +(+v).toFixed(2)) : (L.p = +(10 ** +v).toPrecision(2));
      el(L, "[data-k=value]").value = L.mode === "t" ? L.t : L.p;
    }
    else if (k === "opacity") L.opacity = +v;
    else if (k === "df") { L.df = +v > 0 ? +v : null; if (!L.df && L.mode === "p") { L.mode = "t"; render(); } else el(L, ".ov-mode [data-mode=p]").disabled = !L.df; }
    else return;
    apply(L);
  });
  list.addEventListener("change", (e) => {
    const L = layerOf(e), k = e.target.dataset.k;
    if (!L?.vol || !k) return;
    if (k === "visible") { L.visible = e.target.checked; sync(); render(); }
    else if (["sign", "cmap", "cmapNeg"].includes(k)) { L[k] = e.target.value; apply(L); }
    else if (k === "k") { L.k = Math.max(1, Math.round(+e.target.value) || 1); e.target.value = L.k; recluster(L); }
  });

  // Colour bars for the visible layers, front first: one per shown sign.
  function legend() {
    const out = [];
    for (const L of layers) {
      if (!L.vol || !L.visible) continue;
      const { thr, top, showPos, showNeg } = range(L);
      const base = {
        key: `ov${L.id}`, name: L.name, from: thr, to: top, df: L.df, mode: L.mode, auto: L.max == null,
        // Edits from the colour bar, in the bar's unit (T, or p in p mode); null = auto max.
        setFrom: (v) => setThreshold(L, v),
        setTo: (v) => { L.max = v == null ? null : L.mode === "p" ? tFromP(v, L.df) : Math.abs(v); apply(L); },
      };
      if (showPos) out.push({ ...base, sign: "+", cmap: L.cmap });
      if (showNeg) out.push({ ...base, sign: "−", cmap: L.cmapNeg });
    }
    return out;
  }

  function setThreshold(L, v) {
    if (!(Math.abs(v) > 0)) return;
    if (L.mode === "p") L.p = Math.min(Math.abs(v), 0.499); else L.t = Math.abs(v);
    const input = el(L, "[data-k=value]");
    if (input) input.value = L.mode === "p" ? L.p : L.t;
    setSlider(L);
    apply(L);
  }

  return { addFiles, sync, readout, legend, get layers() { return layers; } };
}
