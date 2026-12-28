# -*- coding: utf-8 -*-
"""原理图 PDF 提取：渲染各页图像并定位器件坐标（兼容 Altium Smart PDF 与嘉立创矢量 PDF）。"""
import base64
import io
import re

import pymupdf as fitz
from PIL import Image

from common import box_union, r2


def _hidden_words_by_text(page):
    """收集页面上所有不可见文字（Altium Smart PDF 的 CO/PI 定位串）：{word: [(x0,y0,x1,y1), ...]}。"""
    out = {}
    cur, box = "", None

    def flush():
        nonlocal cur, box
        if cur:
            out.setdefault(cur, []).append(box)
        cur, box = "", None

    for b in page.get_text("rawdict", flags=0)["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s.get("alpha", 1) != 0 and s.get("size", 10) > 0.1:
                    continue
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


def _altium_items(doc, known_refs, log):
    """解析 Altium Smart PDF 原理图：利用书签中的 _FindWord("CO...") 和同页 PI<ref>0* 隐藏引脚框。"""
    toc = doc.get_toc(simple=False)
    comp_starts = [i for i, e in enumerate(toc) if e[1].strip().lower() == "components"]
    if not comp_starts:
        return None

    # 缓存每页隐藏文字
    hid_cache = [_hidden_words_by_text(doc[i]) for i in range(doc.page_count)]
    if not any(any(w.startswith("CO") for w in h) for h in hid_cache):
        return None

    # 收集每个页上的图纸名
    sheet_names = {}
    for e in toc:
        if e[0] == 2 and "(" in e[1]:
            sheet_names[e[2] - 1] = e[1].split("(")[0].strip()

    items = {}
    seen = set()
    known_up = {r.upper() for r in (known_refs or ())}
    for ci in comp_starts:
        clvl = toc[ci][0]
        for e in toc[ci + 1:]:
            lvl, title, pno, info = e
            if lvl <= clvl:
                break
            if lvl != clvl + 1:
                continue
            ref = title.strip()
            if known_up and ref.upper() not in known_up:
                continue
            pi = pno - 1
            if not (0 <= pi < doc.page_count):
                continue
            w = _js_word(doc, info.get("xref")) or ("CO" + ref)
            hid = hid_cache[pi]
            co_boxes = hid.get(w) or hid.get("CO" + ref)
            if not co_boxes:
                continue
            co_b = co_boxes[0]
            # 匹配该器件在同页的引脚框 PI<ref>0...（且过滤掉距离过远的多部件杂散匹配）
            pat = re.compile(r"^PI" + re.escape(ref) + r"0\d+$", re.I)
            pin_boxes = []
            for k, bs in hid.items():
                if pat.match(k):
                    for b in bs:
                        if abs((b[0] + b[2]) / 2 - (co_b[0] + co_b[2]) / 2) < 280 and \
                           abs((b[1] + b[3]) / 2 - (co_b[1] + co_b[3]) / 2) < 280:
                            pin_boxes.append(b)
            all_b = [co_b] + pin_boxes
            ub = box_union(all_b)
            # 适当外扩一点点边距便于视觉框选
            ub = [r2(ub[0] - 4), r2(ub[1] - 4), r2(ub[2] + 4), r2(ub[3] + 4)]
            key = (ref.upper(), pi, tuple(ub))
            if key not in seen:
                seen.add(key)
                items.setdefault(ref.upper(), []).append({"p": pi, "b": ub})

    log(f"[sch] Altium 原理图解析：{len(items)} 个器件（共 {sum(len(v) for v in items.values())} 处）")
    return items, sheet_names


def _vector_items(doc, known_refs, log):
    """通用矢量 PDF 原理图（如嘉立创EDA导出）：按页面文字匹配 known_refs。"""
    known_up = {r.upper() for r in (known_refs or ())}
    if not known_up:
        return {}, {}
    items = {}
    for pi in range(doc.page_count):
        words = doc[pi].get_text("words")
        for x0, y0, x1, y1, txt, *_ in words:
            k = txt.strip().upper()
            if k in known_up:
                b = [r2(x0 - 8), r2(y0 - 6), r2(x1 + 8), r2(y1 + 6)]
                items.setdefault(k, []).append({"p": pi, "b": b})
    log(f"[sch] 矢量原理图匹配：{len(items)} 个器件（共 {sum(len(v) for v in items.values())} 处）")
    return items, {}


def extract(sch_pdf, known_refs=None, max_w=2000, log=print):
    doc = fitz.open(sch_pdf)
    res = _altium_items(doc, known_refs, log)
    if res is None:
        items, sheet_names = _vector_items(doc, known_refs, log)
    else:
        items, sheet_names = res

    pages = []
    total_kb = 0
    for pi in range(doc.page_count):
        pg = doc[pi]
        z = min(3.0, max_w / pg.rect.width)
        pix = pg.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        buf = io.BytesIO()
        im.save(buf, "WEBP", quality=85, method=6)
        total_kb += len(buf.getvalue()) / 1024.0
        pages.append({
            "name": sheet_names.get(pi, f"Sheet {pi + 1}"),
            "w": round(pg.rect.width, 2),
            "h": round(pg.rect.height, 2),
            "src": "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode(),
        })
    log(f"[sch] 渲染 {len(pages)} 页原理图（共 {total_kb:.0f} KB）")
    doc.close()
    return {"pages": pages, "items": items}
