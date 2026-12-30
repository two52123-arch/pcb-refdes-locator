# -*- coding: utf-8 -*-
"""路径 B：Gerber（压缩包或文件夹）+ 坐标文件（Pick & Place）。适用于嘉立创EDA / Altium / KiCad 等。

  1. 按文件名 / 扩展名识别 Gerber 各层，用 gerbonara 解析后自己光栅化成图层图片；
  2. 读取坐标文件：位号、中心坐标、所在层、(可选) 1 脚坐标、封装；
  3. 把阻焊层（没有则用钢网层/铜层）上的每个焊盘归属到"归一化距离"最近的器件，得到焊盘级高亮框；
  4. 自动对齐坐标原点（坐标文件与 Gerber 原点不一致时）。
"""
import math
import re
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from bom import decode_bytes, find_header, read_table
from common import box_union, ref_type

import gerbonara
from gerbonara import graphic_objects as go
from gerbonara import graphic_primitives as gp
from gerbonara.utils import MM

# ---------------------------------------------------------------- 识别图层
EXT_RULES = {
    ".gtl": "top_cu", ".gbl": "bot_cu", ".gto": "top_silk", ".gbo": "bot_silk",
    ".gts": "top_mask", ".gbs": "bot_mask", ".gtp": "top_paste", ".gbp": "bot_paste",
    ".gko": "outline", ".gm1": "outline", ".gml": "outline", ".gm": "outline", ".gbr_outline": "outline",
    ".drl": "drill", ".xln": "drill", ".exc": "drill", ".drd": "drill",
}
NAME_RULES = [
    (r"(board.?outline|edge.?cuts|outline|keep.?out|profile)", "outline"),
    (r"(top.?silk|silk.?top|f[._]silks|silkscreen.?top|topoverlay)", "top_silk"),
    (r"(bottom.?silk|silk.?bottom|b[._]silks|silkscreen.?bottom|bottomoverlay)", "bot_silk"),
    (r"(top.?solder|soldermask.?top|top.?mask|f[._]mask)", "top_mask"),
    (r"(bottom.?solder|soldermask.?bottom|bottom.?mask|b[._]mask)", "bot_mask"),
    (r"(top.?paste|paste.?top|f[._]paste)", "top_paste"),
    (r"(bottom.?paste|paste.?bottom|b[._]paste)", "bot_paste"),
    (r"(inner.?layer.?(\d+)|inner.?(\d+)|in(\d+)[._]cu)", "inner"),
    (r"(top.?layer|top.?copper|f[._]cu|copper.?top)", "top_cu"),
    (r"(bottom.?layer|bottom.?copper|b[._]cu|copper.?bottom)", "bot_cu"),
    (r"(drill|\bnpth\b|\bpth\b)", "drill"),
]
SKIP_RULES = r"(document|mechanical(?!.?1\b)|drawing|assembly|fab|courtyard|readme|下单|必读|pick|place|坐标|bom|netlist|\.ipc|\.d356)"


def sniff(path):
    head = path.read_bytes()[:4000]
    txt = decode_bytes(head)
    if "M48" in txt[:400] or re.search(r"^T\d+C[\d.]+", txt, re.M):
        return "excellon"
    if "%FS" in txt or "%MO" in txt or "G04" in txt or "%ADD" in txt:
        return "gerber"
    return None


def classify_file(path):
    name = path.name.lower()
    stem = path.stem.lower()
    kind = None
    for pat, k in NAME_RULES:
        m = re.search(pat, name)
        if m:
            kind = k
            if k == "inner":
                n = next((g for g in m.groups()[1:] if g), "1")
                kind = f"inner{n}"
            break
    if kind is None:
        ext = path.suffix.lower()
        if ext in EXT_RULES:
            kind = EXT_RULES[ext]
        elif re.fullmatch(r"\.g(\d+)", ext):
            kind = "inner" + re.fullmatch(r"\.g(\d+)", ext).group(1)
        elif re.fullmatch(r"\.gp(\d+)", ext):
            kind = "inner" + re.fullmatch(r"\.gp(\d+)", ext).group(1)
    if kind is None and re.search(SKIP_RULES, stem):
        return None
    return kind


