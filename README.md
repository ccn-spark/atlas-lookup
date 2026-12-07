# Atlas Lookup

Which brain region is this coordinate in? Type an MNI coordinate (or a voxel
index from your SPM images), or click on the brain, and see the answer from
several atlases at once. You can also load your own SPM T maps and get a
labelled cluster table. A quiz mode helps you learn the regions.

- **Lookup:** Harvard-Oxford (cortical and subcortical), Juelich
  cytoarchitecture, Brodmann areas, gyri **and sulci** (Destrieux),
  resting-state networks (Schaefer 2018) and **white-matter tracts** (JHU,
  XTRACT), side by side. You also get
  probabilities and a "what's within N mm" readout for borderline points.
- **Viewer:** axial, coronal and sagittal slices of the MNI template. Click to
  look up a point, and overlay any atlas (Atlas overlay, in the left sidebar). Each slice shows its coordinate, the
  crosshair can be hidden, and the **camera** button saves the slices as a PNG.
- **3D:** a second tab renders the brain in 3D (solid surface, see-through
  **glass brain**, or **mesh brain** with your results painted on the cortex),
  showing the same overlays and results as the slices. A **Regions** window
  picks regions to show as solid shapes, optionally showing results only
  inside them, and lists the **white-matter tracts that connect them**, which
  you can draw in 3D.
- **Your stat maps:** point it at a folder of SPM T maps (any `.nii` / `.nii.gz`) to get a
  thresholded overlay, T and p at any point, and a cluster/peak table labelled
  by region. The maps are only read, never copied anywhere.
- **Local overlays:** drop any NIfTI stat map from your computer on the brain.
  Threshold each one by T or p, pick colormaps, and choose which map is in
  front; everything updates as you drag. Files are read in the browser and
  never uploaded.
- **Quiz:** find regions on the brain or name the highlighted one. Regions you
  miss come back more often, and progress is broken down by brain division.
- **Your own atlases:** add any parcellation from a paper with one command.

## Install

