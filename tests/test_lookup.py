from pathlib import Path

import numpy as np
import nibabel as nib
import pytest

from atlaslookup.atlas import Atlas, add_atlas
from atlaslookup.config import ATLASES_DIR
from atlaslookup.destrieux_names import NAMES, readable
from atlaslookup.grids import Grid
from atlaslookup.labels import read_labels
from atlaslookup.query import best_guess, resolve_mm

AFFINE_2MM = np.array([[2, 0, 0, -10], [0, 2, 0, -10], [0, 0, 2, -10], [0, 0, 0, 1]], float)


# --- label files -----------------------------------------------------------------

def test_label_formats(tmp_path):
    (tmp_path / "a.tsv").write_text("index\tname\n0\tBackground\n1\tAlpha\n2\tBeta\n")
    (tmp_path / "b.txt").write_text("1\t7Networks_LH_Vis_1\t120\t18\t131\t0\n2\t7Networks_LH_Vis_2\t120\t18\t132\t0\n")
    (tmp_path / "c.txt").write_text("Alpha\nBeta\n")
    (tmp_path / "d.txt").write_text("1 Area 44 255 0 0 0\n2 Area 45 0 255 0 0\n")
    (tmp_path / "e.xml").write_text('<atlas><data><label index="0" x="1">Alpha</label><label index="1">Beta</label></data></atlas>')
    assert read_labels(tmp_path / "a.tsv") == {1: "Alpha", 2: "Beta"}
    assert read_labels(tmp_path / "b.txt") == {1: "7Networks_LH_Vis_1", 2: "7Networks_LH_Vis_2"}
    assert read_labels(tmp_path / "c.txt") == {1: "Alpha", 2: "Beta"}
    assert read_labels(tmp_path / "d.txt") == {1: "Area 44", 2: "Area 45"}
    assert read_labels(tmp_path / "e.xml") == {1: "Alpha", 2: "Beta"}


# --- grids -----------------------------------------------------------------------

def test_grid_one_based_matches_spm():
    # The lab's 3 mm SPM grid: voxel (1,1,1) in MATLAB is the affine origin.
    g = Grid("g", "g", "MNI152NLin2009cAsym", [53, 65, 56],
             [[3, 0, 0, -78], [0, 3, 0, -114], [0, 0, 3, -78], [0, 0, 0, 1]])
    assert g.voxel_to_mm([1, 1, 1], base=1).tolist() == [-78, -114, -78]
    assert g.voxel_to_mm([0, 0, 0], base=0).tolist() == [-78, -114, -78]
    assert g.mm_to_voxel([0, 0, 6], base=1).tolist() == [27, 39, 29]
    assert g.in_bounds([53, 65, 56], base=1) and not g.in_bounds([53, 65, 56], base=0)
    r = resolve_mm([27, 39, 29], "voxel", g, base=1)
    assert r["mm"] == [0, 0, 6]
    with pytest.raises(ValueError):
        resolve_mm([1.5, 2, 3], "voxel", g)


# --- synthetic atlas -------------------------------------------------------------

@pytest.fixture
def toy_atlas(tmp_path):
    """11^3 grid at 2 mm, origin at voxel (5,5,5). Label 1 fills x<0, label 2 a
    block at x>=4 mm; the x in [0, 2] mm slab is unlabelled."""
    lab = np.zeros((11, 11, 11), np.int16)
    lab[:5] = 1
    lab[7:] = 2
    prob = np.zeros((11, 11, 11, 2), np.float32)
    prob[:5, ..., 0] = 0.8
    prob[:5, ..., 1] = 0.1
    prob[7:, ..., 1] = 0.6
    folder = add_atlas(
        "toy", "Toy", "MNI152NLin6Asym", {1: "Alpha", 2: "Beta"},
        label_map=nib.Nifti1Image(lab, AFFINE_2MM),
        prob_map=nib.Nifti1Image(prob, AFFINE_2MM),
        atlases_dir=tmp_path, lateralize=True,
    )
    return Atlas(folder)


def test_label_and_probability(toy_atlas):
    r = toy_atlas.lookup([-4, 0, 0], radius_mm=0)
    assert r["label"] == {"value": 1, "name": "Left Alpha"}
    assert r["probabilities"][0] == {"value": 1, "name": "Left Alpha", "p": 0.8}
    assert r["probabilities"][1]["p"] == 0.1
    assert best_guess(r) == "Left Alpha (80%)"


def test_gap_reports_nearest(toy_atlas):
    r = toy_atlas.lookup([0, 0, 0], radius_mm=4)
    assert r["label"] is None
    assert r["nearest"]["distance_mm"] == 2.0
    assert best_guess(r).startswith("near Left Alpha")
    names = {n["name"]: n["fraction"] for n in r["neighborhood"]}
    assert "(unlabelled)" in names and "Left Alpha" in names and "Right Beta" in names
    assert abs(sum(names.values()) - 1) < 1e-6


def test_out_of_bounds(toy_atlas):
    r = toy_atlas.lookup([100, 0, 0])
    assert r["in_bounds"] is False and "label" not in r