def collect_files(gerber_path, log=print):
    p = Path(gerber_path)
    tmp = None
    if p.is_file() and p.suffix.lower() == ".zip":
        tmp = tempfile.TemporaryDirectory()
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                # 修复 zip 内中文文件名（GBK）编码
                if not info.flag_bits & 0x800:
                    try:
                        info.filename = info.filename.encode("cp437").decode("gbk")
                    except Exception:
                        pass
                z.extract(info, tmp.name)
        root = Path(tmp.name)
    elif p.is_dir():
        root = p
    else:
        raise SystemExit(f"Gerber 输入应为 .zip 或文件夹：{p}")
    files = []
    for f in sorted(root.rglob("*")):
        if not f.is_file():
            continue
        fmt = sniff(f)
        if not fmt:
            continue
        kind = classify_file(f)
        if kind is None and fmt == "excellon":
            kind = "drill"
        if kind is None:
            log(f"[gerber] 跳过未识别文件：{f.name}")
            continue
        files.append((kind, fmt, f))
    return files, tmp


# ---------------------------------------------------------------- 光栅化
class Raster:
    def __init__(self, clip, k, ss=2):
        self.x0, self.y0, self.w, self.h = clip         # 内部坐标：x, y_down = -y_gerber
        self.k = k * ss
        self.ss = ss
        self.img = Image.new("L", (max(1, int(self.w * self.k)), max(1, int(self.h * self.k))), 0)
        self.d = ImageDraw.Draw(self.img)

    def P(self, x, y):
        return ((x - self.x0) * self.k, (-y - self.y0) * self.k)

    def circle(self, x, y, r, fill):
        X, Y = self.P(x, y)
        R = max(r * self.k, 0.5)
        self.d.ellipse([X - R, Y - R, X + R, Y + R], fill=fill)

    def polyline(self, pts, width, fill):
        if len(pts) < 2:
            return
        P = [self.P(x, y) for x, y in pts]
        wpx = max(1, int(round(width * self.k)))
        self.d.line(P, fill=fill, width=wpx)
        if width * self.k > 2:
            for x, y in pts:
                self.circle(x, y, width / 2, fill)

    def polygon(self, pts, fill):
        if len(pts) >= 3:
            self.d.polygon([self.P(x, y) for x, y in pts], fill=fill)

    def prim(self, p):
        fill = 255 if getattr(p, "polarity_dark", True) else 0
        if isinstance(p, gp.Line):
            self.polyline([(p.x1, p.y1), (p.x2, p.y2)], p.width, fill)
        elif isinstance(p, gp.Arc):
            pts = gp.approximate_arc(p.cx, p.cy, p.x1, p.y1, p.x2, p.y2, p.clockwise, max_error=0.005)
            self.polyline([(p.x1, p.y1)] + list(pts) + [(p.x2, p.y2)], p.width, fill)
        elif isinstance(p, gp.Circle):
            self.circle(p.x, p.y, p.r, fill)
        elif isinstance(p, gp.Rectangle):
            self.polygon(rect_corners(p), fill)
        elif isinstance(p, gp.ArcPoly):
            self.polygon(p.approximate_arcs(max_error=0.005).outline if p.arc_centers else p.outline, fill)

    def result(self):
        img = self.img
        if self.ss > 1:
            img = img.resize((max(1, img.width // self.ss), max(1, img.height // self.ss)), Image.LANCZOS)
        return img.point(lambda v: 255 - v)            # 墨=暗


def rect_corners(p):
    c, s = math.cos(p.rotation), math.sin(p.rotation)
    out = []
    for dx, dy in ((-p.w / 2, -p.h / 2), (p.w / 2, -p.h / 2), (p.w / 2, p.h / 2), (-p.w / 2, p.h / 2)):
        out.append((p.x + dx * c - dy * s, p.y + dx * s + dy * c))
    return out


def prim_bbox(p):
    """primitive → (x0, y0, x1, y1)，gerber 坐标（y 向上）。"""
    if isinstance(p, gp.Circle):
        return (p.x - p.r, p.y - p.r, p.x + p.r, p.y + p.r)
    if isinstance(p, gp.Rectangle):
        cs = rect_corners(p)
    elif isinstance(p, gp.ArcPoly):
        cs = p.approximate_arcs(max_error=0.01).outline if p.arc_centers else p.outline
    elif isinstance(p, gp.Line):
        w = p.width / 2
        return (min(p.x1, p.x2) - w, min(p.y1, p.y2) - w, max(p.x1, p.x2) + w, max(p.y1, p.y2) + w)
    else:
        return None
    xs, ys = [c[0] for c in cs], [c[1] for c in cs]
    return (min(xs), min(ys), max(xs), max(ys))


def load_layer(fmt, path):
    if fmt == "excellon":
        return gerbonara.ExcellonFile.open(path)
    return gerbonara.GerberFile.open(path)


def layer_prims(layer):
    for obj in layer.objects:
        try:
            for p in obj.to_primitives(unit=MM):
                yield obj, p
        except Exception:
            continue


# ---------------------------------------------------------------- 坐标文件
PNP_ALIASES = {
    "ref":   ["designator", "ref", "refdes", "reference", "位号", "标号", "元件位号"],
    "x":     ["mid x", "center-x(mm)", "center-x(mil)", "center-x", "center x", "posx", "pos x", "x", "x(mm)",
              "x (mm)", "midx", "中心x", "x坐标", "x 坐标", "ref x", "location x"],
    "y":     ["mid y", "center-y(mm)", "center-y(mil)", "center-y", "center y", "posy", "pos y", "y", "y(mm)",
              "y (mm)", "midy", "中心y", "y坐标", "y 坐标", "ref y", "location y"],
    "px":    ["pad x", "padx", "pin1 x", "pin 1 x"],
    "py":    ["pad y", "pady", "pin1 y", "pin 1 y"],
    "layer": ["layer", "side", "tb", "层", "所在层", "面"],
    "rot":   ["rotation", "rot", "angle", "旋转", "角度"],
    "fp":    ["footprint", "package", "封装"],
    "val":   ["comment", "value", "val", "device", "值", "注释"],
}


def parse_len(s, default_unit):
    s = str(s or "").strip().lower().replace(",", ".")
    m = re.match(r"^([-+]?\d*\.?\d+(?:e[-+]?\d+)?)\s*(mm|mil|in|inch)?", s)
    if not m:
        return None
    v = float(m.group(1))
    u = m.group(2) or default_unit
    return v * {"mm": 1.0, "mil": 0.0254, "in": 25.4, "inch": 25.4}[u]


def load_pnp(path, log=print):
    rows = read_table(path)
    hi, cols = find_header(rows, "ref", PNP_ALIASES, min_cols=3)
    if hi is None or "x" not in cols or "y" not in cols:
        raise SystemExit(f"坐标文件中没找到 位号/X/Y 列：{path}\n前几行：{rows[:5]}")
    header = " ".join(rows[hi]).lower()
    blob = " ".join(" ".join(r) for r in rows[:hi + 6]).lower()
    unit = "mil" if ("(mil)" in header or re.search(r"\d\s*mil\b", blob) or "units used = mil" in blob
                     or "unit: mil" in blob) else "mm"
    comps = []
    for r in rows[hi + 1:]:
        g = lambda k: (r[cols[k]].strip() if k in cols and cols[k] < len(r) else "")
        ref = g("ref")
        if not ref or ref.lower() in ("designator", "ref"):
            continue
        x, y = parse_len(g("x"), unit), parse_len(g("y"), unit)
        if x is None or y is None:
            continue
        lay = g("layer").lower()
        side = "B" if (lay.startswith("b") or "bottom" in lay or "底" in lay) else "T"
        px, py = parse_len(g("px"), unit), parse_len(g("py"), unit)
        rot = parse_len(g("rot"), "mm") or 0.0
        comps.append({"ref": ref, "x": x, "y": y, "side": side, "rot": rot,
                      "pin1": (px, py) if px is not None and py is not None else None,
                      "fp": g("fp"), "val": g("val")})
    log(f"[pnp] {Path(path).name}: {len(comps)} 个器件，单位 {unit}")
    return comps


FP_SIZE = [  # 封装关键词 → 估计半径 (mm)
    (r"01005", 0.25), (r"0201", 0.35), (r"0402", 0.6), (r"0603", 0.9), (r"0805", 1.2), (r"1206", 1.8),
    (r"1210", 1.9), (r"1812", 2.6), (r"2010", 2.8), (r"2512", 3.4), (r"sot-?23", 1.6), (r"sod-?123", 2.0),
    (r"sod-?323", 1.4), (r"sma|do-?214ac", 2.8), (r"smb|do-?214aa", 3.0), (r"smc|do-?214ab", 4.2),
    (r"qfn|dfn|son", 2.5), (r"lqfp-?100|qfp-?100", 8.5), (r"lqfp-?64|qfp-?64", 6.5), (r"lqfp-?48", 5.0),
    (r"soic|sop-?8", 3.2), (r"tssop|msop", 2.8), (r"to-?252|dpak", 4.5), (r"to-?263|d2pak", 6.0),
]


def est_radius(c):
    if c["pin1"]:
        d = math.dist(c["pin1"], (c["x"], c["y"]))
        if d > 0.1:
            return d * 1.15
    fp = (c["fp"] or "").lower()
    if re.search(r"hdr|header|conn|term|pin", fp):
        m_pins = re.search(r"(\d+)\s*p\b", fp)
        m_pitch = re.search(r"p(\d+(?:\.\d+)?)", fp)
        pins = int(m_pins.group(1)) if m_pins else 4
        pitch = float(m_pitch.group(1)) if m_pitch else 2.54
        return max(3.5, (pins - 1) * pitch * 0.55)
    for pat, r in FP_SIZE:
        if re.search(pat, fp):
            return r
    return 1.5


# ---------------------------------------------------------------- 主流程
def extract(gerber_path, pnp_path, px_per_mm=None, max_px=4200, log=print):
    files, tmp = collect_files(gerber_path, log)
    if not files:
        raise SystemExit("没有在 Gerber 输入中找到可识别的 Gerber / 钻孔文件")
    loaded = []
    for kind, fmt, f in files:
        try:
            loaded.append((kind, f, load_layer(fmt, f)))
            log(f"[gerber] {f.name} → {kind}")
        except Exception as e:
            log(f"[gerber] 解析失败，已跳过 {f.name}: {e}")

    # 板框
    outline_b = None
    for kind, f, lay in loaded:
        if kind == "outline":
            bs = [prim_bbox(p) for _, p in layer_prims(lay)]
            ob = box_union([b for b in bs if b])
            if ob:
                outline_b = ob if outline_b is None else box_union([outline_b, ob])
    if outline_b is None:
        bs = [prim_bbox(p) for kind, f, lay in loaded if kind in ("top_cu", "bot_cu") for _, p in layer_prims(lay)]
        outline_b = box_union([b for b in bs if b])
        log("[gerber] 未找到板框层，使用铜层范围")
    gx0, gy0, gx1, gy1 = outline_b
    W, H = gx1 - gx0, gy1 - gy0
    m = max(1.5, 0.025 * max(W, H))
    clip = [gx0 - m, -(gy1 + m), W + 2 * m, H + 2 * m]          # 内部坐标 y_down
    k = px_per_mm or min(30.0, max_px / max(clip[2], clip[3]))
    log(f"[gerber] 板框 {W:.2f} × {H:.2f} mm，渲染 {k:.1f} px/mm")

    # 渲染
    layers, used = [], {}
    pad_src = {}
    for kind, f, lay in loaded:
        r = Raster(clip, k)
        for _, p in layer_prims(lay):
            r.prim(p)
        used[kind] = used.get(kind, 0) + 1
        lid = kind if used[kind] == 1 else f"{kind}_{used[kind]}"
        layers.append({"id": lid, "kind": kind, "name": f.name, "image": r.result()})
        pad_src.setdefault(kind, []).append(lay)

    # 焊盘候选：阻焊层 > 钢网层 > 铜层 的焊盘（flash / 小区域）
    def pads_of(kinds, side):
        out = []
        for kd in kinds:
            for lay in pad_src.get(kd, []):
                for obj in lay.objects:
                    if not isinstance(obj, (go.Flash, go.Region)) or not getattr(obj, "polarity_dark", True):
                        continue
                    try:
                        bs = [prim_bbox(p) for p in obj.to_primitives(unit=MM)]
                    except Exception:
                        continue
                    b = box_union([b for b in bs if b])
                    if not b:
                        continue
                    w, h = b[2] - b[0], b[3] - b[1]
                    if w <= 0.05 or h <= 0.05 or w > 30 or h > 30 or w * h > 400:
                        continue
                    out.append({"b": b, "side": side, "c": ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)})
            if out:
                return out
        return out

    pads = pads_of(["top_mask", "top_paste", "top_cu"], "T") + pads_of(["bot_mask", "bot_paste", "bot_cu"], "B")
    drills = []
    for lay in pad_src.get("drill", []):
        for _, p in layer_prims(lay):
            if isinstance(p, gp.Circle):
                drills.append((p.x, p.y, p.r))
    log(f"[gerber] 焊盘候选 {len(pads)} 个，钻孔 {len(drills)} 个")

    pnp = load_pnp(pnp_path, log)

    # 原点对齐：在几个候选偏移中选"器件中心落在板内比例 + 附近有焊盘比例"最高的
    pad_pts = [pd["c"] for pd in pads]

    def score(dx, dy):
        inb = near = 0
        sample = pnp[:: max(1, len(pnp) // 150)]
        for c in sample:
            x, y = c["x"] + dx, c["y"] + dy
            if gx0 - 1 <= x <= gx1 + 1 and gy0 - 1 <= y <= gy1 + 1:
                inb += 1
            r = est_radius(c) + 0.5
            if any(abs(px - x) <= r and abs(py - y) <= r for px, py in pad_pts):
                near += 1
        return (inb + 2 * near) / (3.0 * max(1, len(sample)))

    cands = {(0.0, 0.0), (gx0, gy0), (gx0, gy1), (-gx0, -gy0)}
    if pnp:
        mx, my = min(c["x"] for c in pnp), min(c["y"] for c in pnp)
        cands.add((gx0 - mx + 1, gy0 - my + 1))
    best = max(cands, key=lambda d: score(*d))
    s0, sb = score(0, 0), score(*best)
    if best != (0.0, 0.0) and sb > s0 + 0.15:
        log(f"[pnp] 坐标原点与 Gerber 不一致，已自动平移 ({best[0]:.2f}, {best[1]:.2f}) mm（匹配度 {s0:.0%} → {sb:.0%}）")
        dx, dy = best
    else:
        dx, dy = 0.0, 0.0
        log(f"[pnp] 坐标与 Gerber 对齐，匹配度 {s0:.0%}")
        if s0 < 0.5:
            log("[pnp] ⚠ 匹配度偏低：请确认坐标文件和 Gerber 来自同一版 PCB、坐标原点一致")
    for c in pnp:
        c["x"] += dx; c["y"] += dy
        if c["pin1"]:
            c["pin1"] = (c["pin1"][0] + dx, c["pin1"][1] + dy)
        c["r"] = est_radius(c)
        c["pads"] = []

    # 焊盘归属
    unassigned = 0
    for pd in pads:
        px, py = pd["c"]
        best_c, best_s = None, 1e9
        for c in pnp:
            dist = math.hypot(px - c["x"], py - c["y"])
            if dist > c["r"] * 1.8 + 1.0:
                continue
            s = dist / max(c["r"], 0.4) * (1.0 if c["side"] == pd["side"] else 1.35)
            if s < best_s:
                best_c, best_s = c, s
        if best_c is not None and best_s < 1.7:
            best_c["pads"].append(pd)
        else:
            unassigned += 1

    out = []
    for c in pnp:
        uniq = []
        for pd in c["pads"]:
            if not any(abs(pd["c"][0] - u["c"][0]) < 0.05 and abs(pd["c"][1] - u["c"][1]) < 0.05 for u in uniq):
                uniq.append(pd)
        has_drill = any(any(abs(dx_ - u["c"][0]) < (u["b"][2] - u["b"][0]) / 2 and abs(dy_ - u["c"][1]) < (u["b"][3] - u["b"][1]) / 2
                            for dx_, dy_, _ in drills) for u in uniq)
        side = "THT" if has_drill else c["side"]
        to_view = lambda b: [round(b[0], 3), round(-b[3], 3), round(b[2], 3), round(-b[1], 3)]
        if uniq:
            bbox = to_view(box_union([u["b"] for u in uniq]))
        else:
            r = min(c["r"], 2.0)
            bbox = to_view((c["x"] - r, c["y"] - r, c["x"] + r, c["y"] + r))
        out.append({
            "ref": c["ref"], "type": ref_type(c["ref"]), "side": side, "bbox": bbox, "label": None,
            "center": [round(c["x"], 3), round(c["y"], 3)], "rot": c["rot"],
            "pads": [{"n": str(i + 1), "b": to_view(u["b"])} for i, u in enumerate(uniq)],
            "pnp": {k: v for k, v in (("fp", c["fp"]), ("val", c["val"])) if v},
        })
    nopad = [c["ref"] for c in out if not c["pads"]]
    log(f"[pnp] 焊盘已归属 {len(pads) - unassigned}/{len(pads)}；无焊盘器件 {len(nopad)} 个"
        + (f"：{', '.join(nopad[:20])}{' …' if len(nopad) > 20 else ''}" if nopad else ""))

    return {
        "title": Path(gerber_path).stem,
        "sourceType": "gerber",
        "clip": clip,
        "outline": [gx0, -gy1, gx1, -gy0],
        "coordMode": "abs",
        "layers": layers,
        "drills": [(x, -y, r) for x, y, r in drills],
        "components": out,
        "_tmp": tmp,
    }
