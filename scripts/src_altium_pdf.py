# -*- coding: utf-8 -*-
"""路径 A：Altium Designer Smart PDF（PCB 图层打印，含元件书签）。

原理：Altium 导出 PDF 时，若勾选了元件书签，会在每页写入不可见的定位文字：
  "CO<位号>"   —— 位号丝印文字的外框
  "PA<位号><焊盘号>" —— 每个焊盘的外框
并在书签里给出 位号 → 焊盘 的层级以及 JavaScript `_FindWord(0,"PAC201")`。
我们读取书签确定对应关系，再用隐藏文字的外框得到精确的焊盘位置。
"""
import re

import pymupdf as fitz
from PIL import Image

from common import PT2MM, box_union, kind_base, ref_type

LAYER_RULES = [
    (r"top\s*overlay|top\s*silk", "top_silk"),
    (r"bottom\s*overlay|bottom\s*silk", "bot_silk"),
    (r"top\s*solder", "top_mask"),
    (r"bottom\s*solder", "bot_mask"),
    (r"top\s*paste", "top_paste"),
    (r"bottom\s*paste", "bot_paste"),
    (r"^top\s*layer|top\s*copper", "top_cu"),
    (r"^bottom\s*layer|bottom\s*copper", "bot_cu"),
    (r"mid[\s\-]*layer\s*(\d+)|internal\s*plane\s*(\d+)|inner\s*(\d+)", "inner"),
    (r"drill\s*(drawing|guide)", "drill"),
    (r"keep[\s\-]*out|board\s*outline|mechanical\s*1\b", "outline"),
]


def classify_layer(title):
    t = title.strip().lower()
    for pat, kind in LAYER_RULES:
        m = re.search(pat, t)
        if m:
            if kind == "inner":
                n = next((g for g in m.groups() if g), "1")
                return f"inner{n}"
            return kind
    return "other"