You need Python 3.10 or newer. [pipx](https://pipx.pypa.io) is the easiest
way to install a command-line app:

```bash
pipx install git+https://github.com/ccn-spark/atlas-lookup
```

Or with pip, ideally in a virtual environment:

```bash
pip install git+https://github.com/ccn-spark/atlas-lookup
```

**Windows:** install [Python](https://www.python.org/downloads/) (tick *Add
python.exe to PATH*) and [Git](https://git-scm.com/download/win), then in
PowerShell:

```powershell
py -m pip install --user pipx
py -m pipx ensurepath
```

Open a new PowerShell window and run the `pipx install` line above.

**Let Claude do it:** paste the prompt in [install_prompt.md](install_prompt.md) into
Claude Code, on any system. It finds out whether and how the app is already installed,
updates it from this repository (or asks where to install it if there is none), downloads
the data and shows you the app running. Use the same prompt again to update.

## Start

```bash
atlaslookup
```

`lookup` is a shorter name for the same command (`lookup`, `lookup query -44 18 24`, ...).
Use `--port` to run on another port, e.g. `lookup serve --port 8770 --open`.

The app opens in your browser at http://127.0.0.1:8765. The first run
downloads the atlases (about 100 MB, one time). If the app is already running,
the command just opens the browser. Stop it with Ctrl+C.

Your data lives in `~/.atlaslookup`; set `ATLASLOOKUP_HOME` to use another
folder. It holds the atlases, voxel grids, the viewer template, your
settings and the images saved with the **camera** button (in `image/`). Nothing is stored inside the installed package. Run `atlaslookup info`
to see what's there.

## Looking up coordinates

- **MNI mm:** type x, y, z, or click a slice.
- **Voxel indices:** register the grid your images use once, then choose it
  under *Reference grid*. Indices are **1-based** by default, as in SPM/MATLAB;
  switch to 0-based for FSL/nibabel.

  ```bash
  atlaslookup add-grid my-3mm /path/to/any/image/on/that/grid.nii --name "My 3 mm grid" --space MNI152NLin2009cAsym
  ```

- **From the terminal:**

  ```bash
  atlaslookup query -44 18 24
  atlaslookup query 12 45 35 --voxel --grid my-3mm
  ```

  For a stat map's clusters from the terminal: `atlaslookup maps`, then
  `atlaslookup clusters <map> --threshold 3 --k 5` (add `--csv` for a file).

In the viewer, each slice shows its coordinate in the bottom-left corner (z
for axial, y for coronal, x for sagittal; k, j, i in voxel mode). Untick
**Crosshair** to hide the red lines. Each stat overlay gets a colour bar under
the slices, from the threshold to its strongest value, in T or in p (one-sided,
uncorrected) as you thresholded it, with separate + and − bars. Type into the
boxes at either end to set the minimum (the threshold) or the maximum of the
colour range; **auto** resets the maximum to the strongest value in the map. The **camera** button saves
the three slices and the colour bars (each with the path of its map) as one PNG,
always 2400 × 1000 px, in `~/.atlaslookup/image/`, named by the date and time (e.g.
`2026-10-28_09-19-20.png`), and opens that folder in Finder (Explorer on
Windows) with the new image selected. Next to it, `2026-10-28_09-19-20_anat.png`
shows the same slices with no overlays (the template brain only), for figures.
Both have a transparent background (the black around the brain is removed), and their
text is white with a dark outline, so they sit on light or dark slides. The crosshair and
the orientation letters (A, P, S, ...) are left out of captures; the view on screen keeps them.

Each atlas card shows the label at that voxel, the probabilities (for
probabilistic atlases), the share of each region within the chosen radius, and
the nearest label if the point lands in a gap. The URL updates with each
lookup, so a link reproduces the query.

## 3D view

Switch the viewer from **Slices** to **3D**. It shows whatever is on the slices:
the atlas overlay, the stat map from your results folder, and any local NIfTI
layers. Changing a threshold, sign or colour on the slices updates the 3D view
straight away.

- **Surface:** the MNI template rendered as a solid brain, with overlays on its
  surface.
- **Glass brain:** a see-through cortical surface with the overlays drawn as
  solid blobs inside, so deep effects are visible. The surface is fsaverage5 (cortex only, no cerebellum or
  brainstem), which lines up with MNI152 to within a few mm.
- **Mesh brain:** the same cortical surface, opaque, with each overlay
  projected onto it: every point takes the strongest value up to 4 mm beneath
  it, using the overlay's own threshold and colours. Only the cortex is shown,
  so subcortical and cerebellar results don't appear in this style. The
  projection runs in your browser, so local overlays still aren't uploaded.
- **Inflated:** the cortex inflated, so results hidden inside sulci show. It is
  fsaverage6 (~41k points per hemisphere), shaded by sulcal depth (dark = sulci,
  light = gyri), with the hemispheres set apart. Results and cortical regions are
  sampled at the folded (pial) cortex, as in Mesh brain, then drawn where each
  point sits on the inflated surface.
  - **Inflation** (0–100 %) morphs between the folded and the inflated cortex, so
    you can watch a blob come out of its sulcus.
  - **Both / Left / Right** shows one hemisphere on its own: view a left hemisphere
    from **R** to see its medial side.
  - **Click** the inflated brain to look up that point (its position on the folded
    cortex); the slice crosshair is shown at the nearest point of the surface.
  - Tracts and region shapes are hidden here; chosen cortical regions are painted on.
  - Needs `atlaslookup setup` once (installs from before 0.18 just run it again): it
    downloads fsaverage6 from OSF through nilearn (~8 MB).
  - fsaverage lines up with MNI152 only to within a few mm, and values come from the
    volume: this is for looking, not a surface-based analysis.
- **Focus ▾:** one part of the brain on its own (PFC, Parietal, Cingulate, Temporal,
  Occipital),
  zoomed in and rotating around it. Each structure is a faint tint with a solid outline in its own colour.
  - **Blobs** (default): the front map's voxels past its threshold, inside the shown
    structures, drawn as smoothed solid shapes at their real depth (warm for positive,
    blue for negative, the map's colours painted on). Hiding a structure hides its
    blobs too.
  - **Surface**: every map painted on the structures' surfaces instead (the strongest
    value up to 3 mm inside), as before 0.19.6. Deeper results don't show this way,
    which is why Blobs is the default.
  - Each focus shows one set of structures (Harvard-Oxford; the MTL as Juelich
    subfields), in groups (tables below).
  - **Both / Left / Right** shows one hemisphere on its own: view a left hemisphere
    from **R** to see its medial side.
  - **Click** the inflated brain to look up that point (its position on the folded
    cortex); the slice crosshair is shown at the nearest point of the surface.
  - Tracts and region shapes are hidden here; chosen cortical regions are painted on.
  - Needs `atlaslookup setup` once (installs from before 0.18 just run it again): it
    downloads fsaverage6 from OSF through nilearn (~8 MB).
  - fsaverage lines up with MNI152 only to within a few mm, and values come from the
    volume: this is for looking, not a surface-based analysis.
- **Focus ▾:** one part of the brain on its own (PFC, Parietal, Cingulate, Temporal,
  Occipital),
  zoomed in and rotating around it. Each structure is a faint tint with a solid outline in its own colour.
  - **Blobs** (default): the front map's voxels past its threshold, inside the shown
    structures, drawn as smoothed solid shapes at their real depth (warm for positive,
    blue for negative, the map's colours painted on). Hiding a structure hides its
    blobs too.
  - **Surface**: every map painted on the structures' surfaces instead (the strongest
    value up to 3 mm inside), as before 0.19.6. Deeper results don't show this way,
    which is why Blobs is the default.
  - Each focus has a coarse level (**Structures**, mostly Harvard-Oxford) and a fine
    one (**Gyri & sulci**, Destrieux), in groups (tables below).
  - **Both / Left / Right**, **Hue / Gray** (Gray draws every structure in one grey,
    so only the results are in colour; remembered for every focus), **Fill** (how
    see-through each structure is), and the usual L R A P S I views.
  - The legend lists each structure with the peak positive / negative value inside
    its whole volume (of the front-most map on the slices) and how many mm³ pass that
    map's threshold. Click a peak, or a structure, to look the point up.
  - Pick another style (Surface, Glass, Mesh, Inflated) to leave focus.
- **Focus ▾ → PFC:** the prefrontal cortex, in six groups:

  | Group | Structures (Harvard-Oxford) |
  |---|---|
  | Ventromedial PFC | frontal medial cortex, subcallosal cortex |
  | Dorsomedial PFC & ACC | anterior cingulate, paracingulate, SFG medial part |
  | Orbitofrontal (lateral / central) | frontal orbital cortex |
  | Dorsolateral PFC | middle frontal gyrus, SFG lateral part |
  | Ventrolateral PFC | IFG pars triangularis and opercularis, frontal operculum |
  | Frontopolar | frontal pole |

  The superior and middle frontal gyri stop at y = +10 mm, leaving out premotor
  cortex; the superior frontal gyrus is split at |x| = 20 mm into its medial and
  lateral parts.
- **Focus ▾ → Parietal, Cingulate, Temporal, Occipital:**

  | Focus | Group | Structures |
  |---|---|---|
  | Parietal | Superior parietal | superior parietal lobule |
  | | Inferior parietal | supramarginal gyrus (anterior, posterior), angular gyrus |
  | | Medial parietal | precuneus |
  | | Somatosensory | postcentral gyrus, parietal operculum |
  | Cingulate | Anterior cingulate | anterior cingulate, paracingulate, subcallosal cortex |
  | | Posterior cingulate | posterior cingulate, retrosplenial cortex (Destrieux isthmus) |
  | Temporal | Temporal pole | temporal pole |
  | | Superior temporal | STG (anterior, posterior), planum polare, Heschl's gyrus, planum temporale |
  | | Middle temporal | MTG (anterior, posterior, temporo-occipital) |
  | | Inferior temporal | ITG (anterior, posterior, temporo-occipital) |
  | | Ventral temporal | temporal fusiform (anterior, posterior), temporo-occipital fusiform |
  | | Hippocampal formation | Juelich cornu ammonis, dentate gyrus, subiculum, hippocampal-amygdaloid transition area |
  | | Parahippocampal region | Juelich entorhinal cortex, Destrieux parahippocampal gyrus and collateral sulcus (perirhinal cortex) |
  | | Amygdala | Juelich centromedial, laterobasal, superficial groups |
  | Occipital | Medial occipital | intracalcarine, supracalcarine cortex, cuneus, lingual gyrus |
  | | Lateral occipital | lateral occipital cortex (superior, inferior) |
  | | Ventral occipital | occipital fusiform gyrus |
  | | Occipital pole | occipital pole |

  The Juelich hippocampal and amygdala maps are 2 mm maximum-probability maps, so they
  are coarse, and some sit inside others (lower **Fill** or untick CA to see the dentate
  gyrus). For the MTL alone, untick the lateral groups, or fold them. Hiding a structure
  hides it in every focus that has it (the ACC in PFC and Cingulate, say).
- **Groups (every focus):** the legend lists structures under their group (the tables
  above). Tick a group to show or hide all of it, or single structures within it (the
  group's box is half-ticked when only some show); ▾ folds a group. A group's row shows
  its strongest values and total mm³ past the threshold.
- **Regions…** opens the side panel's Regions tab to pick regions from any atlas. Search by name
  (common abbreviations like OFC, IFG, ACC work). Each chosen region is drawn
  as a solid shape in its own colour, and in Mesh brain painted onto the
  cortex. They are also painted, half see-through, on the 2D slices (over the
  atlas overlay, under your stat maps). Tick **Show results only inside these regions** to hide everything
  else; the regions then turn see-through so you can see the results inside.
  Deep regions (hippocampus, amygdala) are clearest in Glass brain.
- **Connecting tracts** (under the chosen regions, same tab) lists the
  white-matter tracts whose core passes near your regions. With one region
  (say the hippocampus) you get the tracts touching it (cingulum, fornix, ...);
  with several you also see which pairs each tract links (e.g. uncinate:
  amygdala ↔ orbitofrontal cortex). Tick a tract to draw it in 3D. Choose the
  atlas (**XTRACT HCP**, 60 tracts, or **JHU**, 20), the core threshold (% of
  subjects with the tract there; XTRACT 25 %, JHU 10 % by default) and how
  close it must come (mm). With no regions chosen it lists every tract. Click
  the **Connecting tracts** header to fold it down to the bottom of the tab.
  This is atlas-based proximity, not tractography of your own data:
  population tracts often stop short of the cortex (hence the distance), and
  bundles that merely pass nearby are listed too. Two regions that touch each
  other (hippocampus and amygdala) will share most of their nearby tracts.
- **Brain transparency** (0-100 %) fades the brain in whichever style is
  showing, so overlays and regions inside show through: 0 % is solid, 100 %
  invisible. Each style remembers its own setting (Glass starts at 75 %).
- **Camera:** drag to rotate, scroll to zoom. **L R A P S I** jump to the
  left, right, front, back, top and bottom views.
- **Crosshair and capture:** the slice crosshair is shown in 3D too (the
  Crosshair checkbox applies to both). The **camera** button saves the 3D view with its
  colour bars, at the same size as slice captures.

To look up a point, click on the slices; clicks in 3D only rotate. The app
remembers which tab and style you used last. The quiz always uses the slices.

## Your SPM T maps

```bash
atlaslookup set-results /path/to/your/results
```

The folder is searched recursively for `.nii` / `.nii.gz` files, renamed ones
included (e.g. `Rank5_spmT_0001.nii`); 4D files are left out. T and p values
need an SPM T header (`SPM{T_[df]}`): for other maps (e.g. TFCE or pTFCE maps)
the threshold applies to the map's own values and no p values are shown. Its path is stored
in `~/.atlaslookup/settings.json`, outside any repository, so it's safe to keep
results out of version control. For one run you can use
`atlaslookup serve --results DIR` instead.

In the app, click **▦ Open map…** above the viewer. It opens the side panel's
Results tab, a Finder-style column browser of your results folder: click
through the folders, see a map's contrast, df and grid below, and double-click
(or press **Show**) to display it. Arrow keys and Enter work as in Finder.
**Change folder…** picks another results folder: go up with **↑**, click into
folders or type a path, then **Use this folder** (saved like `set-results`).

Each map you show is added to the **Stat maps** list under the viewer, so you
can overlay several: tick or untick a map to show or hide it, set its own
opacity, or ✕ to close it. Click a map's name to make it active; the T-value
range controls (T ≥, sign, k ≥), the cluster table and the T at the crosshair
follow the active map. The small **t-table** next to Crosshair gives the
critical T, one- and two-tailed, for p = .05, .01, .005 and .001 at the df you type.

**Left sidebar.** The lookup form, atlas overlay, atlas list and history (or
the quiz setup) sit in a sidebar on the left that stays in view as you scroll.
The sidebar button next to the title hides it to give the viewer the full
width, and shows it again; the app remembers which.

**Side panel.** Results and Regions live in a panel docked on the right, like a
code editor's side bar: the page narrows to make room, so the viewer stays
visible and usable. Drag its left edge to resize it; **»** or Esc collapses it
to a slim rail on the right edge, and the rail's buttons bring it back. Its
state, tab and width are remembered. When little room is left beside it, the
page switches to one column with the viewer on top.

- **Overlay:** thresholded at **T ≥** your value; both signs or one sign only.
  Each map's row has a colormap for each sign (**hot** for positive and **cold** for
  negative by default; remembered per map). Type a **label** in a map's row to tell
  maps with the same file name apart: it names the map's colour bars in camera-button
  captures. Labels are not saved; they are gone when you close the page. **Opacity** sets how see-through it is (remembered,
  and applied in the 3D view too). The equivalent p is shown, using the df from the SPM
  header.
- **Readout:** T and p at whatever point you click. Coordinates are rounded to whole
  mm (clicks, drags, typed values, peaks, table rows), and the crosshair snaps to
  them; tick **Decimal coordinates** under
  x, y, z to keep decimals.
- **Clusters:** clusters use 18-connectivity, as in SPM, with a minimum size
  **k** (in voxels of the map, in 3D: a large cluster can look small on one slice).
  The table lists each peak with Harvard-Oxford, Juelich and Brodmann
  labels; click a row to jump to it.
- **Peaks:** **Local peak** climbs from the crosshair to the nearest local maximum
  of its cluster; **Global peak** goes to the cluster's strongest voxel. Both show
  the MNI coordinate, T and p (one-sided, uncorrected). They look in the shown maps
  (active map first) and make the map whose cluster contains the crosshair active. A point up to 2 voxels
  outside a cluster (the smoothed display spills colour past its edge) counts as that cluster.
- **Save CSV** (in the cluster table) downloads every cluster at the current T,
  sign (+, − or both) and k: cluster, sign, peak x, y, z, T, p, k (voxels),
  volume, side (L/R) and the region at the peak in several atlases (with its
  probability where the atlas has one). The settings are in `#` comment lines at
  the top (pandas: `read_csv(path, comment="#")`).

### Local overlays

Click **⤓ Import new map…** (right of **Open map…**), or drop `.nii` / `.nii.gz`
files on the brain) to overlay any stat map from your computer, inside the
results folder or not. The file is read by your browser and never uploaded,
not even to the local server (only cluster peak coordinates are, to name their regions). It should be in MNI space.

- **Threshold** as **T ≥** or **p <**, with a live slider. p is converted to T
  with the df from the SPM header (`SPM{T_[df]}`) or the NIfTI t-test intent;
  if the file has neither, type the df in.
- **Sign** (both, positive, negative), a **colormap** for each sign, and
  **opacity**. Voxels below threshold are transparent.
- **Order:** the top of the list is drawn in front. Use ⤒ / ▲ / ▼ to change it,
  or untick a layer to hide it.
- Each layer shows its value (and p) at the crosshair.
- **Clusters and peaks**, as for a results-folder map: **k ≥** sets the minimum
  cluster size (smaller clusters leave the picture and the table); **Local peak** /
  **Global peak** go to the peaks of the cluster at the crosshair; the layer's
  cluster table (top 50, 18-connectivity as in SPM, **Hide/Show clusters**) labels
  each peak by region, and **Save CSV** saves every cluster. The clusters are found
  in the browser; only the peak coordinates go to the local server, to look up
  their regions.

p values are **uncorrected, one-sided**. Use SPM for FWE/FDR inference; this
is for finding your way around the map. The server only listens on 127.0.0.1,
so your maps aren't reachable from other machines.

## Quiz and progress

Click **🧠 Quiz me!** (top right) to practise Harvard-Oxford, Juelich and Brodmann regions;
**↩ Back to lookup** returns.

- **Find it:** click to move the crosshair, then press Submit (↵).
- **Name it:** type the highlighted region. Suggestions appear as you type,
  typos are tolerated, and IFG/STG-style abbreviations work.

In quiz mode, **Progress** (next to Back to lookup) shows what you've mastered per brain division, and **Practise**
focuses the quiz on one division. Quiz history is kept in your browser.

## Adding an atlas from a paper

```bash
atlaslookup add --id glasser2016 --name "HCP-MMP1 (Glasser 2016)" \
    --map MMP_in_MNI.nii.gz --labels MMP_labels.txt \
    --space MNI152NLin2009cAsym --kind functional \
    --citation "Glasser et al. (2016) Nature 536:171-178" --doi 10.1038/nature18933
```

Then restart the app.

- **Maps:** `--map` takes a 3D integer parcellation. `--prob` takes 4D
  probability maps, where volume *v* is label *v*+1 and values are 0-1 or
  0-100.
- **Label files:** `.tsv`/`.csv` (with `index` and `name` columns), `.txt`
  look-up tables (`1<TAB>name<TAB>R G B A`, FreeSurfer/Schaefer style) or one
  name per line, and FSL atlas `.xml`.
- **Other options:** `--lateralize` for bilateral labels; `--role "..."` puts
  the atlas in the summary strip.

## Template spaces

Harvard-Oxford, Juelich and Schaefer are in FSL's MNI152 (MNI152NLin6Asym).
fMRIPrep's default output space is MNI152NLin2009cAsym. The two differ by a
few mm near the cortical surface. The app looks everything up in mm, flags the
mismatch when your grid is in another space, and shows the neighbourhood
readout so you can judge borderline points.

The Talairach Daemon (Brodmann areas) lives in Talairach space. Queries are
converted with Lancaster's `icbm_spm2tal` transform (Lancaster et al. 2007),
and each card shows the converted coordinate.

## Citing

Please cite the atlases you report: each card in the app shows its citation
and DOI. The atlases are downloaded on your machine and keep their own
licences (see `THIRD_PARTY_NOTICES.md`); Harvard-Oxford, Juelich, JHU and XTRACT
come with FSL and are for non-commercial use.

**Networks.** *Yeo 2011 7 networks* merges the 400 Schaefer parcels into the 7
resting-state networks they belong to, so a whole network can be looked up or
shown in 3D (search "default mode" or "dmn", "frontoparietal" or "fpn"). It is
made from your installed Schaefer atlas, with no extra download. If you report it, cite:

- Network parcellation: Yeo et al. (2011) *J Neurophysiol* 106:1125-1165,
  doi:10.1152/jn.00338.2011; Schaefer et al. (2018) *Cereb Cortex* 28:3095-3114,
  doi:10.1093/cercor/bhx179.
- Default mode network: Raichle et al. (2001) *PNAS* 98:676-682,
  doi:10.1073/pnas.98.2.676; Buckner, Andrews-Hanna & Schacter (2008) *Ann N Y
  Acad Sci* 1124:1-38, doi:10.1196/annals.1440.011.
- Frontoparietal control network: Vincent et al. (2008) *J Neurophysiol*
  100:3328-3342, doi:10.1152/jn.90355.2008; Dosenbach et al. (2007) *PNAS*
  104:11073-11078, doi:10.1073/pnas.0704320104.

**Memory systems.** *AT / PM memory systems* follows Ranganath & Ritchey (2012):
the anterior temporal (AT) system (perirhinal/entorhinal cortex, temporal pole,
anterior ventral temporal cortex, lateral orbitofrontal cortex, amygdala), the
posterior medial (PM) system (parahippocampal, retrosplenial and posterior
cingulate cortex, precuneus, angular gyrus, ventromedial prefrontal cortex,
anterior thalamus, mammillary bodies) and the hippocampus between them. *AT / PM
system components* has each part on its own. Search "pmat", "AT system", "PM
system", "rsc", "prc" or "phc". The paper gives no atlas, so each part is the
closest region of an installed atlas (Harvard-Oxford; Destrieux for retrosplenial;
the Talairach Daemon for the thalamic nuclei and mammillary bodies); the atlas card
lists the approximations, and the presubiculum is left out. It needs no extra
download. If you report it, cite:

- Ranganath & Ritchey (2012) Two cortical systems for memory-guided behaviour.
  *Nat Rev Neurosci* 13:713-726, doi:10.1038/nrn3338.
- Ritchey, Libby & Ranganath (2015) Cortico-hippocampal systems involved in
  memory and cognition: the PMAT framework. *Prog Brain Res* 219:45-64,
  doi:10.1016/bs.pbr.2015.04.001.
- and the atlases the regions come from (Harvard-Oxford, Destrieux, Talairach
  Daemon), whose citations are on their cards.

**White-matter tracts** need `atlaslookup setup` once (installs from before
0.17 just run it again; atlases you already have are skipped). It downloads
FSL's atlas packages (~50 MB) from `fsl.fmrib.ox.ac.uk`, checks them against
FSL's published checksums, and registers JHU tracts, JHU ICBM-DTI-81 labels and
XTRACT HCP.

## Working with Claude

The repository is set up for [Claude Code](https://code.claude.com/docs). Start `claude`
in the project folder and ask in plain English, e.g. "label the clusters in my modelA map
at T ≥ 3.5", or use `/add-atlas`, `/label-clusters` and `/release`. See
[docs/working-with-claude.md](docs/working-with-claude.md) for setup, privacy notes, and
how to develop the app this way.

## Development

```bash
git clone https://github.com/ccn-spark/atlas-lookup && cd atlas-lookup
python -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/atlaslookup setup
.venv/bin/pytest
```

Tests that need downloaded atlases skip themselves until `setup` has run; the
answer-matching test needs `node`.

**macOS with iCloud "Desktop & Documents" sync:** if the repository is inside a
synced folder (e.g. `~/Documents`), iCloud marks `.venv` as hidden, and Python 3.12.8+
then ignores the editable install, giving `ModuleNotFoundError: atlaslookup`. Keep the
environment outside the synced folder and link it in:

```bash
python3 -m venv ~/.venvs/atlas-lookup && ln -s ~/.venvs/atlas-lookup .venv
.venv/bin/pip install -e ".[test]"
``` `CHANGELOG.md` lists each version, and
releases are tagged `vX.Y.Z`.

## Switching versions

Click the version badge next to the title for a menu of the tagged releases
(newest first, "latest" marked) and **Development**, your own checkout.
Choosing one restarts the app on that version, on the same address and in the
same terminal, and the page reloads. Your data and settings are shared by every
version.

Each release is checked out once into `~/.atlaslookup/versions/<tag>` as a git
worktree, so your own checkout (branch, files, uncommitted work) is never
touched. This needs a git clone and the app started with `atlaslookup` (or
`atlaslookup serve`). Releases older than 0.15.0 don't have the menu: to come
back from one, stop the app (Ctrl+C) and start it again. To remove the saved
copies: `rm -rf ~/.atlaslookup/versions && git worktree prune`.

## Branches

This repository has one branch, `main`. The app is also developed in
[Nam-ucdavis/atlas-lookup](https://github.com/Nam-ucdavis/atlas-lookup), whose `dev`
branch is merged in here. See [BRANCHES.md](BRANCHES.md) for everyday commands, pulling
in Nam's updates, and offering changes back.

## Contributors

Atlas Lookup is developed in [ccn-spark/atlas-lookup](https://github.com/ccn-spark/atlas-lookup)
(local NIfTI overlays, colour bars, the viewer tools, image capture, the `lookup`
alias, `install_prompt.md`) and
[Nam-ucdavis/atlas-lookup](https://github.com/Nam-ucdavis/atlas-lookup).

## License

MIT (see `LICENSE`). The bundled NiiVue viewer is BSD-2-Clause; see
`THIRD_PARTY_NOTICES.md`.
