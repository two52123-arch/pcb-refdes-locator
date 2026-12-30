# -*- coding: utf-8 -*-
"""从补充 PDF（如 TI/开源硬件用户手册中的矢量 PCB 图层插图）提取内层铜皮并对齐到主 PCB。"""
import re

import numpy as np
import pymupdf as fitz
from PIL import Image

INNER_PAT = re.compile(
    r"(?:figure\s*[\d\-.]+[:.\s]*)?(layer\s*[2-9]\b[^;\n]*|signal\s*layer\s*\d*|mid[\s\-]*layer\s*\d*|internal\s*plane\s*\d*|inner\s*(?:layer)?\s*\d+)",
    re.I,
)
SKIP_PAT = re.compile(r"top\s*layer|bottom\s*layer|overlay|silk|solder\s*mask|paste|drill", re.I)


def extract(pdf_path, board_clip, board_outline, target_size, log=print):
    """返回 [{"id": "inner1", "kind": "inner1", "name": str, "image": PIL.Image(L, 墨=暗)}]。"""
    doc = fitz.open(pdf_path)
    bx0, by0, bx1, by1 = board_outline
    cx0, cy0, cw, ch = board_clip
    tw, th = target_size
    px_per_mm_x = tw / cw
    px_per_mm_y = th / ch
    bw_px = max(1, int(round((bx1 - bx0) * px_per_mm_x)))
    bh_px = max(1, int(round((by1 - by0) * px_per_mm_y)))
    ox_px = int(round((bx0 - cx0) * px_per_mm_x))
    oy_px = int(round((by0 - cy0) * px_per_mm_y))
    board_ratio = (bx1 - bx0) / max(1e-6, (by1 - by0))

    found = []
    seen_names = set()
    for pno in range(doc.page_count):
        pg = doc[pno]
        # 若为左右双语对照页，优先仅看左半页（英文原版）以免重复提取
        half_x = pg.rect.width * 0.55 if pg.rect.width > 900 else pg.rect.width
        caps = []
        for b in pg.get_text("blocks"):
            if b[0] >= half_x:
                continue
            txt = " ".join(b[4].split())
            if SKIP_PAT.search(txt) and not INNER_PAT.search(txt):
                continue
            m = INNER_PAT.search(txt)
            if m:
                caps.append((b[1], b[3], m.group(1).strip()))
        caps.sort(key=lambda x: x[0])

        # 也保留同半页所有 Figure 标题的 y 范围用来切分上下图
        all_caps = sorted(
            [b for b in pg.get_text("blocks") if b[0] < half_x and re.search(r"Figure\s*\d|图\s*\d", b[4])],
            key=lambda b: b[1],
        )

        for y0_cap, y1_cap, cname in caps:
            key = re.sub(r"\s+", " ", cname.lower())
            if key in seen_names:
                continue
            prev_bottom = max([c[3] for c in all_caps if c[3] < y0_cap - 5] + [45.0])
            ds = [
                d["rect"] for d in pg.get_drawings()
                if d["rect"].x1 < half_x and prev_bottom <= d["rect"].y0 and d["rect"].y1 <= y0_cap - 2
                and not (d["rect"].height < 2 and d["rect"].width > half_x * 0.8)
            ]
            if not ds:
                continue
            rx0, ry0 = min(r.x0 for r in ds), min(r.y0 for r in ds)
            rx1, ry1 = max(r.x1 for r in ds), max(r.y1 for r in ds)
            rw, rh = rx1 - rx0, ry1 - ry0
            if rw < 80 or rh < 60:
                continue
            ratio = rw / rh
            if abs(ratio - board_ratio) > 0.35 * board_ratio:
                continue

            seen_names.add(key)
            rect = fitz.Rect(rx0, ry0, rx1, ry1)
            pix = pg.get_pixmap(matrix=fitz.Matrix(bw_px / rw, bh_px / rh), clip=rect,
                                colorspace=fitz.csGRAY, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
            # 手册内层图铜皮为不同深浅的灰色(30..180)，空白/反焊盘为白色(255)，纯黑(0..15)为过孔钻孔符号而非铜皮
            # 去掉纯黑钻孔符号(拉白)并把铜皮拉黑，防止过孔中心误穿反焊盘短接到地层
            is_drill = arr < 18
            norm = np.clip((arr.astype(np.float32) - 215.0) * (255.0 / 40.0), 0, 255).astype(np.uint8)
            norm[is_drill] = 255
            sub = Image.fromarray(norm, mode="L")
            if sub.size != (bw_px, bh_px):
                sub = sub.resize((bw_px, bh_px), Image.LANCZOS)
            canvas = Image.new("L", (tw, th), 255)
            canvas.paste(sub, (ox_px, oy_px))

            idx = len(found) + 1
            lid = f"inner{idx}"
            found.append({"id": lid, "kind": lid, "name": cname, "image": canvas})
            log(f"[extra] p{pno + 1} 提取内层 {lid}: {cname} ({rw:.1f}x{rh:.1f}pt → {bw_px}x{bh_px}px)")

    doc.close()
    return found
