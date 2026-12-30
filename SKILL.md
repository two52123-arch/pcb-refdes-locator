---
name: pcb-refdes-locator
description: >-
  Generate an offline interactive PCB designator search-and-highlight HTML viewer
  from Altium Designer Smart PDF (PCB layer plots with component bookmarks) or
  Gerber + Pick-and-Place CSV (JLCEDA / EasyEDA / Altium / KiCad), optionally
  merged with BOM (CSV/XLSX/PDF). Supports pad-level highlight, reverse lookup by
  clicking the board, customizable solder-mask/layer color themes with persistence,
  and bilingual (zh/en) UI.
  Trigger on: "位号搜索", "位号高亮", "找元器件位置", "PCB位号", "Gerber位号",
  "refdes locator", "component locator", "highlight PCB designator".
---

# PCB RefDes Locator (PCB 位号搜索高亮)

Generate a single-file, zero-dependency offline HTML viewer where searching any component designator (e.g. `U1`, `R20-R30`, `TP`, `0.1uF`) zooms to and highlights its exact pads on the PCB, and clicking any component on the board identifies it.

## Workflow

### Step 1: Identify the user's EDA tool and request files
If the user has not yet provided source files, ask which EDA tool they use and tell them what to export:

- **Option A — Altium Designer (Smart PDF, recommended for AD)**:
  - Export **File → Smart PDF** of the PCB document with **Component bookmarks** enabled.
  - Optional: BOM file (`.csv`, `.xlsx`, or PDF user guide containing BOM tables).
  - See [references/export_altium.md](references/export_altium.md) for step-by-step instructions.
- **Option B — 嘉立创EDA / EasyEDA (or AD/KiCad Gerber)**:
  - Export **Gerber** archive (`.zip` or folder) + **Pick-and-Place (坐标文件)** `.csv` / `.xlsx`.
  - Optional: **BOM** `.csv` / `.xlsx` (for full MPN, manufacturer, LCSC part #, description).
  - See [references/export_jlceda.md](references/export_jlceda.md) for step-by-step instructions.

### Step 2: Ensure Python dependencies
Check whether `pymupdf`, `pillow`, `gerbonara`, and `openpyxl` are available. If not, create a local `.venv` in the skill/project folder and install from `requirements.txt`:

```bash
python -m pip install -r requirements.txt
```

### Step 3: Build the offline HTML viewer
Run `scripts/build_viewer.py`:

- **Altium Smart PDF**:
  ```bash
  python scripts/build_viewer.py \
    --altium-pdf "<path/to/PCBlayers.pdf>" \
    --bom "<path/to/BOM.xlsx_or_csv_or_pdf>" \
    --sch-pdf "<path/to/Schematic.pdf>" \
    --photo-pdf "<path/to/BoardPhotos.pdf>" \
    --title "<Board Name>" \
    -o "<path/to/output.html>"
  ```
- **Gerber + Pick-and-Place (JLCEDA / EasyEDA / KiCad / AD)**:
  ```bash
  python scripts/build_viewer.py \
    --gerber "<path/to/Gerber.zip>" \
    --pnp "<path/to/PickAndPlace.csv>" \
    --bom "<path/to/BOM.csv>" \
    --sch-pdf "<path/to/Schematic.pdf>" \
    --photo-top "<path/to/top.jpg>" --photo-bottom "<path/to/bottom.jpg>" \
    --title "<Board Name>" \
    --theme green \
    -o "<path/to/output.html>"
  ```

Options:
- `--sch-pdf`: Schematic PDF (Altium Smart PDF or JLCEDA vector PDF) for 2-way schematic sync
- `--photo-pdf` / `--photo-top` / `--photo-bottom`: Real PCB board photos (auto-cropped & 4-corner calibratable)
- `--extra-layers-pdf`: Supplemental vector PDF containing inner copper layers (e.g., Layer 2 - GND, Signal Layer 1/2)
- `--netlist`: Optional netlist file (IPC-D-356 / CSV / TXT) to assign human-readable net names (also auto-extracted from `--sch-pdf` when provided)
- `--no-nets`: Skip automatic cross-layer copper net tracing
- `--theme`: `eda` (default) | `green` | `black` | `blue` | `red` | `white` | `purple` | `paper`
- `--lang`: `zh` (default) | `en`
- `--px-per-mm`: rasterization resolution (default ~28 px/mm for PDF, auto-scaled up to 4200 px for Gerber)

### Step 4: Verify & Deliver
1. Check the `[done]` JSON summary printed by `build_viewer.py` (component count, pad match count, BOM match count, layers, nets).
2. If any layer or origin alignment looks off (e.g. Gerber `[pnp]` warning about low match rate), verify that Gerber and Pick-and-Place were exported from the **same PCB revision and origin**.
3. Tell the user the output HTML path and summarize key features:
   - Search by designator (`U1`), list (`U1 Q1 L1`), range (`R20-R30`), class (`TP`), or value/MPN (`0.1uF`)
   - Auto-switch side & isolate layers on selection, `Shift+S` layer isolation cycle, `B` flip side, `Z` Auto-Zoom toggle (off by default for fixed-scale highlighting)
   - Click any layer name in the Layers panel (or press `1`–`9`) to solo-highlight that layer cleanly with faint silkscreen reference; click again or press `Esc` to restore
   - Cross-layer X-Ray net highlighting (`N` mode toggle, `Ctrl+Click` any pad/via/trace, click a Power/Key Net chip, or search power/net names like `VIN`/`PGND`/`SW1` directly) across top, inner, and bottom copper layers
   - Click any component on the board, schematic, or real photo for 3-way synchronized lookup
   - Switch PCB color themes (绿油/黑油/蓝油/红油/白油/紫油/纸面), customize per-layer/board/highlight colors (auto-saved in browser + JSON export/import), and toggle top/bottom mirrored view.