def _hidden_words(page):
    """按内容流顺序把字符拼成单词 → {word: (x0,y0,x1,y1)}（pt，首次出现）。"""
    out, cur, box = {}, "", None

    def flush():
        nonlocal cur, box
        if cur and cur not in out:
            out[cur] = box
        cur, box = "", None

    for b in page.get_text("rawdict", flags=0)["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                for c in s["chars"]:
                    ch = c["c"]
                    if ch.isspace():
                        flush()
                        continue
                    x0, y0, x1, y1 = c["bbox"]
                    cur += ch
                    box = (x0, y0, x1, y1) if box is None else (
                        min(box[0], x0), min(box[1], y0), max(box[2], x1), max(box[3], y1))
    flush()
    return out


def _js_word(doc, oxref):
    try:
        _, a = doc.xref_get_key(oxref, "A")
        ax = int(a.split()[0])
        _, n = doc.xref_get_key(ax, "Next")
        jx = int(n.split()[0])
        t, js = doc.xref_get_key(jx, "JS")
        if t == "xref":
            js = doc.xref_stream(int(js.split()[0])).decode("latin-1")
        m = re.search(r'"([^"]+)"', js)
        return m.group(1) if m else None
    except Exception:
        return None


def _valid(b):
    return b and (b[2] - b[0]) > 0.05 and (b[3] - b[1]) > 0.05


def _board_outline(page, region):
    """在丝印页上找包围元件区域的闭合板框矩形（避免误把图框标题栏算入）。"""
    rx0, ry0, rx1, ry1 = region
    rw, rh = rx1 - rx0, ry1 - ry0
    hs, vs = [], []
    for d in page.get_drawings():
        r = d["rect"]
        if r.height < 2 and 0.75 * rw <= r.width <= 1.5 * rw and ry0 - 0.15 * rh <= r.y0 <= ry1 + 0.15 * rh \
                and min(r.x1, rx1) - max(r.x0, rx0) >= 0.75 * rw:
            hs.append(r)
        if r.width < 2 and 0.75 * rh <= r.height <= 1.5 * rh and rx0 - 0.15 * rw <= r.x0 <= rx1 + 0.15 * rw \
                and min(r.y1, ry1) - max(r.y0, ry0) >= 0.75 * rh:
            vs.append(r)
    # 优先找能围成闭合矩形且包含元件区域的最小矩形
    best = None
    for i, h1 in enumerate(hs):
        for h2 in hs[i + 1:]:
            ty, by = min(h1.y0, h2.y0), max(h1.y0, h2.y0)
            if by - ty < 0.7 * rh:
                continue
            lx = max(h1.x0, h2.x0)
            rx = min(h1.x1, h2.x1)
            if rx - lx < 0.7 * rw:
                continue
            has_l = any(abs(v.x0 - lx) < 3 and v.y0 <= ty + 3 and v.y1 >= by - 3 for v in vs)
            has_r = any(abs(v.x0 - rx) < 3 and v.y0 <= ty + 3 and v.y1 >= by - 3 for v in vs)
            if has_l and has_r:
                area = (rx - lx) * (by - ty)
                if best is None or area < best[0]:
                    best = (area, [lx, ty, rx, by])
    if best is not None:
        return best[1], True
    xs, ys = [], []
    for r in hs:
        xs += [r.x0, r.x1]; ys += [r.y0, r.y1]
    for r in vs:
        xs += [r.x0, r.x1]; ys += [r.y0, r.y1]
    if len(hs) >= 1 and (len(hs) >= 2 or vs):
        ob = [min(xs + [rx0]), min(ys + [ry0]), max(xs + [rx1]), max(ys + [ry1])]
        return ob, True
    return list(region), False


def ink_at(gray, clip, k, x, y, r=1):
    px, py = int((x - clip[0]) * k), int((y - clip[1]) * k)
    vals = []
    for dx in range(-r, r + 1):
        for dy in range(-r, r + 1):
            xx, yy = px + dx, py + dy
            if 0 <= xx < gray.width and 0 <= yy < gray.height:
                vals.append(255 - gray.getpixel((xx, yy)))
    return sum(vals) / (255.0 * len(vals)) if vals else 0.0


def ink_in_box(gray, clip, k, b):
    x0 = max(0, int((b[0] - clip[0]) * k)); x1 = min(gray.width, int((b[2] - clip[0]) * k) + 1)
    y0 = max(0, int((b[1] - clip[1]) * k)); y1 = min(gray.height, int((b[3] - clip[1]) * k) + 1)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    crop = gray.crop((x0, y0, x1, y1))
    return sum(crop.histogram()[:128]) / float(crop.width * crop.height)


def extract(pdf_path, px_per_mm=28.35, log=print):
    doc = fitz.open(pdf_path)
    toc = doc.get_toc(simple=False)
    comp_idx = [i for i, e in enumerate(toc) if e[1].strip().lower() == "components"]
    if not comp_idx:
        raise SystemExit(
            "这个 PDF 里没有找到 Altium 元件书签（Components）。\n"
            "请在 Altium Smart PDF 向导的『Additional Information』里勾选『Generate nets information』"
            "以及『Components / Global Bookmarks for Components and Nets』后重新导出。")

    # ---- 图层页：每个 "Components" 书签的父节点就是一个图层
    layer_pages = []                       # [(page_index, title)]
    for ci in comp_idx:
        lvl = toc[ci][0]
        p = next((j for j in range(ci - 1, -1, -1) if toc[j][0] == lvl - 1), None)
        if p is not None:
            layer_pages.append((toc[p][2] - 1, toc[p][1].strip()))
    if not layer_pages:
        layer_pages = [(i, f"Page {i + 1}") for i in range(doc.page_count)]

    # ---- 位号 / 焊盘
    first = comp_idx[0]
    clvl = toc[first][0]
    wpage = doc[max(0, toc[first][2] - 1)]
    words = _hidden_words(wpage)
    comps, cur = {}, None
    for e in toc[first + 1:]:
        lvl, title, _, info = e
        if lvl <= clvl:
            break
        if lvl == clvl + 1:
            w = _js_word(doc, info.get("xref")) or "CO" + title
            cur = {"ref": title.strip(), "label": words.get(w), "pads": []}
            comps[cur["ref"]] = cur
        elif lvl == clvl + 2 and cur is not None:
            w = _js_word(doc, info.get("xref"))
            b = words.get(w) if w else None
            if _valid(b):
                n = title.split("-", 1)[1] if "-" in title else title
                cur["pads"].append({"n": n, "b": b})
    log(f"[altium] 书签中元件 {len(comps)} 个，含焊盘的 {sum(1 for c in comps.values() if c['pads'])} 个")

    # ---- 板框 / 裁剪范围（pt）：优先用有焊盘的器件范围，避免板外装配注释/跳线帽拉偏板框
    pad_boxes = [p["b"] for c in comps.values() for p in c["pads"]]
    region = box_union(pad_boxes) if pad_boxes else box_union(
        [c["label"] for c in comps.values() if _valid(c["label"])])
    all_region = box_union(pad_boxes + [c["label"] for c in comps.values() if _valid(c["label"])])
    silk_pi = next((pi for pi, t in layer_pages if classify_layer(t) == "top_silk"), layer_pages[0][0])
    outline, found = _board_outline(doc[silk_pi], region)
    log(f"[altium] 板框{'识别成功' if found else '未识别，使用元件范围'}：{(outline[2]-outline[0])*PT2MM:.1f} × {(outline[3]-outline[1])*PT2MM:.1f} mm")
    m = max(6.0, 0.03 * max(outline[2] - outline[0], outline[3] - outline[1]))
    clip_base = outline if found else all_region
    clip_pt = fitz.Rect(clip_base[0] - m, clip_base[1] - m, clip_base[2] + m, clip_base[3] + m)

    # ---- 渲染图层（同一页多个图层时合并名称）
    z = px_per_mm * PT2MM                  # px / pt
    pages = {}
    for pi, title in layer_pages:
        pages.setdefault(pi, []).append(title)
    layers, grays = [], {}
    used = {}
    for pi, titles in pages.items():
        kind = classify_layer(titles[0])
        pix = doc[pi].get_pixmap(matrix=fitz.Matrix(z, z), clip=clip_pt, colorspace=fitz.csGRAY, alpha=False)
        gray = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        used[kind] = used.get(kind, 0) + 1
        lid = kind if used[kind] == 1 else f"{kind}_{used[kind]}"
        layers.append({"id": lid, "kind": kind, "name": " + ".join(titles), "image": gray})
        grays.setdefault(kind, gray)
    log(f"[altium] 图层：{', '.join(l['name'] + '→' + l['kind'] for l in layers)}")

    # ---- 顶/底面判断（综合全部焊盘阻焊密度 + 钻孔层 + 丝印层，避免重叠焊盘误判为通孔）
    cpt = (clip_pt.x0, clip_pt.y0)
    top_g = grays.get("top_mask") or grays.get("top_paste")
    bot_g = grays.get("bot_mask") or grays.get("bot_paste")
    dr_g = grays.get("drill")
    ts_g, bs_g = grays.get("top_silk"), grays.get("bot_silk")
    out = []
    for ref, c in comps.items():
        pads = c["pads"]
        label = c["label"] if _valid(c["label"]) else None
        if pads:
            bbox = box_union([p["b"] for p in pads])
            tm = [ink_in_box(top_g, cpt, z, p["b"]) for p in pads] if top_g else [1.0] * len(pads)
            bm = [ink_in_box(bot_g, cpt, z, p["b"]) for p in pads] if bot_g else [0.0] * len(pads)
            all_top = all(v > 0.15 for v in tm)
            all_bot = all(v > 0.15 for v in bm)
            if all_top and not all_bot:
                side = "T"
            elif all_bot and not all_top:
                side = "B"
            elif all_top and all_bot:
                if dr_g is not None:
                    dr = [ink_in_box(dr_g, cpt, z, p["b"]) for p in pads]
                    is_tht = all(d > 0.002 for d in dr)
                else:
                    is_tht = max(abs(a - b) for a, b in zip(tm, bm)) < 0.05
                if is_tht:
                    side = "THT"
                else:
                    ts_l = ink_in_box(ts_g, cpt, z, label) if (label and ts_g is not None) else 0.0
                    bs_l = ink_in_box(bs_g, cpt, z, label) if (label and bs_g is not None) else 0.0
                    if abs(bs_l - ts_l) > 0.05:
                        side = "B" if bs_l > ts_l else "T"
                    else:
                        side = "B" if sum(bm) > sum(tm) else "T"
            else:
                side = "B" if sum(bm) > sum(tm) else "T"
        elif label:
            bbox = list(label)
            side = "B" if (bs_g is not None and ts_g is not None and ink_in_box(bs_g, cpt, z, label) > ink_in_box(ts_g, cpt, z, label)) else "T"
        else:
            continue
        mm = lambda b: [round(v * PT2MM, 3) for v in b]
        out.append({
            "ref": ref, "type": ref_type(ref), "side": side, "bbox": mm(bbox),
            "label": mm(label) if label else None,
            "pads": [{"n": p["n"], "b": mm(p["b"])} for p in pads],
        })

    return {
        "title": doc.metadata.get("title") or "",
        "sourceType": "altium-pdf",
        "clip": [clip_pt.x0 * PT2MM, clip_pt.y0 * PT2MM, clip_pt.width * PT2MM, clip_pt.height * PT2MM],
        "outline": [v * PT2MM for v in outline],
        "coordMode": "board-ll",
        "layers": layers,
        "components": out,
    }
