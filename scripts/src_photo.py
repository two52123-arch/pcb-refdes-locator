# -*- coding: utf-8 -*-
"""实物电路板照片提取与板边自动识别（正/反两面）。"""
import base64
import io
from pathlib import Path

import pymupdf as fitz
from PIL import Image


def _detect_board_corners(im):
    """在白底/浅底正视照片上识别 PCB 四条板边，自动剔除伸出板外的接插件。

    返回 4 个角点 [[x0,y0],[x1,y0],[x1,y1],[x0,y1]]（像素坐标，顺时针从左上起）。
    """
    w, h = im.size
    rgb = im.convert("RGB")
    px = rgb.load()
    # 采样四角判断是否为浅色背景
    corners_bg = [px[x, y] for x in (2, max(2, w - 3)) for y in (2, max(2, h - 3))]
    avg_lum = sum(sum(c) / 3.0 for c in corners_bg) / 4.0
    if avg_lum < 190:
        return [[0, 0], [w, 0], [w, h], [0, h]]

    # 按行/列统计非浅色像素占比，>50% 认为是板体本身（接插件仅占局部宽度）
    thr = 228
    row_cnt = [sum(1 for x in range(0, w, 2) if not (px[x, y][0] > thr and px[x, y][1] > thr and px[x, y][2] > thr))
               for y in range(h)]
    col_cnt = [sum(1 for y in range(0, h, 2) if not (px[x, y][0] > thr and px[x, y][1] > thr and px[x, y][2] > thr))
               for x in range(w)]
    ys = [y for y, c in enumerate(row_cnt) if c > (w / 2.0) * 0.5]
    xs = [x for x, c in enumerate(col_cnt) if c > (h / 2.0) * 0.5]
    if not xs or not ys:
        return [[0, 0], [w, 0], [w, h], [0, h]]

    x0, x1, y0, y1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
    if (x1 - x0) < w * 0.3 or (y1 - y0) < h * 0.3:
        return [[0, 0], [w, 0], [w, h], [0, h]]
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _encode_photo(im, max_dim=1600):
    w, h = im.size
    scale = min(1.0, max_dim / float(max(w, h)))
    if scale < 1.0:
        im = im.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.LANCZOS)
    im = im.convert("RGB")
    corners = _detect_board_corners(im)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=88, method=6)
    data_url = "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()
    return {"w": im.width, "h": im.height, "corners": corners, "src": data_url}, len(buf.getvalue())


def _image_from_pdf_page(doc, page, max_dim=1600):
    imgs = page.get_images(full=True)
    if len(imgs) == 1:
        raw = doc.extract_image(imgs[0][0])
        return Image.open(io.BytesIO(raw["image"]))
    z = min(3.0, max_dim / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def extract(photo_pdf=None, photo_top=None, photo_bottom=None, max_dim=1600, log=print):
    out = {}
    if photo_pdf:
        doc = fitz.open(photo_pdf)
        if doc.page_count >= 1:
            rec, sz = _encode_photo(_image_from_pdf_page(doc, doc[0], max_dim), max_dim)
            out["top"] = rec
            log(f"[photo] 正面 {rec['w']}x{rec['h']}  {sz/1024:.0f} KB  板角={rec['corners'][0]}..{rec['corners'][2]}")
        if doc.page_count >= 2:
            rec, sz = _encode_photo(_image_from_pdf_page(doc, doc[1], max_dim), max_dim)
            out["bottom"] = rec
            log(f"[photo] 背面 {rec['w']}x{rec['h']}  {sz/1024:.0f} KB  板角={rec['corners'][0]}..{rec['corners'][2]}")
        doc.close()
    if photo_top:
        rec, sz = _encode_photo(Image.open(photo_top), max_dim)
        out["top"] = rec
        log(f"[photo] 正面({Path(photo_top).name}) {rec['w']}x{rec['h']}  {sz/1024:.0f} KB")
    if photo_bottom:
        rec, sz = _encode_photo(Image.open(photo_bottom), max_dim)
        out["bottom"] = rec
        log(f"[photo] 背面({Path(photo_bottom).name}) {rec['w']}x{rec['h']}  {sz/1024:.0f} KB")
    return out if out else None