def test_mm_transform_applied(tmp_path):
    # Shift queries by +4 mm in x: MNI x=-4 should sample atlas x=0 (unlabelled).
    lab = np.zeros((11, 11, 11), np.int16)
    lab[:5] = 1
    shift = [[1, 0, 0, 4], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    a = Atlas(add_atlas("shifted", "S", "Talairach", {1: "Alpha"}, label_map=nib.Nifti1Image(lab, AFFINE_2MM),
                        atlases_dir=tmp_path, mm_transform=shift))
    r = a.lookup([-4, 0, 0], radius_mm=0)
    assert r["atlas_mm"] == [0, 0, 0] and r["label"] is None
    assert a.lookup([-8, 0, 0], radius_mm=0)["label"]["name"] == "Alpha"
    # An MNI-space copy is made for drawing; it must agree with the transformed lookup.
    assert a.info()["can_overlay"] is True
    data, aff = a.mni_labels
    ijk = np.rint(np.linalg.inv(aff) @ [-8, 0, 0, 1])[:3].astype(int)
    assert data[tuple(ijk)] == 1
    ijk = np.rint(np.linalg.inv(aff) @ [-4, 0, 0, 1])[:3].astype(int)
    assert data[tuple(ijk)] == 0


def test_destrieux_readable():
    assert readable("L G_front_inf-Opercular") == "Left inferior frontal gyrus, opercular part"
    assert readable("R S_central") == "Right central sulcus"
    assert len(NAMES) == 75


def test_add_refuses_overwrite(toy_atlas, tmp_path):
    with pytest.raises(FileExistsError):
        add_atlas("toy", "Toy", "x", {1: "a"}, label_map=nib.Nifti1Image(np.ones((2, 2, 2), np.int16), AFFINE_2MM),
                  atlases_dir=tmp_path)


# --- real atlases (after `python -m atlaslookup bootstrap`) ----------------------

bootstrapped = pytest.mark.skipif(not (ATLASES_DIR / "juelich" / "atlas.json").exists(),
                                  reason="run `python -m atlaslookup bootstrap` first")


@bootstrapped
@pytest.mark.parametrize("xyz, atlas_id, expect", [
    ((-22, -4, -18), "harvard-oxford-sub", "Left Amygdala"),
    ((-8, -90, 4), "juelich", "V1"),
    ((-44, 18, 24), "harvard-oxford-cort", "Left Inferior Frontal Gyrus, pars opercularis"),
    ((44, 18, 24), "harvard-oxford-cort", "Right Inferior Frontal Gyrus, pars opercularis"),
    ((2, -52, 26), "harvard-oxford-cort", "Right Cingulate Gyrus, posterior division"),
    ((-8, -90, 4), "talairach-ba", "Brodmann area 17"),
    ((52, -30, 10), "talairach-ba", "Right Brodmann area 41"),
    ((-38, -22, 56), "destrieux2009", "Left precentral gyrus"),
    ((52, -30, 10), "destrieux2009", "Right planum temporale"),
])
def test_known_coordinates(xyz, atlas_id, expect):
    from fastapi.testclient import TestClient
    from atlaslookup.server import app

    res = TestClient(app).get("/api/lookup", params=dict(zip("xyz", xyz), atlases=atlas_id)).json()
    assert expect in res["results"][0]["best_guess"]


@bootstrapped
def test_viewer_endpoints():
    from fastapi.testclient import TestClient
    from atlaslookup.server import app

    c = TestClient(app)
    assert c.get("/api/template.nii.gz").status_code == 200
    assert c.get("/api/atlases/harvard-oxford-cort/label_map.nii.gz").status_code == 200
    cm = c.get("/api/atlases/harvard-oxford-cort/colormap").json()
    assert len(cm["R"]) == len(cm["I"]) == len(cm["labels"]) == 49 and cm["A"][0] == 0
    # Talairach atlases are served as their MNI-resampled copy.
    assert c.get("/api/atlases/talairach-ba/label_map.nii.gz").status_code == 200
    assert c.get("/api/atlases/nope/label_map.nii.gz").status_code == 404


# --- quiz ------------------------------------------------------------------------

@bootstrapped
def test_quiz_points_land_in_their_region():
    """Every quizzable region yields a point whose lookup returns that region,
    on the asked side, so the quiz can never contradict the lookup view."""
    import numpy as np
    from fastapi.testclient import TestClient
    from atlaslookup.server import app

    c = TestClient(app)
    rng = np.random.default_rng(1)
    for atlas in c.get("/api/quiz/regions").json():
        regions = atlas["regions"]
        assert len(regions) > 10, atlas["atlas"]
        for r in [regions[i] for i in rng.choice(len(regions), 8, replace=False)]:
            for side in r["sides"]:
                p = c.get("/api/quiz/point", params=dict(atlas=atlas["atlas"], value=r["value"], side=side)).json()
                x, y, z = p["mm"]
                assert side == "B" or (x < 0) == (side == "L")
                res = c.get("/api/lookup", params=dict(x=x, y=y, z=z, radius=0, atlases=atlas["atlas"])).json()
                assert res["results"][0]["label"]["value"] == r["value"]
                m = c.get(f"/api/quiz/mask/{atlas['atlas']}/{r['value']}/{side}.nii.gz")
                assert m.status_code == 200 and m.content[:2] == b"\x1f\x8b"


@bootstrapped
def test_quiz_excludes_non_regions():
    from fastapi.testclient import TestClient
    from atlaslookup.server import app

    names = {a["atlas"]: [r["name"] for r in a["regions"]]
             for a in TestClient(app).get("/api/quiz/regions").json()}
    assert not any("White Matter" in n or "Ventric" in n for n in names["harvard-oxford-sub"])
    assert not any(n.startswith("WM ") or n.startswith("GM ") for n in names["juelich"])
    assert all(n.startswith("Brodmann area") for n in names["talairach-ba"])


def test_quiz_answer_matching():
    """Runs the browser's matcher (static/quiz.js) under node."""
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup

    quiz_js = Path(atlaslookup.__file__).parent / "static" / "quiz.js"
    cases = [
        ("inferior frontal gyrus pars opercularis", "Inferior Frontal Gyrus, pars opercularis", "ok"),
        ("IFG pars opercularis", "Inferior Frontal Gyrus, pars opercularis", "ok"),
        ("inferior frontal gyrus", "Inferior Frontal Gyrus, pars opercularis", "close"),
        ("precentral gyrus", "Postcentral Gyrus", "close"),
        ("amygdala", "Left Amygdala", "ok"),
        ("left amygdla", "Left Amygdala", "ok"),
        ("thalamus", "Left Amygdala", "bad"),
        ("BA 44", "Brodmann area 44", "ok"),
        ("44", "Brodmann area 44", "ok"),
        ("45", "Brodmann area 44", "bad"),
        ("Broca's area BA44", "Broca's area BA44", "ok"),
        ("", "Postcentral Gyrus", "bad"),
    ]
    script = (f"import {{ matchName }} from {str(quiz_js)!r};"
              f"const cases = {[list(c) for c in cases]!r};"
              "const bad = cases.filter(([a, n, want]) => matchName(a, n) !== want)"
              ".map(([a, n, want]) => `${a} vs ${n}: got ${matchName(a, n)}, want ${want}`);"
              "console.log(JSON.stringify(bad));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]", out.stdout



def test_overlay_t_distribution_matches_scipy():
    """The local-overlay p <-> T conversion (static/overlays.js) agrees with scipy."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    from scipy import stats

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup

    js = Path(atlaslookup.__file__).parent / "static" / "overlays.js"
    ts = [(0.5, 3), (2.0, 10), (3.17, 24), (5.0, 24), (8.0, 120), (-2.0, 10), (12.0, 7.5)]
    ps = [(0.05, 10), (0.001, 24), (1e-6, 60), (0.01, 3.5)]
    headers = [{"description": "SPM{T_[24.0]} - faces > houses"},
               {"description": "", "intent_code": 3, "intent_p1": 18},
               {"description": "SPM{F_[1.0,24.0]}"}, {}]
    script = (f"import {{ tSf, tFromP, dfFromHeader }} from {str(js)!r};"
              f"console.log(JSON.stringify({{sf: {json.dumps(ts)}.map(([t, d]) => tSf(t, d)),"
              f" inv: {json.dumps(ps)}.map(([p, d]) => tFromP(p, d)),"
              f" df: {json.dumps(headers)}.map(dfFromHeader)}}));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    for (t, d), v in zip(ts, got["sf"]):
        assert v == pytest.approx(stats.t.sf(t, d), rel=1e-6, abs=1e-12), (t, d)
    for (p, d), v in zip(ps, got["inv"]):
        assert v == pytest.approx(stats.t.isf(p, d), rel=1e-6), (p, d)
    assert got["df"] == [24, 18, None, None]

@bootstrapped
def test_every_quiz_region_has_a_division():
    from fastapi.testclient import TestClient
    from atlaslookup.quiz import division
    from atlaslookup.server import app

    c = TestClient(app)
    divisions = c.get("/api/quiz/divisions").json()
    for a in c.get("/api/quiz/regions").json():
        for r in a["regions"]:
            assert r["division"] in divisions, (a["atlas"], r["name"], r["division"])
    assert division("Inferior Frontal Gyrus, pars triangularis") == "Frontal lobe"
    assert division("Angular Gyrus") == "Parietal lobe"
    assert division("Temporal Occipital Fusiform Cortex") == "Temporal lobe"
    assert division("Paracingulate Gyrus") == "Limbic system"
    assert division("Brodmann area 44") == "Frontal lobe"
    assert division("Brodmann area 28") == "Limbic system"
    assert division("Left Accumbens") == "Basal ganglia"


# --- stat maps (synthetic results folder; never your real data) ---------------------

@pytest.fixture
def results_dir(tmp_path):
    """Two fake SPM T maps on the lab 3 mm grid: one positive blob, one negative."""
    aff = np.array([[3, 0, 0, -78], [0, 3, 0, -114], [0, 0, 3, -78], [0, 0, 0, 1]], float)
    for name, sign in [("modelA", 1), ("modelB/sub", -1)]:
        d = np.zeros((53, 65, 56), np.float32)
        d[10:14, 30:34, 30:34] = sign * 4.0      # 64-voxel cluster
        d[11, 31, 31] = sign * 6.0               # its peak
        d[40, 40, 40] = 5.0                      # single voxel, below k
        d[0, 0, 0] = np.nan                      # SPM writes NaN outside the mask
        img = nib.Nifti1Image(d, aff)
        img.header["descrip"] = b"SPM{T_[25.0]} - contrast 1: test"
        (tmp_path / name).mkdir(parents=True)
        img.to_filename(str(tmp_path / name / "spmT_0001.nii"))
    (tmp_path / "modelA" / "notes.txt").write_text("not a map")
    return tmp_path


def test_results_list_value_clusters(results_dir):
    from atlaslookup.results import Results

    r = Results(results_dir)
    maps = {m["id"]: m for m in r.list()}
    assert set(maps) == {"modelA/spmT_0001.nii", "modelB/sub/spmT_0001.nii"}
    assert maps["modelA/spmT_0001.nii"]["df"] == 25.0
    assert maps["modelA/spmT_0001.nii"]["contrast"] == "contrast 1: test"

    peak_mm = [3 * 11 - 78, 3 * 31 - 114, 3 * 31 - 78]
    v = r.value("modelA/spmT_0001.nii", peak_mm)
    assert v["t"] == 6.0 and v["voxel"] == [12, 32, 32] and 0 < v["p"] < 1e-5

    c = r.clusters("modelA/spmT_0001.nii", threshold=3.0, sign="both", min_voxels=5)
    assert c["n_clusters"] == 1                      # single voxel dropped by k
    assert c["clusters"][0]["voxels"] == 64 and c["clusters"][0]["peak_mm"] == peak_mm
    assert r.clusters("modelA/spmT_0001.nii", 3.0, "neg")["n_clusters"] == 0
    neg = r.clusters("modelB/sub/spmT_0001.nii", 3.0, "neg")
    assert neg["n_clusters"] == 1 and neg["clusters"][0]["peak_t"] == -6.0
    assert c["max_abs_t"] == 6.0                     # NaN ignored

    # Which cluster (row of the table) a point falls in.
    edge_mm = [3 * 13 - 78, 3 * 33 - 114, 3 * 30 - 78]  # inside the blob, away from the peak
    assert r.cluster_at("modelA/spmT_0001.nii", edge_mm, 3.0, "both", 5) == 0
    assert r.cluster_at("modelA/spmT_0001.nii", [0, 0, 0], 3.0, "both", 5) is None
    single_mm = [3 * 40 - 78, 3 * 40 - 114, 3 * 40 - 78]  # dropped by k, so not a row
    assert r.cluster_at("modelA/spmT_0001.nii", single_mm, 3.0, "both", 5) is None
    assert r.cluster_at("modelA/spmT_0001.nii", single_mm, 3.0, "both", 1) == 1
    assert r.cluster_at("modelA/spmT_0001.nii", edge_mm, 5.0, "both", 1) is None  # below 5


def test_results_lists_any_nifti(tmp_path):
    """Renamed SPM T maps and other NIfTI maps (e.g. TFCE) are listed; only SPM T headers
    give a df (and so p values). Hidden, 4D and non-NIfTI files are left out."""
    from atlaslookup.results import Results

    def save(rel, shape=(6, 6, 6), descrip=b""):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        d = np.zeros(shape, np.float32)
        d[2:4, 2:4, 2:4] = 4.0
        img = nib.Nifti1Image(d, np.eye(4))
        img.header["descrip"] = descrip
        img.to_filename(str(tmp_path / rel))

    save("Rank5/Rank5_spmT_0001.nii", descrip=b"SPM{T_[30.0]} - rank")
    save("Rank5/Rank5_wholeb_TFCE_t05.nii.gz")
    save("Rank5/.hidden.nii")
    save("Rank5/series.nii", shape=(6, 6, 6, 3))
    save("Rank5/single.nii", shape=(6, 6, 6, 1))
    (tmp_path / "Rank5" / "notes.nii.txt").write_text("not a map")

    r = Results(tmp_path)
    maps = {m["id"]: m for m in r.list()}
    assert set(maps) == {"Rank5/Rank5_spmT_0001.nii", "Rank5/Rank5_wholeb_TFCE_t05.nii.gz", "Rank5/single.nii"}
    assert maps["Rank5/Rank5_spmT_0001.nii"]["df"] == 30.0
    assert maps["Rank5/Rank5_wholeb_TFCE_t05.nii.gz"]["df"] is None
    c = r.clusters("Rank5/single.nii", 3.0)
    assert c["n_clusters"] == 1 and c["clusters"][0]["voxels"] == 8 and c["clusters"][0]["peak_p"] is None
    with pytest.raises(FileNotFoundError):
        r.resolve("Rank5/notes.nii.txt")


def _two_peak_map(folder):
    """One cluster with two maxima (T 6 at i=4, T 5 at i=12) joined by a T 3.5 ridge, a
    3-voxel cluster, and a negative cluster; 2 mm voxels, origin at voxel 0."""
    d = np.zeros((20, 10, 10), np.float32)
    d[2:15, 4:7, 4:7] = 3.5
    d[4, 5, 5], d[12, 5, 5] = 6.0, 5.0
    d[3, 5, 5] = d[5, 5, 5] = 4.5
    d[11, 5, 5] = d[13, 5, 5] = 4.2
    d[17, 1:4, 1] = 4.0          # 3 voxels
    d[16:19, 6:9, 6:9] = -4.0    # 27 voxels, negative
    img = nib.Nifti1Image(d, np.diag([2.0, 2, 2, 1]))
    img.header["descrip"] = b"SPM{T_[20.0]} - two peaks"
    img.to_filename(str(folder / "spmT_0001.nii"))
    return "spmT_0001.nii"


def test_cluster_peaks(tmp_path):
    """Local peak: climb from the point to the nearest maximum of its cluster; global
    peak: the cluster's strongest voxel; outside every cluster (or below k): none."""
    from atlaslookup.results import Results

    m, r = _two_peak_map(tmp_path), Results(tmp_path)
    near_second = [2 * 10, 10, 10]                                    # voxel (10, 5, 5)
    loc = r.peak(m, near_second, 3.0, "both", 5, "local")
    assert loc["mm"] == [24.0, 10.0, 10.0] and loc["t"] == 5.0 and loc["voxel"] == [13, 6, 6]
    assert 0 < loc["p"] < 1e-3 and loc["cluster"] == 0
    glob = r.peak(m, near_second, 3.0, "both", 5, "global")
    assert glob["mm"] == [8.0, 10.0, 10.0] and glob["t"] == 6.0
    assert r.peak(m, [2 * 5, 10, 10], 3.0, "both", 5, "local")["t"] == 6.0
    neg = r.peak(m, [34, 14, 14], 3.0, "both", 5, "global")
    assert neg["sign"] == "neg" and neg["t"] == -4.0
    assert r.peak(m, [34, 4, 2], 3.0, "both", 5, "local") is None       # 3 voxels < k
    assert r.peak(m, [34, 4, 2], 3.0, "both", 3, "local")["t"] == 4.0
    assert r.peak(m, [0, 0, 0], 3.0, "both", 5, "global") is None
    assert r.peak(m, [34, 14, 14], 3.0, "pos", 5, "global") is None     # sign switched off
    # just past the edge (the viewer's interpolated colour spills there): nearest cluster voxel
    assert r.peak(m, [20, 14, 10], 3.0, "both", 5, "local")["t"] == 5.0   # voxel (10, 7, 5)
    assert r.peak(m, [20, 18, 10], 3.0, "both", 5, "local") is None       # 3 voxels out


def test_cluster_csv(tmp_path, monkeypatch):
    """The CSV lists every cluster above k for the signs switched on, with peak x, y, z,
    T, p, k, side and region columns, and the settings in comment lines."""
    import csv
    import io

    from fastapi.testclient import TestClient
    from atlaslookup import server
    from atlaslookup.results import Results

    m = _two_peak_map(tmp_path)
    monkeypatch.setattr(server, "RESULTS", Results(tmp_path))
    c = TestClient(server.app)

    def table(**kw):
        r = c.get("/api/results/clusters.csv", params={"map": m, "threshold": 3, **kw})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        lines = r.text.splitlines()
        comments = [ln for ln in lines if ln.startswith("#") or ln.startswith('"#')]
        rows = list(csv.DictReader(io.StringIO("\n".join(ln for ln in lines if ln not in comments))))
        return r, comments, rows

    r, comments, rows = table(sign="both", min_voxels=5)
    assert "spmT_0001_T3_both_k5_clusters.csv" in r.headers["content-disposition"]
    assert any("k >= 5" in ln for ln in comments) and any("uncorrected, one-sided" in ln for ln in comments)
    assert [(x["sign"], x["T"], x["k_voxels"]) for x in rows] == [("+", "6.0", "117"), ("-", "-4.0", "27")]
    assert rows[0]["x"] == "8" and rows[0]["side"] == "R" and float(rows[0]["p_unc"]) < 1e-3
    assert set(rows[0]) >= {"cluster", "x", "y", "z", "T", "p_unc", "k_voxels", "side"}
    assert len(table(sign="both", min_voxels=1)[2]) == 3                  # the 3-voxel cluster too
    assert [x["sign"] for x in table(sign="neg", min_voxels=5)[2]] == ["-"]
    assert [x["sign"] for x in table(sign="pos", min_voxels=5)[2]] == ["+"]
    p = c.get("/api/results/peak", params={"map": m, "x": 20, "y": 10, "z": 10, "kind": "local"}).json()
    assert p["t"] == 5.0
    assert c.get("/api/results/peak", params={"map": m, "x": 0, "y": 0, "z": 0}).json()["found"] is False


def test_results_refuses_paths_outside_folder(results_dir):
    from atlaslookup.results import Results

    r = Results(results_dir / "modelB")
    for bad in ["../modelA/spmT_0001.nii", "/etc/passwd", "sub/../../modelA/notes.txt", "../modelA/notes.txt"]:
        with pytest.raises(FileNotFoundError):
            r.resolve(bad)
    assert r.resolve("sub/spmT_0001.nii").name == "spmT_0001.nii"


def test_results_api(results_dir, monkeypatch):
    from fastapi.testclient import TestClient
    from atlaslookup import server
    from atlaslookup.results import Results

    monkeypatch.setattr(server, "RESULTS", Results(results_dir))
    c = TestClient(server.app)
    assert len(c.get("/api/results").json()["maps"]) == 2
    assert c.get("/api/results/file/modelA/spmT_0001.nii").status_code == 200
    assert c.get("/api/results/file/modelA/notes.txt").status_code == 404
    assert c.get("/api/results/file/../tests/test_lookup.py").status_code == 404
    cl = c.get("/api/results/clusters", params={"map": "modelA/spmT_0001.nii", "threshold": 3}).json()
    assert cl["n_clusters"] == 1 and set(cl["clusters"][0]["labels"]) <= {
        "harvard-oxford-cort", "harvard-oxford-sub", "juelich", "talairach-ba"}
    x, y, z = cl["clusters"][0]["peak_mm"]
    res = c.get("/api/lookup", params=dict(x=x, y=y, z=z, map="modelA/spmT_0001.nii", atlases="juelich")).json()
    assert res["stat"]["t"] == 6.0
    assert "cluster" not in res["stat"]
    res = c.get("/api/lookup", params=dict(x=x, y=y, z=z, map="modelA/spmT_0001.nii", atlases="juelich",
                                           threshold=3, sign="both", min_voxels=5)).json()
    assert res["stat"]["cluster"] == 0


def test_no_results_folder(monkeypatch):
    from fastapi.testclient import TestClient
    from atlaslookup import server
    from atlaslookup.results import Results

    monkeypatch.setattr(server, "RESULTS", Results(None))
    r = TestClient(server.app).get("/api/results").json()
    assert r == {"folder": None, "available": False, "warning": None, "maps": []}


def test_user_data_lives_outside_the_package(tmp_path):
    """Settings (incl. your results path) and atlases go in the user's data
    folder, never inside the installed package or the repository."""
    import os
    import subprocess
    import sys

    code = ("from atlaslookup import config; "
            "print(config.DATA_DIR); print(config.SETTINGS_FILE); print(config.PACKAGE_DIR)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env={**os.environ, "ATLASLOOKUP_HOME": str(tmp_path)}, check=True).stdout.split()
    data_dir, settings, package = map(Path, out)
    assert data_dir == tmp_path and settings.parent == tmp_path
    assert not settings.is_relative_to(package) and not data_dir.is_relative_to(package)


def test_clusters_cli(results_dir, monkeypatch, capsys):
    """`atlaslookup clusters` gives the same clusters as the API, by id or by path."""
    from atlaslookup.__main__ import main

    monkeypatch.setenv("ATLAS_RESULTS_DIR", str(results_dir))
    main(["clusters", "modelA/spmT_0001.nii", "--csv"])
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith("cluster,sign,voxels,peak_t,p_unc,x,y,z")
    assert len(lines) == 2 and lines[1].startswith("1,pos,64,6.0,")
    main(["clusters", str(results_dir / "modelB" / "sub" / "spmT_0001.nii"), "--sign", "neg"])
    assert "1 clusters" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["clusters", "../outside/spmT_0001.nii"])


# --- viewer captures and slice labels --------------------------------------------

def test_save_png_names_by_time(tmp_path):
    from datetime import datetime

    from atlaslookup.screenshots import PNG_MAGIC, save_png

    t = datetime(2026, 10, 28, 9, 5, 7)
    folder = tmp_path / "image"
    a = save_png(PNG_MAGIC + b"a", folder, now=t)
    b = save_png(PNG_MAGIC + b"b", folder, now=t)
    assert (a.name, b.name) == ("2026-10-28_09-05-07.png", "2026-10-28_09-05-07_2.png")
    assert a.read_bytes() == PNG_MAGIC + b"a"
    with pytest.raises(ValueError):
        save_png(b"GIF89a", folder)


def test_screenshot_route(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from atlaslookup import server
    from atlaslookup.screenshots import PNG_MAGIC

    monkeypatch.setattr(server, "IMAGE_DIR", tmp_path / "image")
    shown = []
    monkeypatch.setattr(server, "reveal", shown.append)  # don't open Finder during tests
    c = TestClient(server.app)
    r = c.post("/api/screenshot", content=PNG_MAGIC + b"x", headers={"Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    assert (tmp_path / "image" / r.json()["file"]).read_bytes() == PNG_MAGIC + b"x"
    assert shown == [tmp_path / "image" / r.json()["file"]]
    # Form-style bodies (what another website could send without a preflight) are refused.
    assert c.post("/api/screenshot", content=PNG_MAGIC, headers={"Content-Type": "text/plain"}).status_code == 415
    assert c.post("/api/screenshot", content=b"nope", headers={"Content-Type": "image/png"}).status_code == 400
    # Oversized uploads are refused from the declared length, before the body is read.
    # The anatomy-only twin goes next to an existing capture, named after it, without a
    # second Finder window; a stem that isn't a saved capture is refused.
    stem = r.json()["stem"]
    t = c.post(f"/api/screenshot?pair={stem}", content=PNG_MAGIC + b"a", headers={"Content-Type": "image/png"})
    assert t.status_code == 200 and t.json()["file"] == f"{stem}_anat.png"
    assert (tmp_path / "image" / f"{stem}_anat.png").read_bytes() == PNG_MAGIC + b"a"
    for bad in ["../x", "2020-01-01_00-00-00", f"{stem}_anat", "notes"]:
        assert c.post(f"/api/screenshot?pair={bad}", content=PNG_MAGIC,
                      headers={"Content-Type": "image/png"}).status_code == 400
    monkeypatch.setattr(server, "MAX_BYTES", 4)
    assert c.post("/api/screenshot", content=PNG_MAGIC, headers={"Content-Type": "image/png"}).status_code == 413
    assert len(shown) == 1


def test_capture_background_is_transparent():
    """static/viewertools.js clearBlack: black becomes transparent, the dark rim fades with
    its colour restored, and brain, overlay and text pixels are untouched."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup

    js = Path(atlaslookup.__file__).parent / "static" / "viewertools.js"
    px = [0, 0, 0, 255,  12, 12, 12, 255,  90, 90, 90, 255,  200, 30, 0, 255,  255, 255, 255, 255]
    script = (f"import {{ clearBlack }} from {str(js)!r};"
              f"console.log(JSON.stringify(Array.from(clearBlack(new Uint8ClampedArray({px})))));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got[3] == 0                                  # black: transparent
    assert got[4:8] == [24, 24, 24, 128]                # rim: half transparent, colour restored
    assert got[8:] == px[8:]                            # brain, overlay, text: unchanged


def test_slice_labels():
    """static/viewertools.js: z/y/x in mm, or the matching voxel index on a grid."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup

    js = Path(atlaslookup.__file__).parent / "static" / "viewertools.js"
    # FSL-style 2 mm MNI grid: x is flipped (i runs right to left).
    grid = {"affine": [[-2, 0, 0, 90], [0, 2, 0, -126], [0, 0, 2, -72], [0, 0, 0, 1]]}
    mm = [-44, 18, 24]
    calls = [[0, mm, {}], [1, mm, {}], [2, mm, {}], [2, [12.5, 0, 0], {}],
             [0, mm, {"mode": "voxel", "grid": grid, "base": 1}],
             [1, mm, {"mode": "voxel", "grid": grid, "base": 1}],
             [2, mm, {"mode": "voxel", "grid": grid, "base": 0}],
             [0, mm, {"mode": "voxel", "grid": None}]]
    script = (f"import {{ sliceLabel }} from {str(js)!r};"
              f"console.log(JSON.stringify({json.dumps(calls)}.map(([s, p, o]) => sliceLabel(s, p, o))));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    # i = (90 - (-44)) / 2 = 67 (0-based) -> 68; j = (18 + 126) / 2 + 1 = 73; k = (24 + 72) / 2 + 1 = 49
    assert json.loads(out.stdout) == ["z = 24 mm", "y = 18 mm", "x = −44 mm", "x = 12.5 mm",
                                      "k = 49", "j = 73", "i = 67", "z = 24 mm"]


def test_colour_bar_ends():
    """static/viewertools.js: colour bar labels in T, or in p when a layer uses p."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    from scipy import stats

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup

    js = Path(atlaslookup.__file__).parent / "static" / "viewertools.js"
    entries = [{"sign": "+", "from": 3, "to": 7, "mode": "t", "df": 24},
               {"sign": "−", "from": 3, "to": 4.414, "mode": "t", "df": 24},
               {"sign": "+", "from": 3.4668, "to": 7, "mode": "p", "df": 24},
               {"sign": "−", "from": 3.4668, "to": 7, "mode": "p", "df": 24},
               {"sign": "+", "from": 3, "to": 7, "mode": "p", "df": None}]
    script = (f"import {{ barEnds }} from {str(js)!r};"
              f"const es = {json.dumps(entries)};"
              "console.log(JSON.stringify([...es.map((e) => barEnds(e)), barEnds(es[1], '-')]));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got[0] == {"unit": "T", "lo": "3.00", "hi": "7.00"}
    assert got[1] == {"unit": "T", "lo": "−3.00", "hi": "−4.41"}
    assert got[2]["unit"] == "p" and float(got[2]["lo"]) == pytest.approx(stats.t.sf(3.4668, 24), rel=0.05)
    assert float(got[2]["hi"]) == pytest.approx(stats.t.sf(7, 24), rel=0.05)
    assert got[3] == got[2]  # one-sided p of |T|, same for both signs
    assert got[4]["unit"] == "T"  # no df: falls back to T
    assert got[5]["lo"] == "-3.00"  # ASCII minus for the number inputs


def test_brain_mesh(tmp_path, monkeypatch):
    """The glass-brain mesh is built from nilearn's bundled fsaverage5 on first request,
    spans both hemispheres, and sits where the MNI brain is."""
    from fastapi.testclient import TestClient

    from atlaslookup import server, sources

    mesh = tmp_path / "templates" / "fsaverage5_pial.gii"
    monkeypatch.setattr(server, "MESH_FILE", mesh)
    monkeypatch.setattr(sources, "MESH_FILE", mesh)
    r = TestClient(server.app).get("/api/brain_mesh.gii")
    assert r.status_code == 200 and mesh.exists()
    g = nib.load(str(mesh))
    v, f = g.agg_data("pointset"), g.agg_data("triangle")
    assert len(v) == 2 * 10242 and f.max() == len(v) - 1  # both hemispheres, faces re-indexed
    assert v[:, 0].min() < -60 and v[:, 0].max() > 60       # left and right cortex
    assert -110 < v[:, 1].min() < -95 and 60 < v[:, 1].max() < 80


def test_inflated_targets_and_shade():
    """Inflated hemispheres are scaled to the pial length, centred on it, and set apart
    with a gap at the midline; sulci (positive sulcal depth) are darker."""
    from atlaslookup.sources import inflated_targets, sulcal_shade

    rng = np.random.default_rng(0)
    pial_l = rng.uniform([-70, -105, -45], [-1, 70, 78], (500, 3))
    pial_r = pial_l * [-1, 1, 1]
    infl = rng.uniform([-42, -105, -71], [42, 105, 71], (500, 3))  # centred, overlapping, bigger
    left, right = inflated_targets([pial_l, pial_r], [infl, infl], gap=10)
    assert np.isclose(left[:, 0].max(), -5) and np.isclose(right[:, 0].min(), 5)
    assert np.isclose(np.ptp(left[:, 1]), np.ptp(pial_l[:, 1]), atol=1e-3)
    assert np.isclose((left[:, 2].min() + left[:, 2].max()) / 2, (pial_l[:, 2].min() + pial_l[:, 2].max()) / 2, atol=1e-3)
    shade = sulcal_shade(np.array([-1.0, 0.0, 1.0]))
    assert shade[0] > shade[1] > shade[2] and 0 < shade.min() and shade.max() < 1


def test_inflated_endpoints_need_setup(tmp_path, monkeypatch):
    """Without the files the endpoints say to run setup (no download inside a request)."""
    from fastapi.testclient import TestClient

    from atlaslookup import server

    monkeypatch.setattr(server, "INFLATED_MESH_FILE", tmp_path / "a.gii")
    monkeypatch.setattr(server, "INFLATED_MORPH_FILE", tmp_path / "a.bin")
    c = TestClient(server.app)
    r = c.get("/api/inflated_morph.bin")
    assert r.status_code == 404 and "atlaslookup setup" in r.json()["detail"]
    (tmp_path / "a.gii").write_bytes(b"g"); (tmp_path / "a.bin").write_bytes(b"b")
    assert c.get("/api/inflated_morph.bin").content == b"b" and c.get("/api/inflated_mesh.gii").content == b"g"


def test_viewer3d_is_wired():
    """index.html loads the 3D module and gives it the controls it looks up."""
    import re

    import atlaslookup

    static = Path(atlaslookup.__file__).parent / "static"
    html = (static / "index.html").read_text()
    assert 'from "/static/viewer3d.js"' in html
    for el in ["viewTabs", "gl3wrap", "gl3", "v3Bar", "v3Style", "v3Brain", "v3BrainOut", "v3Views",
               "v3Regions", "v3Infl", "v3Inflate", "v3InflateOut", "v3Hemi", "v3FocusBtn", "v3FocusMenu", "v3Whole",
               "v3FocusBar", "fcHemi", "fcColors", "fcFill", "gl3f", "fcLegend", "statList", "statFor", "leftToggle", "leftBar", "overlayPanel", "ovHead", "statRange", "statCtl", "statMsg", "tTable", "tDf"]:
        assert re.search(rf'id="{el}"', html), el
    assert 'from "/static/sidepanel.js"' in html and 'from "/static/tracts.js"' in html
    assert 'from "/static/focus3d.js"' in html and 'data-focus="mtl"' not in html and 'data-focus="pfc"' in html
    assert all(f'data-focus="{f}"' in html for f in ("parietal", "cingulate", "temporal", "occipital"))
    # Page-layout rules must not hit the side panel (also an <aside>).
    assert "aside { display: contents" not in html.replace("main > aside { display: contents", "")
    js = (static / "viewer3d.js").read_text()
    assert "/api/brain_mesh.gii" in js and "export function createViewer3D" in js
    assert "/api/inflated_mesh.gii" in js and "/api/inflated_morph.bin" in js and 'data-style="inflated"' in html


# --- regions window, region meshes, mesh-brain projection, Finder-style browser ------

def test_region_painting_fills_every_covered_voxel():
    """A 2 mm atlas voxel must fill all eight 1 mm voxels it covers (half-voxel ties
    once dropped 7 of 8, leaving a dotted mask)."""
    from atlaslookup import regions
    from atlaslookup.atlas import MNI_1MM_AFFINE, MNI_1MM_SHAPE

    lab = np.zeros((11, 11, 11), np.int16)
    lab[3:6, 4:6, 5:7] = 7  # 3 x 2 x 2 = 12 voxels of 8 mm3
    aff2 = np.array([[2, 0, 0, -10], [0, 2, 0, -10], [0, 0, 2, -10], [0, 0, 0, 1]], float)

    class Fake:
        mni_labels = (lab, aff2)

    out = np.zeros(MNI_1MM_SHAPE, np.uint8)
    regions._paint(out, Fake(), 7, "B", 3)
    assert (out == 3).sum() == 12 * 8
    ijk = np.argwhere(out == 3)
    mm = ijk @ MNI_1MM_AFFINE[:3, :3].T + MNI_1MM_AFFINE[:3, 3]
    # x from voxel 3..5 of the 2 mm grid: centres -4..0, so 1 mm centres -5..0
    assert mm[:, 0].min() == -5 and mm[:, 0].max() == 0


def test_region_surface_is_closed_and_sized():
    from collections import Counter

    from atlaslookup.regions import surface

    g = np.indices((40, 40, 40)) - 20
    for mask in [(g ** 2).sum(0) <= 100, (np.abs(g) <= 4).all(0)]:
        v, f = surface(mask, np.eye(4))
        edges = Counter(map(tuple, np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]).tolist()))
        assert all(n == 1 and edges.get((b, a)) == 1 for (a, b), n in edges.items())  # closed, consistent
        tri = v[f]
        volume = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6
        assert volume > 0 and abs(volume - mask.sum()) / mask.sum() < 0.08  # outward, not shrunk


@bootstrapped
def test_regions_api():
    import gzip

    from fastapi.testclient import TestClient
    from atlaslookup.server import app

    c = TestClient(app)
    listing = {a["atlas"]: a["regions"] for a in c.get("/api/regions").json()}
    hippo = [r for r in listing["harvard-oxford-sub"] if r["name"] == "Left Hippocampus"][0]
    ofc = [r for r in listing["harvard-oxford-cort"] if r["name"] == "Right Frontal Orbital Cortex"][0]
    assert ofc["side"] == "R" and hippo["side"] == "B"
    sel = f"harvard-oxford-sub|{hippo['value']}|B,harvard-oxford-cort|{ofc['value']}|R"
    img = nib.Nifti1Image.from_bytes(gzip.decompress(c.get("/api/regions/mask.nii.gz", params={"sel": sel}).content))
    d = np.asarray(img.dataobj)
    xs = np.argwhere(d == 2)[:, 0] * img.affine[0, 0] + img.affine[0, 3]
    assert (d == 1).sum() > 3000 and (d == 2).sum() > 3000 and (xs > 0).all()  # region 2 is right-sided
    mesh = c.get("/api/regions/mesh.gii", params={"sel": f"harvard-oxford-sub|{hippo['value']}|B"})
    v = nib.GiftiImage.from_bytes(mesh.content).agg_data("pointset")
    assert -40 < v[:, 0].min() and v[:, 0].max() < 0 and v[:, 2].min() > -40  # left, medial temporal
    assert c.get("/api/regions/mask.nii.gz", params={"sel": "nope|1|L"}).status_code == 404
    assert c.get("/api/regions/mask.nii.gz", params={"sel": "garbage"}).status_code == 400
    assert c.get("/api/regions/mesh.gii", params={"sel": "harvard-oxford-sub|9999|B"}).status_code == 404


def _node(script):
    import shutil
    import subprocess

    if not shutil.which("node"):
        pytest.skip("node not installed")
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_focus_helpers():
    """3D focus: the structure list per focus/hemisphere (atlases with one region
    per hemisphere use their right-hand value; medial strips carry |xmax), Taubin
    smoothing keeps size, and per-structure peaks."""
    import json

    import atlaslookup

    static = Path(atlaslookup.__file__).parent / "static"
    out = _node(f"""
      import {{ focusParts, smoothMesh, structurePeaks, voxelSurface }} from {str(static / "focus3d.js")!r};
      // The MTL (subfields) is the last three groups of the temporal focus.
      const temporal = focusParts("temporal", "both").map((p) => p.key);
      const left = focusParts("temporal", "L").filter((p) => p.group >= 5).map((p) => p.name);
      const pfc = focusParts("pfc", "R");
      const mpfc = pfc.map((p) => p.key), groups = pfc.map((p) => p.group);
      const cing = focusParts("cingulate", "L").map((p) => p.key);
      const par = focusParts("parietal", "L").map((p) => p.group);
      const occ = focusParts("occipital", "both").map((p) => p.key);
      // A bumpy sphere (radius 10 +- 1): smoothing evens out the bumps but keeps its size.
      const N = 24, P = [], T = [], radii = (arr) => {{ const r = [];
        for (let i = 0; i < arr.length; i += 3) r.push(Math.hypot(arr[i], arr[i + 1], arr[i + 2])); return r; }};
      for (let i = 1; i < N; i++) for (let j = 0; j < N; j++) {{
        const th = Math.PI * i / N, ph = 2 * Math.PI * j / N, rad = 10 + ((i + j) % 2 ? 1 : -1);
        P.push(rad * Math.sin(th) * Math.cos(ph), rad * Math.sin(th) * Math.sin(ph), rad * Math.cos(th));
      }}
      P.push(0, 0, 10, 0, 0, -10);
      const id = (i, j) => (i - 1) * N + (j % N), top = (N - 1) * N, bot = top + 1;
      for (let i = 1; i < N - 1; i++) for (let j = 0; j < N; j++) T.push(id(i, j), id(i + 1, j), id(i, j + 1), id(i, j + 1), id(i + 1, j), id(i + 1, j + 1));
      for (let j = 0; j < N; j++) T.push(top, id(1, j), id(1, j + 1), bot, id(N - 1, j + 1), id(N - 1, j));
      const pts = new Float32Array(P), before = radii(pts);
      smoothMesh(pts, T, 20);
      const after = radii(pts), sd = (r) => {{ const m = r.reduce((a, b) => a + b) / r.length;
        return [m, Math.sqrt(r.reduce((a, b) => a + (b - m) ** 2, 0) / r.length)]; }};
      const r = [...sd(before), ...sd(after)];
      // 2x1x1 mask: voxel 1 = structure 1, voxel 2 = structure 2; sample = x coordinate - 0.5.
      const mask = {{ img: new Uint8Array([1, 2]), dims: [2, 1, 1], affine: [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]] }};
      const pk = structurePeaks(mask, (x) => (x === 0 ? -3 : 4), 3, -2);
      // Voxel surfaces: counts, and every triangle facing out of its shape.
      const outward = ({{ pts, tris }}, c) => {{ let ok = 0;
        for (let t = 0; t < tris.length; t += 3) {{
          const [a, b, d] = [tris[t], tris[t + 1], tris[t + 2]].map((v) => [pts[3 * v], pts[3 * v + 1], pts[3 * v + 2]]);
          const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], w = [d[0] - a[0], d[1] - a[1], d[2] - a[2]];
          const nrm = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]];
          const m = [0, 1, 2].map((k) => (a[k] + b[k] + d[k]) / 3 - c[k]);
          if (nrm[0] * m[0] + nrm[1] * m[1] + nrm[2] * m[2] > 0) ok++;
        }}
        return ok === tris.length / 3; }};
      const I = [[1, 0, 0, 10], [0, 1, 0, 20], [0, 0, 1, 30], [0, 0, 0, 1]], M = [[-1, 0, 0, 10], [0, 1, 0, 20], [0, 0, 1, 30], [0, 0, 0, 1]];
      const one = voxelSurface(new Uint8Array([1]), [1, 1, 1], I), two = voxelSurface(new Uint8Array([1, 1]), [2, 1, 1], I);
      const mir = voxelSurface(new Uint8Array([1, 1]), [2, 1, 1], M);
      const vox = {{ one: [one.pts.length / 3, one.tris.length / 3, outward(one, [10, 20, 30]), Math.min(...one.pts), Math.max(...one.pts)],
        two: [two.pts.length / 3, two.tris.length / 3, outward(two, [10.5, 20, 30])], mir: outward(mir, [9.5, 20, 30]) }};
      console.log(JSON.stringify({{ left, mpfc, groups, temporal, cing, par, occ, r, pk, vox }}));
    """)
    r = json.loads(out)
    assert r["left"][:3] == ["Cornu ammonis (CA)", "Dentate gyrus", "Subiculum"] and len(r["left"]) == 10
    assert r["mpfc"][0] == "harvard-oxford-cort|25|R" and "harvard-oxford-cort|1|R" in r["mpfc"]
    assert "harvard-oxford-cort|3|R|ax<=20;y>=10" in r["mpfc"] and "harvard-oxford-cort|3|R|ax>20;y>=10" in r["mpfc"]
    assert r["groups"] == sorted(r["groups"]) and r["groups"][-1] == 5  # six groups, in order
    # Temporal: Harvard-Oxford lateral and ventral cortex, then the MTL subfields with the
    # Destrieux parahippocampal gyrus and collateral sulcus (not the HO hippocampus).
    assert {"harvard-oxford-cort|8|L", "juelich|9|L", "juelich|11|R", "destrieux2009|23|B", "destrieux2009|62|B"} <= set(r["temporal"])
    assert "harvard-oxford-sub|9|B" not in r["temporal"] and "destrieux2009|44|B" not in r["temporal"]
    assert r["cing"][:3] == ["harvard-oxford-cort|29|L", "harvard-oxford-cort|28|L", "harvard-oxford-cort|27|L"]
    assert "destrieux2009|10|B" in r["cing"]  # retrosplenial (Destrieux isthmus)
    assert r["par"] == sorted(r["par"]) and r["par"][-1] == 3  # four parietal groups
    assert r["occ"][:2] == ["harvard-oxford-cort|24|L", "harvard-oxford-cort|24|R"] and len(r["occ"]) == 16
    v = r["vox"]
    assert v["one"] == [8, 12, True, 9.5, 30.5] and v["two"] == [12, 20, True] and v["mir"] is True
    mean0, sd0, mean1, sd1 = r["r"]
    assert sd1 < sd0 / 3 and abs(mean1 - mean0) < 0.6  # smoother, same size
    assert r["pk"]["1"]["neg"] == -3 and r["pk"]["1"]["above"] == 1 and r["pk"]["1"]["negAt"] == [0, 0, 0]
    assert r["pk"]["2"]["pos"] == 4 and r["pk"]["2"]["above"] == 1 and r["pk"]["2"]["n"] == 1


def test_region_clip(tmp_path, monkeypatch):
    """atlas|value|side|clip cuts a region: "4" or "ax<=4" keeps |x| <= 4 mm, "ax>4" the
    rest, "y>=0" drops what lies behind y = 0; in the mask and the mesh."""
    from fastapi.testclient import TestClient

    from atlaslookup import server

    lab = np.zeros((11, 11, 11), np.int16)
    lab[:, 3:8, 3:8] = 1  # x from -10 to +10 mm (2 mm voxels)
    add_atlas("wide", "Wide", "MNI152NLin6Asym", {1: "slab"}, label_map=nib.Nifti1Image(lab, AFFINE_2MM),
              lateralize=True, atlases_dir=tmp_path)
    monkeypatch.setitem(server.ATLASES, "wide", Atlas(tmp_path / "wide"))
    c = TestClient(server.app)
    def xs(sel):
        img = nib.Nifti1Image.from_bytes(__import__("gzip").decompress(c.get("/api/regions/mask.nii.gz", params={"sel": sel}).content))
        ijk = np.argwhere(np.asarray(img.dataobj) > 0)
        return (ijk @ img.affine[:3, :3].T + img.affine[:3, 3])[:, 0]
    full, strip = xs("wide|1|L"), xs("wide|1|L|4")
    assert full.min() < -9 and strip.min() >= -4 and strip.max() < 0
    g = nib.GiftiImage.from_bytes(c.get("/api/regions/mesh.gii", params={"sel": "wide|1|L|4"}).content)
    assert g.agg_data("pointset")[:, 0].min() >= -5
    assert c.get("/api/regions/mesh.gii", params={"sel": "wide|1|L|0"}).status_code == 400
    assert c.get("/api/regions/mesh.gii", params={"sel": "wide|1|L|q<3"}).status_code == 400
    lateral = xs("wide|1|L|ax>4")
    assert lateral.max() <= -5 and lateral.min() < -9
    both = nib.Nifti1Image.from_bytes(__import__("gzip").decompress(
        c.get("/api/regions/mask.nii.gz", params={"sel": "wide|1|L|ax<=4;y>=0"}).content))
    ijk = np.argwhere(np.asarray(both.dataobj) > 0)
    mm = ijk @ both.affine[:3, :3].T + both.affine[:3, 3]
    assert mm[:, 1].min() >= 0 and np.abs(mm[:, 0]).max() <= 4
    assert c.get("/api/tracts/connections", params={"atlas": "x", "sel": "wide|1|L|4"}).status_code in (400, 404)


def test_js_region_search_browser_tree_and_projection():
    import json

    import atlaslookup

    static = Path(atlaslookup.__file__).parent / "static"
    out = _node(f"""
      import {{ matches }} from {str(static / "regionpicker.js")!r};
      import {{ buildTree, entries }} from {str(static / "browser.js")!r};
      import {{ volumeSampler, projectToVertices, parseMorph, morph, nearestVertex }} from {str(static / "viewer3d.js")!r};
      const m = [
        matches("medial orbitofrontal", "Left olfactory sulcus (medial orbital sulcus)"),
        matches("hippocampus", "Left Hippocampus"), matches("ifg", "Left Inferior Temporal Gyrus"),
        matches("ba 44", "Right Brodmann area 44"), matches("amygdala juelich", "Left Amygdala, laterobasal group", "Juelich Histological"),
      ];
      const tree = buildTree([{{ id: "S1/T1/a/spmT_0001.nii" }}, {{ id: "S1/T1/a/spmT_0002.nii" }},
                              {{ id: "S1/T1/b/spmT_0001.nii" }}, {{ id: "S2/spmT_0001.nii" }}]);
      const top = entries(tree).map((e) => e.node?.name ?? e.map.name);
      const t1 = entries(tree.dirs.get("S1").dirs.get("T1")).map((e) => e.kind + ":" + (e.node?.name ?? e.map.name));
      // 3x3x3 volume, 1 mm, origin -1: value 5 at the centre voxel (mm 0,0,0), -7 one voxel to the left.
      const img = new Float32Array(27); img[13] = 5; img[12] = -7;
      const s = volumeSampler({{ img, dims: [3, 3, 3], affine: [[1,0,0,-1],[0,1,0,-1],[0,0,1,-1],[0,0,0,1]] }});
      // A vertex at x=+1 with an outward normal +x sees 5 at depth 1 and -7 at depth 2 -> keeps -7 (largest |v|).
      const proj = projectToVertices(s, new Float32Array([1, 0, 0]), new Float32Array([1, 0, 0]), [0, 1, 2]);
      const lab = projectToVertices(s, new Float32Array([1, 0, 0]), new Float32Array([1, 0, 0]), [0, 1, 2], true);
      // Inflated-brain helpers: the morph file, the pial -> inflated blend, nearest vertex.
      const buf = new ArrayBuffer(8 + 4 * 3 * 2 + 4 * 2);
      new Uint32Array(buf, 0, 2).set([1, 2]);
      new Float32Array(buf, 8).set([0, 0, 0, 10, 10, 10, 0.25, 0.75]);
      const mo = parseMorph(buf);
      const mid = morph(new Float32Array([0, 0, 0, 0, 0, 0]), mo.target, 0.5);
      const near = nearestVertex(mid, [4, 5, 5]), nearR = nearestVertex(mid, [0, 0, 0], 1, 2);
      console.log(JSON.stringify({{ m, top, t1, proj: Array.from(proj), lab: Array.from(lab), out: s(9, 9, 9),
        mo: [mo.nLeft, mo.n, Array.from(mo.shade)], mid: Array.from(mid), near: [near.index, near.distance], nearR: nearR.index }}));
    """)
    r = json.loads(out)
    assert r["m"] == [True, True, False, True, True]
    assert r["top"] == ["S1", "S2"]
    assert r["t1"] == ["dir:a", "dir:b"]
    assert r["proj"] == [-7] and r["lab"] == [5] and r["out"] == 0
    assert r["mo"] == [1, 2, [0.25, 0.75]] and r["mid"] == [0, 0, 0, 5, 5, 5]
    assert r["near"] == [1, 1] and r["nearR"] == 1  # nearest within [1, 2) only


# --- version menu ---------------------------------------------------------------------

def test_versions_listing_and_switch(monkeypatch, tmp_path):
    """Releases are vX.Y.Z tags from 0.6.0 on, newest first; switching prepares a worktree
    for the tag and restarts with PYTHONPATH pointing at it (exec is faked here)."""
    from atlaslookup import versions

    tags = "v0.14.0\nv0.13.0\nv0.5.0\nv1.0.0-rc1\nsomething\nv0.6.0"
    fake_git = {("rev-parse", "--git-dir"): ".git",
                ("tag", "-l", "v*", "--sort=-v:refname"): tags}
    monkeypatch.setattr(versions, "_git", lambda *a: fake_git.get(a, "2026-10-29"))
    assert [r["tag"] for r in versions.releases()] == ["v0.14.0", "v0.13.0", "v0.6.0"]

    made, execs = [], []
    monkeypatch.setattr(versions, "_worktree", lambda tag: made.append(tag) or tmp_path / tag)

    class NowTimer:  # run the "exec" immediately, and record it instead of replacing pytest
        def __init__(self, _delay, fn): self.fn = fn
        def start(self): self.fn()
    monkeypatch.setattr(versions.threading, "Timer", NowTimer)
    monkeypatch.setattr(versions.os, "execve", lambda exe, argv, env: execs.append((argv, env)))

    versions.switch("v0.13.0", "127.0.0.1", 8765, "/data/results")
    argv, env = execs[-1]
    assert made == ["v0.13.0"] and env["PYTHONPATH"] == str(tmp_path / "v0.13.0" / "src")
    assert env["ATLASLOOKUP_RUNNING_TAG"] == "v0.13.0"
    assert argv[-6:] == ["--host", "127.0.0.1", "--port", "8765", "--results", "/data/results"]

    monkeypatch.setenv("PYTHONPATH", "/somewhere")
    versions.switch("dev", "127.0.0.1", 8765, None)
    argv, env = execs[-1]
    assert "PYTHONPATH" not in env and "ATLASLOOKUP_RUNNING_TAG" not in env and "--results" not in argv
    with pytest.raises(ValueError):
        versions.switch("v9.9.9", "127.0.0.1", 8765, None)


def test_version_switch_endpoint_guards(monkeypatch):
    from fastapi.testclient import TestClient
    from atlaslookup import server, versions

    c = TestClient(server.app)
    monkeypatch.delenv("ATLASLOOKUP_SERVE", raising=False)
    # Form posts (what another website could send without a preflight) are refused.
    assert c.post("/api/versions/switch", data={"to": "dev"}).status_code == 415
    # Not started through `atlaslookup serve`: nothing to restart.
    assert c.post("/api/versions/switch", json={"to": "dev"}).status_code == 409
    monkeypatch.setenv("ATLASLOOKUP_SERVE", '{"host": "127.0.0.1", "port": 8765, "results": null}')
    monkeypatch.setattr(versions, "available", lambda: True)
    monkeypatch.setattr(versions, "releases", lambda: [{"tag": "v0.14.0", "date": "2026-10-29"}])
    assert c.post("/api/versions/switch", json={"to": "v0.1.0"}).status_code == 404
    called = []
    monkeypatch.setattr(versions, "switch", lambda *a: called.append(a))
    assert c.post("/api/versions/switch", json={"to": "v0.14.0"}).json() == {"switching_to": "v0.14.0"}
    assert called == [("v0.14.0", "127.0.0.1", 8765, None)]


# --- white-matter tracts (synthetic; the real JHU/XTRACT come from `setup`) ----------

FSL_LIKE_2MM = np.array([[-2, 0, 0, 20], [0, 2, 0, -20], [0, 0, 2, -20], [0, 0, 0, 1]], float)  # mirrored x, as FSL


@pytest.fixture
def tract_world(tmp_path):
    """Two regions on the x axis (x -12..-8 and 8..12 mm) and three tracts: one bar
    joining them, one touching only the left region, one far away."""
    def x_slab(lo, hi, y=(-2, 2), z=(-2, 2)):
        m = np.zeros((21, 21, 21), bool)
        xs = 20 - 2 * np.arange(21)                       # x of voxel i (mirrored)
        ys = -20 + 2 * np.arange(21)
        m[np.ix_((xs >= lo) & (xs <= hi), (ys >= y[0]) & (ys <= y[1]), (ys >= z[0]) & (ys <= z[1]))] = True
        return m

    lab = np.zeros((21, 21, 21), np.int16)
    lab[x_slab(-12, -8)] = 1
    lab[x_slab(8, 12)] = 2
    roi = Atlas(add_atlas("roi", "ROI", "MNI152NLin6Asym", {1: "Westland", 2: "Eastland"},
                          label_map=nib.Nifti1Image(lab, FSL_LIKE_2MM), atlases_dir=tmp_path))
    prob = np.zeros((21, 21, 21, 3), np.uint8)
    prob[x_slab(-6, 6), 0] = 60                            # 2 mm from each region
    prob[x_slab(-6, -4, y=(4, 6)), 1] = 40                 # beside the left region only
    prob[x_slab(-4, 4, y=(16, 18)), 2] = 90                # far from both
    wm = Atlas(add_atlas("wm", "WM", "MNI152NLin6Asym", {1: "Bridge", 2: "Spur", 3: "Faraway"},
                         prob_map=nib.Nifti1Image(prob, FSL_LIKE_2MM), atlases_dir=tmp_path,
                         kind="white-matter", extra={"tract": True, "threshold": 25}))
    return roi, wm


def test_tract_connections(tract_world):
    from atlaslookup import tracts

    roi, wm = tract_world
    assert tracts.is_tract_atlas(wm) and not tracts.is_tract_atlas(roi)
    both = [(roi, 1, "B"), (roi, 2, "B")]
    d = tracts.connections(wm, both, threshold=25, distance_mm=3)
    assert d["regions"] == ["Westland", "Eastland"]
    by_name = {t["name"]: t for t in d["tracts"]}
    assert d["tracts"][0]["name"] == "Bridge" and by_name["Bridge"]["links"] == [[0, 1]]
    assert by_name["Spur"]["touches"] == [0] and by_name["Spur"]["links"] == []
    assert "Faraway" not in by_name
    assert all(c > 0 for c in by_name["Bridge"]["contacts"])
    # Too far at 0 mm, and below threshold at 70%.
    assert tracts.connections(wm, both, 25, 0)["tracts"] == []
    assert [t["name"] for t in tracts.connections(wm, both, 70, 3)["tracts"]] == []


def test_tract_mesh_faces_outward_on_mirrored_grid(tract_world):
    """FSL grids mirror x; the surface must still be wound outwards (positive volume)."""
    from atlaslookup import tracts

    _, wm = tract_world
    g = nib.GiftiImage.from_bytes(tracts.mesh_gifti(wm, 1, 25))
    v, f = g.agg_data("pointset"), g.agg_data("triangle")
    tri = v[f]
    volume = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6
    assert volume > 0
    assert -9 < v[:, 0].min() < -5 and 5 < v[:, 0].max() < 9  # the bar spans x -6..6 (+ half voxels)
    with pytest.raises(ValueError):
        tracts.mesh_gifti(wm, 1, 99)


def test_tracts_api(tract_world, monkeypatch):
    from fastapi.testclient import TestClient

    from atlaslookup import server

    roi, wm = tract_world
    monkeypatch.setattr(server, "ATLASES", {"roi": roi, "wm": wm})
    c = TestClient(server.app)
    listed = c.get("/api/tracts").json()
    assert [a["atlas"] for a in listed] == ["wm"] and {t["name"] for t in listed[0]["tracts"]} == {"Bridge", "Spur", "Faraway"}
    assert [a["atlas"] for a in c.get("/api/regions").json()] == ["roi"]  # tracts have their own list
    d = c.get("/api/tracts/connections", params={"atlas": "wm", "sel": "roi|1|B,roi|2|B"}).json()
    assert d["tracts"][0]["name"] == "Bridge"
    assert c.get("/api/tracts/connections", params={"atlas": "roi", "sel": "roi|1|B"}).status_code == 404
    assert c.get("/api/tracts/connections", params={"atlas": "wm", "sel": "nope"}).status_code == 400
    assert c.get("/api/tracts/mesh.gii", params={"atlas": "wm", "value": 1}).status_code == 200
    assert c.get("/api/tracts/mesh.gii", params={"atlas": "wm", "value": 9}).status_code == 404


def test_fsl_package_helpers(tmp_path):
    from atlaslookup.sources import _fsl_xml_names, _to_2mm

    xml = tmp_path / "a.xml"
    xml.write_text('<atlas><data><label index="0">Fornix  L</label><label index="1">Tract B</label></data></atlas>')
    assert _fsl_xml_names(xml, 1) == {1: "Fornix L", 2: "Tract B"}
    assert _fsl_xml_names(xml, 0) == {0: "Fornix L", 1: "Tract B"}
    aff = np.array([[-1, 0, 0, 90], [0, 1, 0, -126], [0, 0, 1, -72], [0, 0, 0, 1]], float)
    img = _to_2mm(nib.Nifti1Image(np.full((8, 8, 8, 2), 50, np.float32), aff))
    assert img.shape == (4, 4, 4, 2)
    assert np.allclose(img.affine[:3, :3], np.diag([-2, 2, 2])) and np.allclose(img.affine[:3, 3], aff[:3, 3])
    assert np.allclose(np.asarray(img.dataobj)[1:3, 1:3, 1:3], 50)  # interior keeps its value


def test_setup_skips_installed_atlases(tmp_path, monkeypatch):
    from atlaslookup import sources

    for i in ["harvard-oxford-cort", "harvard-oxford-sub", "juelich", "schaefer2018-400-7net", "destrieux2009",
              "talairach-ba", "talairach-gyrus", "jhu-tracts", "jhu-labels", "yeo2011-7networks",
              "at-pm-systems", "at-pm-regions"]:
        (tmp_path / "atlases" / i).mkdir(parents=True)
        (tmp_path / "atlases" / i / "atlas.json").write_text("{}")
    (tmp_path / "grids").mkdir()
    (tmp_path / "grids" / "mni-2mm-fsl.json").write_text("{}")
    for f in ["TEMPLATE_FILE", "MESH_FILE", "INFLATED_MESH_FILE", "INFLATED_MORPH_FILE"]:
        p = tmp_path / f
        p.write_text("x")
        monkeypatch.setattr(sources, f, p)
    monkeypatch.setattr(sources, "ATLASES_DIR", tmp_path / "atlases")
    monkeypatch.setattr(sources, "GRIDS_DIR", tmp_path / "grids")
    ran = []
    for name in ["import_harvard_oxford", "import_juelich", "import_schaefer", "import_destrieux",
                 "import_talairach", "import_white_matter", "import_schaefer_networks", "import_at_pm"]:
        monkeypatch.setattr(sources, name, lambda *a, _n=name, **k: ran.append(_n))
    sources.bootstrap()
    assert ran == ["import_white_matter"]  # xtract-hcp is missing, so only that step runs


def test_yeo_networks_merged_from_schaefer(tmp_path):
    from atlaslookup.sources import import_schaefer_networks

    lab = np.zeros((11, 11, 11), np.int16)
    lab[:5] = 1   # x < 0
    lab[6:] = 2   # x > 0
    lab[:5, :3] = 3
    names = {1: "7Networks_LH_Default_PFC_1", 2: "7Networks_RH_Cont_Par_1", 3: "7Networks_LH_Default_pCunPCC_2"}
    add_atlas("schaefer2018-400-7net", "Schaefer", "MNI152NLin6Asym", names,
              label_map=nib.Nifti1Image(lab, AFFINE_2MM), atlases_dir=tmp_path)
    import_schaefer_networks(atlases_dir=tmp_path)
    a = Atlas(tmp_path / "yeo2011-7networks")
    assert a.labels[7] == "Default mode network" and a.labels[6] == "Frontoparietal control network"
    data, _ = a.mni_labels
    assert set(np.unique(data[:5]).tolist()) == {7}       # both Default parcels merged
    assert set(np.unique(data[6:]).tolist()) == {6}
    assert a.lookup([-6, 0, 0])["label"]["name"] == "Left Default mode network"


def test_network_synonyms():
    import subprocess

    js = Path(__file__).parents[1] / "src/atlaslookup/static/regionpicker.js"
    code = (f'import {{ matches }} from "{js.as_uri()}";'
            'console.log(JSON.stringify([matches("dmn", "Left Default mode network"), '
            'matches("fpn", "Right Frontoparietal control network"), matches("dmn", "Left Visual network"), '
            'matches("pmat", "Left Posterior medial (PM) system"), matches("rsc", "Right PM · Retrosplenial cortex")]));')
    try:
        out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=20)
    except FileNotFoundError:
        pytest.skip("node not installed")
    assert out.stdout.strip() == "[true,true,false,true,true]", out.stderr


def test_at_pm_systems_from_installed_atlases(tmp_path):
    from atlaslookup.sources import AT_PM_SOURCES, import_at_pm

    def stub(atlas_id, file, voxels):  # one 11^3 atlas with the given {value: index slice}
        lab = np.zeros((11, 11, 11), np.int16)
        for value, sl in voxels.items():
            lab[sl] = value
        img = nib.Nifti1Image(lab, AFFINE_2MM)
        if file == "label_map.nii.gz":
            add_atlas(atlas_id, atlas_id, "MNI152NLin6Asym", {v: f"r{v}" for v in voxels} or {1: "x"},
                      label_map=img, atlases_dir=tmp_path)
        else:
            nib.save(img, str(tmp_path / atlas_id / file))

    stub("harvard-oxford-cort", "label_map.nii.gz", {34: np.s_[:5, 0], 31: np.s_[6:, 0], 30: np.s_[6:, 1]})
    stub("harvard-oxford-sub", "label_map.nii.gz", {9: np.s_[:5, 2], 20: np.s_[6:, 2]})
    stub("destrieux2009", "label_map.nii.gz", {85: np.s_[6:, 1, :3]})  # retrosplenial wins over PCC
    stub("talairach-ba", "label_map.nii.gz", {})
    stub("talairach-ba", "overlay_map_mni.nii.gz", {52: np.s_[:5, 3]})
    assert sorted(p.name for p in tmp_path.iterdir()) == AT_PM_SOURCES
    import_at_pm(atlases_dir=tmp_path)

    sys_ = Atlas(tmp_path / "at-pm-systems")
    assert sys_.labels == {1: "Anterior temporal (AT) system", 2: "Posterior medial (PM) system",
                           3: "Hippocampus (meets both systems)"}
    data, _ = sys_.mni_labels
    assert set(np.unique(data[:5, 0]).tolist()) == {1}      # perirhinal -> AT
    assert set(np.unique(data[6:, 0]).tolist()) == {2}      # precuneus -> PM
    assert set(np.unique(data[:5, 3]).tolist()) == {2}      # anterior thalamus -> PM
    assert set(np.unique(data[:5, 2]).tolist()) == {3}      # hippocampus
    assert set(np.unique(data[6:, 2]).tolist()) == {1}      # amygdala -> AT

    parts = Atlas(tmp_path / "at-pm-regions")
    d, _ = parts.mni_labels
    assert parts.labels[d[8, 1, 0]] == "PM · Retrosplenial cortex (cingulate isthmus)"
    assert parts.labels[d[8, 1, 5]] == "PM · Posterior cingulate cortex"
    assert parts.lookup([-6, -10, -10])["label"]["name"].startswith("Left AT · Perirhinal")


def test_zero_nan_for_display():
    """static/overlays.js: SPM's NaN (outside the mask) becomes 0 before display, so the
    box around the brain is not painted in full colour; integer images are untouched."""
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup

    js = Path(atlaslookup.__file__).parent / "static" / "overlays.js"
    script = (f"import {{ zeroNaN }} from {str(js)!r};"
              "const f = {img: new Float32Array([NaN, 1.5, NaN, -2])};"
              "const i = {img: new Int16Array([0, 3])};"
              "console.log(JSON.stringify([zeroNaN(f), Array.from(f.img), zeroNaN(i), zeroNaN(null)]));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[2,[0,1.5,0,-2],0,0]"


def test_k_removes_the_same_clusters_on_the_slices_as_in_the_table(tmp_path):
    """static/overlays.js dropSmallClusters (what the viewer shows) keeps exactly the
    voxels of the clusters the server lists (18-connectivity, per sign, size >= k)."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup
    from atlaslookup.results import Results

    rng = np.random.default_rng(0)
    d = rng.normal(0, 1.6, (14, 12, 10)).astype(np.float32)
    d[0, 0, 0] = np.nan
    img = nib.Nifti1Image(d, np.diag([2.0, 2, 2, 1]))
    img.header["descrip"] = b"SPM{T_[20.0]} - c"
    img.to_filename(str(tmp_path / "spmT_0001.nii"))
    r = Results(tmp_path)
    js = Path(atlaslookup.__file__).parent / "static" / "overlays.js"
    flat = np.nan_to_num(d).ravel(order="F").tolist()  # NiiVue's order: x fastest
    for thr, sign, k in [(2.0, "both", 3), (2.5, "pos", 2), (1.5, "neg", 6)]:
        found, labs = r._found("spmT_0001.nii", thr, sign, k)
        keep = np.zeros(d.shape, bool)
        for c in found:
            keep |= labs[c["_key"][0]] == c["_key"][1]
        script = (f"import {{ dropSmallClusters }} from {str(js)!r};"
                  f"const img = new Float32Array({json.dumps(flat)});"
                  f"dropSmallClusters(img, {list(d.shape)}, {thr}, {json.dumps(sign)}, {k});"
                  "console.log(JSON.stringify(Array.from(img)));")
        out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
        assert out.returncode == 0, out.stderr
        shown = np.array(json.loads(out.stdout), np.float32).reshape(d.shape, order="F")
        t = np.nan_to_num(d)
        supra = (t >= thr) if sign == "pos" else (t <= -thr) if sign == "neg" else (np.abs(t) >= thr)
        assert keep.any() and (supra & ~keep).any()          # the case is not trivial
        assert np.array_equal(supra & (shown != 0), keep)    # same clusters survive
        assert np.array_equal(shown[~supra], t[~supra])      # nothing else is touched


def test_imported_map_clusters_and_peaks_match_the_server(tmp_path):
    """static/overlays.js findClusters / clusterPeak (an imported map's cluster table and
    Local / Global peak, computed in the browser) give the server's clusters, order and
    peaks for the same file, on a grid with x flipped."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    from scipy import ndimage

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup
    from atlaslookup.results import Results

    rng = np.random.default_rng(1)
    d = (ndimage.gaussian_filter(rng.standard_normal((30, 36, 28)), 1.5) * 12).astype(np.float32)
    d[3, 4, 5] = d[3, 4, 6] = 9.0  # a tied peak: the server's (numpy's) order decides
    aff = np.array([[-3, 0, 0, 45], [0, 3, 0, -63], [0, 0, 3, -36], [0, 0, 0, 1]], float)
    img = nib.Nifti1Image(d, aff)
    img.header["descrip"] = b"SPM{T_[20.0]} - c"
    img.to_filename(str(tmp_path / "spmT_0001.nii"))
    r = Results(tmp_path)
    points = [[-39, 9, 33], [20, -10, 5], [-30, 10, -5], [10, 10, 10], [-12, -30, 0], [0, 36, -36]]
    cases = [(2.0, "both", 1), (2.0, "both", 5), (2.5, "pos", 3), (1.8, "neg", 6)]
    want = []
    for thr, sign, k in cases:
        cl = r.clusters("spmT_0001.nii", thr, sign, k, limit=10**6)["clusters"]
        pk = [r.peak("spmT_0001.nii", mm, thr, sign, k, kind) for mm in points for kind in ("local", "global")]
        want.append({"clusters": [[c["sign"], c["voxels"], c["peak_mm"], c["peak_t"]] for c in cl],
                     "peaks": [p and [p["cluster"], p["mm"]] for p in pk]})
    js = Path(atlaslookup.__file__).parent / "static" / "overlays.js"
    script = (f"import {{ findClusters, clusterPeak, vox2mm, mm2vox }} from {str(js)!r};"
              f"const img = new Float32Array({json.dumps(d.ravel(order='F').tolist())}), dims = {list(d.shape)};"
              f"const aff = {json.dumps(aff.tolist())}, pts = {json.dumps(points)};"
              "const xyz = (i) => [i % dims[0], ((i / dims[0]) | 0) % dims[1], (i / (dims[0] * dims[1])) | 0];"
              "const mm = (i) => vox2mm(aff, xyz(i)).map((v) => Math.round(v * 10) / 10);"
              f"console.log(JSON.stringify({json.dumps(cases)}.map(([thr, sign, k]) => {{"
              "  const f = findClusters(img, dims, thr, sign, k);"
              "  return { clusters: f.clusters.map((c) => [c.sign, c.voxels, mm(c.peak), +c.peakT.toFixed(3)]),"
              "           peaks: pts.flatMap((p) => ['local', 'global'].map((kind) => {"
              "             const q = clusterPeak(f, img, dims, aff, mm2vox(aff, p), kind); return q && [q.cluster, mm(q.peak)]; })) };"
              "})));")
    # The map is too big for a command line: node reads the script from stdin.
    out = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    for g, w in zip(got, want):
        assert g["clusters"] == w["clusters"]
        assert g["peaks"] == w["peaks"]
    assert any(p for w in want for p in w["peaks"]) and any(p is None for w in want for p in w["peaks"])


def test_peak_labels_route(toy_atlas, monkeypatch):
    """POST /api/peaks/labels: the regions at a list of points (JSON only)."""
    from fastapi.testclient import TestClient
    from atlaslookup import server
    aid = toy_atlas.manifest.id
    monkeypatch.setattr(server, "ATLASES", {aid: toy_atlas})
    monkeypatch.setattr(server, "PEAK_ATLASES", [aid])
    c = TestClient(server.app)
    r = c.post("/api/peaks/labels", json={"points": [[0, 0, 0], [1.5, 2, -3]], "set": "table"})
    assert r.status_code == 200
    body = r.json()
    assert [a["id"] for a in body["atlases"]] == [aid]
    assert body["labels"][0][aid] and len(body["labels"]) == 2
    assert c.post("/api/peaks/labels", content=b"points", headers={"Content-Type": "text/plain"}).status_code == 415
    assert c.post("/api/peaks/labels", json={"points": [[0, 0]]}).status_code == 422


def test_choose_results_folder(results_dir, tmp_path, monkeypatch):
    """The UI can list folder names anywhere and switch the results folder; maps are still
    read only inside the chosen folder, and cross-site posts are refused."""
    import json

    from fastapi.testclient import TestClient
    from atlaslookup import results, server
    from atlaslookup.results import Results

    settings = tmp_path / "settings" / "settings.json"
    monkeypatch.setattr(results, "SETTINGS_FILE", settings)
    monkeypatch.setattr(server, "RESULTS", Results(results_dir / "modelB"))
    c = TestClient(server.app)

    up = c.get("/api/folders", params={"path": str(results_dir / "modelB")}).json()
    assert up["dirs"] == ["sub"] and up["maps_here"] == 0
    top = c.get("/api/folders", params={"path": up["parent"]}).json()
    assert {"modelA", "modelB"} <= set(top["dirs"]) and "notes.txt" not in top["dirs"]
    assert c.get("/api/folders", params={"path": str(results_dir / "nope")}).status_code == 404

    assert c.post("/api/results/folder", content=json.dumps({"path": str(results_dir)}),
                  headers={"content-type": "text/plain"}).status_code == 415
    assert c.post("/api/results/folder", json={"path": str(results_dir / "nope")}).status_code == 400
    r = c.post("/api/results/folder", json={"path": str(results_dir)}).json()
    assert {m["id"] for m in r["maps"]} == {"modelA/spmT_0001.nii", "modelB/sub/spmT_0001.nii"}
    assert c.get("/api/results/file/modelA/spmT_0001.nii").status_code == 200
    assert c.get("/api/results/file/modelA/notes.txt").status_code == 404
    assert json.loads(settings.read_text())["results_dir"] == str(results_dir.resolve())


def test_default_colormaps_are_hot_and_cold():
    """static/overlays.js: hot / cold are the defaults, and "cold" mirrors NiiVue's hot
    (red and blue swapped), so the two signs read as one scale."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node not installed")
    import atlaslookup

    js = Path(atlaslookup.__file__).parent / "static" / "overlays.js"
    script = (f"import {{ DEFAULT_CMAP, DEFAULT_CMAP_NEG, POS_MAPS, NEG_MAPS, addColdColormap }} from {str(js)!r};"
              "const added = {}; const nv = { colormaps: () => Object.keys(added), addColormap: (n, c) => (added[n] = c) };"
              "addColdColormap(nv); addColdColormap(nv);"
              "console.log(JSON.stringify([DEFAULT_CMAP, DEFAULT_CMAP_NEG, POS_MAPS.includes('hot'), NEG_MAPS.includes('cold'), added]));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    pos, neg, has_hot, has_cold, added = json.loads(out.stdout)
    assert (pos, neg, has_hot, has_cold) == ("hot", "cold", True, True)
    cold = added["cold"]  # NiiVue's hot: R [3,255,255,255], G [0,0,255,255], B [0,0,0,255]
    assert (cold["R"], cold["G"], cold["B"]) == ([0, 0, 0, 255], [0, 0, 255, 255], [3, 255, 255, 255])
    assert list(added) == ["cold"]  # registering twice is harmless
