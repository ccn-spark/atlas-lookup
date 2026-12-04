"""Read-only access to your statistical maps (any .nii / .nii.gz; SPM T maps get p values).

The results folder is set per machine, in this order of precedence:
  1. `atlaslookup serve --results DIR`, or
  2. the ATLAS_RESULTS_DIR environment variable, or
  3. `atlaslookup set-results DIR`, saved in ~/.atlaslookup/settings.json
     (outside any repository).

Nothing here writes to the results folder or copies its contents anywhere:
maps are read on demand and only cached in memory.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import nibabel as nib
import numpy as np
from scipy import ndimage, stats

from .config import SETTINGS_FILE

# Any NIfTI, renamed ones included (e.g. "Rank5_spmT_0001.nii"); hidden files are skipped.
MAP_PATTERN = re.compile(r"^[^.].*\.nii(\.gz)?$", re.IGNORECASE)


# --- settings -------------------------------------------------------------------------

def _settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def configured_dir() -> Path | None:
    raw = os.environ.get("ATLAS_RESULTS_DIR") or _settings().get("results_dir")
    return Path(raw).expanduser() if raw else None


def save_results_dir(path: str | Path) -> Path:
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise NotADirectoryError(p)
    s = _settings()
    s["results_dir"] = str(p)
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2) + "\n")
    return p


def list_folders(path: str | Path | None) -> dict:
    """A folder's subfolders, by name only, for choosing the results folder in the UI.
    Files are never listed; it only says how many maps the folder itself holds."""
    p = Path(path).expanduser().resolve(strict=True) if path else Path.home()
    if not p.is_dir():
        raise NotADirectoryError(p)
    dirs, maps = [], 0
    for c in p.iterdir():
        try:
            if c.name.startswith("."):
                continue
            if c.is_dir():
                dirs.append(c.name)
            elif MAP_PATTERN.match(c.name):
                maps += 1
        except OSError:  # unreadable entries are skipped, not fatal
            continue
    return {"path": str(p), "parent": str(p.parent) if p.parent != p else None,
            "home": str(Path.home()), "dirs": sorted(dirs, key=str.lower), "maps_here": maps}


def repo_warning(path: Path) -> str | None:
    """Warn if the results folder sits inside a git repo without being ignored,
    i.e. results could be committed by accident."""
    try:
        inside = subprocess.run(["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True, timeout=3).stdout.strip() == "true"
        if not inside:
            return None
        ignored = subprocess.run(["git", "-C", str(path), "check-ignore", "-q", "."],
                                 capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None
    return None if ignored else f"{path} is inside a git repository and not git-ignored; results could be committed."


# --- maps -----------------------------------------------------------------------------

def _df_and_contrast(img) -> tuple[float | None, str]:
    descrip = img.header["descrip"].tobytes().rstrip(b"\0").decode(errors="replace")
    m = re.search(r"SPM\{T_\[([\d.]+)\]\}", descrip)
    contrast = descrip.split(" - ", 1)[1].strip() if " - " in descrip else descrip
    return (float(m[1]) if m else None), contrast


@lru_cache(maxsize=32)
def _load(path: str, mtime: float):
    img = nib.load(path)
    data = np.asarray(img.dataobj, dtype=np.float32)
    if data.ndim > 3:  # a trailing singleton dimension; list() leaves out real 4D files
        data = data.reshape(*data.shape[:3], -1)[..., 0]
    data = np.where(np.isfinite(data), data, 0)  # SPM writes NaN outside the mask
    return data, img.affine, _df_and_contrast(img)


@lru_cache(maxsize=8)
def _clusters(path: str, mtime: float, threshold: float, sign: str, min_voxels: int):
    """Clusters above |T| >= threshold (18-connectivity, as in SPM), sorted by peak
    strength, each tagged with its (sign, label) in the returned label volumes."""
    data, affine, (df, _) = _load(path, mtime)
    vox_mm3 = abs(np.linalg.det(affine[:3, :3]))
    conn = ndimage.generate_binary_structure(3, 2)
    found, labs = [], {}
    for s in (["pos", "neg"] if sign == "both" else [sign]):
        mask = data >= threshold if s == "pos" else data <= -threshold
        lab, n = ndimage.label(mask, structure=conn)
        labs[s] = lab
        if not n:
            continue
        sizes = np.bincount(lab.ravel())
        for c in range(1, n + 1):
            if sizes[c] < min_voxels:
                continue
            idx = np.argwhere(lab == c)
            vals = data[tuple(idx.T)]
            k = np.argmax(vals) if s == "pos" else np.argmin(vals)
            peak = affine[:3, :3] @ idx[k] + affine[:3, 3]
            t = float(vals[k])
            found.append({"sign": s, "voxels": int(sizes[c]), "mm3": round(float(sizes[c] * vox_mm3)),
                          "peak_t": round(t, 3), "peak_p": p_one_sided(t, df),
                          "peak_mm": peak.round(1).tolist(), "_key": (s, c)})
    found.sort(key=lambda c: -abs(c["peak_t"]))
    return found, labs


class Results:
    def __init__(self, root: Path | None):
        self.root = root.resolve() if root else None

    @property
    def available(self) -> bool:
        return bool(self.root and self.root.is_dir())

    def resolve(self, rel: str) -> Path:
        """Turn a map id (path relative to the root) into a file path, refusing
        anything outside the results folder or that isn't a NIfTI file."""
        if not self.available:
            raise FileNotFoundError("No results folder configured")
        p = (self.root / rel).resolve()
        if not p.is_relative_to(self.root) or not MAP_PATTERN.match(p.name) or not p.is_file():
            raise FileNotFoundError(rel)
        return p

    def load(self, rel: str):
        p = self.resolve(rel)
        return _load(str(p), p.stat().st_mtime)

    def list(self) -> list[dict]:
        if not self.available:
            return []
        found = []
        for p in sorted(self._files()):
            try:
                img = nib.load(str(p))  # header only
            except Exception:  # not a readable NIfTI after all
                continue
            if len(img.shape) < 3 or int(np.prod(img.shape[3:])) > 1:  # 2D, or several volumes
                continue
            found.append((p, img))
        rels = [p.relative_to(self.root) for p, _ in found]
        prefix = os.path.commonpath([str(r.parent) for r in rels]) if len(rels) > 1 else ""
        out = []
        for (p, img), rel in zip(found, rels):
            df, contrast = _df_and_contrast(img)
            folder = str(rel.parent)
            short = folder[len(prefix):].lstrip(os.sep) if prefix else folder
            out.append({
                "id": rel.as_posix(),
                "label": f"{short or '.'} · {rel.name}".replace(os.sep, " / "),
                "group": prefix.replace(os.sep, " / "),
                "contrast": contrast, "df": df,
                "shape": list(img.shape[:3]), "voxel_size": [float(z) for z in img.header.get_zooms()[:3]],
            })
        return out

    def _files(self):
        for d, dirs, files in os.walk(self.root):
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            yield from (Path(d) / f for f in files if MAP_PATTERN.match(f))

    # --- values ---------------------------------------------------------------------
    def value(self, rel: str, mm) -> dict:
        data, affine, (df, contrast) = self.load(rel)
        ijk = np.rint(np.linalg.inv(affine) @ np.append(np.asarray(mm, float), 1))[:3].astype(int)
        inside = bool(np.all(ijk >= 0) and np.all(ijk < data.shape[:3]))
        t = float(data[tuple(ijk)]) if inside else None
        return {"map": rel, "t": None if t is None else round(t, 3), "df": df,
                "p": p_one_sided(t, df), "voxel": (ijk + 1).tolist(), "in_bounds": inside}

    def _found(self, rel, threshold, sign, min_voxels):
        p = self.resolve(rel)
        return _clusters(str(p), p.stat().st_mtime, float(threshold), sign, int(min_voxels))

    def clusters(self, rel: str, threshold: float, sign: str = "both", min_voxels: int = 5,
                 limit: int = 50) -> dict:
        """Clusters above |T| >= threshold (18-connectivity, as in SPM), with the
        peak of each, sorted by peak strength."""
        data, affine, (df, contrast) = self.load(rel)
        found, _ = self._found(rel, threshold, sign, min_voxels)
        found = [{k: v for k, v in c.items() if k != "_key"} for c in found]  # copies: callers add labels
        return {"map": rel, "contrast": contrast, "df": df, "threshold": threshold,
                "threshold_p": p_one_sided(threshold, df), "sign": sign, "min_voxels": min_voxels,
                "max_abs_t": round(float(np.abs(data).max()), 3), "clusters": found[:limit],
                "n_clusters": len(found)}

    def cluster_at(self, rel: str, mm, threshold: float, sign: str = "both", min_voxels: int = 5) -> int | None:
        """Rank (0-based, in the order clusters() lists them) of the cluster containing
        the voxel at mm, or None outside every cluster."""
        data, affine, _ = self.load(rel)
        ijk = np.rint(np.linalg.inv(affine) @ np.append(np.asarray(mm, float), 1))[:3].astype(int)
        if not (np.all(ijk >= 0) and np.all(ijk < data.shape[:3])):
            return None
        found, labs = self._found(rel, threshold, sign, min_voxels)
        for s, lab in labs.items():
            c = int(lab[tuple(ijk)])
            if c:
                return next((i for i, f in enumerate(found) if f["_key"] == (s, c)), None)
        return None


    def peak(self, rel: str, mm, threshold: float, sign: str = "both", min_voxels: int = 5,
             kind: str = "local") -> dict | None:
        """The peak of the cluster containing mm: "global" is the cluster's strongest voxel;
        "local" is the local maximum reached by climbing from mm to ever stronger
        neighbours (26-connected) inside the cluster. None outside every cluster."""
        data, affine, (df, _) = self.load(rel)
        ijk = np.rint(np.linalg.inv(affine) @ np.append(np.asarray(mm, float), 1))[:3].astype(int)
        if not (np.all(ijk >= 0) and np.all(ijk < data.shape[:3])):
            return None
        found, labs = self._found(rel, threshold, sign, min_voxels)
        keys = {f["_key"]: i for i, f in enumerate(found)}
        ijk = self._nearest_cluster_voxel(ijk, affine, labs, keys)
        if ijk is None:
            return None
        s, c = next((s, int(lab[tuple(ijk)])) for s, lab in labs.items() if (s, int(lab[tuple(ijk)])) in keys)
        rank = keys[(s, c)]
        if kind == "global":
            peak = np.rint(np.linalg.inv(affine) @ np.append(found[rank]["peak_mm"], 1))[:3].astype(int)
        else:
            inside, strength = labs[s] == c, data if s == "pos" else -data
            peak, steps = ijk, np.array([d for d in np.ndindex(3, 3, 3) if d != (1, 1, 1)]) - 1
            while True:
                nb = peak + steps
                nb = nb[np.all((nb >= 0) & (nb < data.shape[:3]), axis=1)]
                nb = nb[inside[tuple(nb.T)]]
                best = nb[np.argmax(strength[tuple(nb.T)])] if len(nb) else None
                if best is None or strength[tuple(best)] <= strength[tuple(peak)]:
                    break
                peak = best
        t = float(data[tuple(peak)])
        return {"kind": kind, "cluster": rank, "sign": s, "mm": (affine[:3, :3] @ peak + affine[:3, 3]).round(1).tolist(),
                "voxel": (peak + 1).tolist(), "t": round(t, 3), "p": p_one_sided(t, df), "df": df}

    @staticmethod
    def _nearest_cluster_voxel(ijk, affine, labs, keys, reach: int = 2):
        """ijk if it lies in a listed cluster, else the nearest listed-cluster voxel (in mm)
        within `reach` voxels. The viewer interpolates overlays, so colour spills past a
        cluster's edge; a click on that spill should still pick the cluster."""
        def listed(v):
            return any((s, int(lab[tuple(v)])) in keys for s, lab in labs.items())
        shape = next(iter(labs.values())).shape
        if listed(ijk):
            return ijk
        r = np.arange(-reach, reach + 1)
        offs = np.stack(np.meshgrid(r, r, r, indexing="ij"), -1).reshape(-1, 3)
        offs = offs[np.argsort(np.linalg.norm(offs @ affine[:3, :3].T, axis=1), kind="stable")]
        for o in offs[1:]:
            v = ijk + o
            if np.all(v >= 0) and np.all(v < shape[:3]) and listed(v):
                return v
        return None


def p_one_sided(t: float | None, df: float | None) -> float | None:
    """Uncorrected one-sided p in the direction of t."""
    if t is None or not df or t == 0:
        return None
    return float(stats.t.sf(abs(t), df))
