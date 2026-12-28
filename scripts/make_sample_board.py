# -*- coding: utf-8 -*-
"""生成一块 60×40 mm 双面测试小板（Gerber ZIP + 嘉立创格式坐标 CSV + BOM CSV），用于自测与截图。"""
import argparse
import csv
import io
import zipfile
from pathlib import Path


def _mm(v):
    """mm → RS-274X 4.4 格式整数字符串（单位 mm，4 位小数，省略小数点）。"""
    return str(int(round(v * 10000)))


def _gbr_header(comment):
    return [
        f"G04 {comment}*",
        "%FSLAX44Y44*%",
        "%MOMM*%",
        "%LPD*%",
    ]


def _draw_rect_outline(lines, x0, y0, x1, y1, ap_code="D10"):
    lines.append(f"{ap_code}*")
    lines.append(f"X{_mm(x0)}Y{_mm(y0)}D02*")
    lines.append(f"X{_mm(x1)}Y{_mm(y0)}D01*")
    lines.append(f"X{_mm(x1)}Y{_mm(y1)}D01*")
    lines.append(f"X{_mm(x0)}Y{_mm(y1)}D01*")
    lines.append(f"X{_mm(x0)}Y{_mm(y0)}D01*")


def _build_gerbers():
    W, H = 60.0, 40.0

    # ---- 器件定义 ----
    # U1: QFN-16 + 中心散热焊盘 (30, 20)
    u1_pads = [(30.0, 20.0, 2.4, 2.4)]
    for i, off in enumerate((-0.975, -0.325, 0.325, 0.975)):
        u1_pads.append((30.0 + off, 22.1, 0.35, 0.8))   # top
        u1_pads.append((30.0 + off, 17.9, 0.35, 0.8))   # bottom
        u1_pads.append((27.9, 20.0 + off, 0.8, 0.35))   # left
        u1_pads.append((32.1, 20.0 + off, 0.8, 0.35))   # right

    # 顶层贴片阻容 LED
    r1_pads = [(13.2, 28.0, 0.8, 0.9), (14.8, 28.0, 0.8, 0.9)]
    r2_pads = [(13.2, 23.0, 0.8, 0.9), (14.8, 23.0, 0.8, 0.9)]
    c1_pads = [(19.0, 28.0, 1.0, 1.3), (21.0, 28.0, 1.0, 1.3)]
    c2_pads = [(19.0, 23.0, 1.0, 1.3), (21.0, 23.0, 1.0, 1.3)]
    led1_pads = [(43.2, 28.0, 0.8, 0.9), (44.8, 28.0, 0.8, 0.9)]

    # J1: 4-pin 2.54mm 通孔排针，中心 (10, 10)
    j1_xs = [6.19, 8.73, 11.27, 13.81]
    j1_pads = [(x, 10.0, 1.7) for x in j1_xs]

    # 底层 U2: SOIC-8 (44, 14)
    u2_pads = []
    for y in (15.905, 14.635, 13.365, 12.095):
        u2_pads.append((41.3, y, 1.5, 0.6))
        u2_pads.append((46.7, y, 1.5, 0.6))
    r3_pads = [(31.2, 10.0, 0.8, 0.9), (32.8, 10.0, 0.8, 0.9)]
    c3_pads = [(37.2, 10.0, 0.8, 0.9), (38.8, 10.0, 0.8, 0.9)]

    def emit_smd_layer(comment, rect_pads, tht_circles, traces=()):
        lines = _gbr_header(comment)
        aps = {}
        next_d = 10
        if traces:
            lines.append("%ADD10C,0.2500*%")
            next_d = 11
        for _, _, w, h in rect_pads:
            key = ("R", w, h)
            if key not in aps:
                aps[key] = f"D{next_d}"
                lines.append(f"%ADD{next_d}R,{w:.4f}X{h:.4f}*%")
                next_d += 1
        for _, _, d in tht_circles:
            key = ("C", d)
            if key not in aps:
                aps[key] = f"D{next_d}"
                lines.append(f"%ADD{next_d}C,{d:.4f}*%")
                next_d += 1
        for x, y, w, h in rect_pads:
            lines.append(f"{aps[('R', w, h)]}*")
            lines.append(f"X{_mm(x)}Y{_mm(y)}D03*")
        for x, y, d in tht_circles:
            lines.append(f"{aps[('C', d)]}*")
            lines.append(f"X{_mm(x)}Y{_mm(y)}D03*")
        if traces:
            lines.append("D10*")
            for x0, y0, x1, y1 in traces:
                lines.append(f"X{_mm(x0)}Y{_mm(y0)}D02*")
                lines.append(f"X{_mm(x1)}Y{_mm(y1)}D01*")
        lines.append("M02*")
        return "\n".join(lines) + "\n"

    top_rects = u1_pads + r1_pads + r2_pads + c1_pads + c2_pads + led1_pads
    bot_rects = u2_pads + r3_pads + c3_pads
    top_traces = [
        (14.8, 28.0, 19.0, 28.0),
        (21.0, 28.0, 27.9, 20.975),
        (14.8, 23.0, 19.0, 23.0),
        (21.0, 23.0, 27.9, 19.675),
        (32.1, 20.975, 43.2, 28.0),
        (13.81, 10.0, 29.025, 17.9),
    ]
    bot_traces = [
        (32.8, 10.0, 37.2, 10.0),
        (38.8, 10.0, 41.3, 12.095),
    ]

    # 板框
    gko = _gbr_header("Board Outline") + ["%ADD10C,0.1500*%"]
    _draw_rect_outline(gko, 0.0, 0.0, W, H)
    gko.append("M02*")

    # 顶层丝印
    gto = _gbr_header("Top Silkscreen") + ["%ADD10C,0.1500*%"]
    for bx0, by0, bx1, by1 in [
        (27.2, 17.2, 32.8, 22.8),    # U1
        (12.5, 27.2, 15.5, 28.8),    # R1
        (12.5, 22.2, 15.5, 23.8),    # R2
        (18.2, 27.0, 21.8, 29.0),    # C1
        (18.2, 22.0, 21.8, 24.0),    # C2
        (42.5, 27.2, 45.5, 28.8),    # LED1
        (4.8, 8.5, 15.2, 11.5),      # J1
    ]:
        _draw_rect_outline(gto, bx0, by0, bx1, by1)
    gto.append("M02*")

    # 底层丝印
    gbo = _gbr_header("Bottom Silkscreen") + ["%ADD10C,0.1500*%"]
    for bx0, by0, bx1, by1 in [
        (42.0, 11.4, 46.0, 16.6),    # U2
        (30.5, 9.2, 33.5, 10.8),     # R3
        (36.5, 9.2, 39.5, 10.8),     # C3
    ]:
        _draw_rect_outline(gbo, bx0, by0, bx1, by1)
    gbo.append("M02*")

    # 钻孔 (Excellon)
    drl = [
        "M48",
        "METRIC,TZ",
        "T1C1.000",
        "%",
        "T1",
    ] + [f"X{x:.3f}Y10.000" for x in j1_xs] + ["M30"]

    return {
        "Gerber_BoardOutlineLayer.GKO": "\n".join(gko) + "\n",
        "Gerber_TopLayer.GTL": emit_smd_layer("Top Copper", top_rects, j1_pads, top_traces),
        "Gerber_BottomLayer.GBL": emit_smd_layer("Bottom Copper", bot_rects, j1_pads, bot_traces),
        "Gerber_TopSolderMaskLayer.GTS": emit_smd_layer("Top Mask", top_rects, j1_pads),
        "Gerber_BottomSolderMaskLayer.GBS": emit_smd_layer("Bottom Mask", bot_rects, j1_pads),
        "Gerber_TopSilkscreenLayer.GTO": "\n".join(gto) + "\n",
        "Gerber_BottomSilkscreenLayer.GBO": "\n".join(gbo) + "\n",
        "Drill_PTH_Through.DRL": "\n".join(drl) + "\n",
    }


def make_sample(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    # 1. Gerber ZIP
    zip_path = out / "sample_gerber.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in _build_gerbers().items():
            z.writestr(name, content)

    # 2. 嘉立创格式 PnP CSV (UTF-8 BOM)
    pnp_rows = [
        ["Designator", "Mid X", "Mid Y", "Layer", "Rotation", "Footprint", "Comment"],
        ["U1", "30.00mm", "20.00mm", "TopLayer", "0", "QFN-16_L4.0-W4.0-P0.65-BL-EP2.4", "DEMO_CTRL"],
        ["R1", "14.00mm", "28.00mm", "TopLayer", "0", "R0603", "10k"],
        ["R2", "14.00mm", "23.00mm", "TopLayer", "0", "R0603", "1k"],
        ["C1", "20.00mm", "28.00mm", "TopLayer", "0", "C0805", "10uF"],
        ["C2", "20.00mm", "23.00mm", "TopLayer", "0", "C0805", "100nF"],
        ["LED1", "44.00mm", "28.00mm", "TopLayer", "0", "LED_0603", "Green"],
        ["J1", "10.00mm", "10.00mm", "TopLayer", "0", "HDR-TH_4P-P2.54-V", "PWR_IN"],
        ["U2", "44.00mm", "14.00mm", "BottomLayer", "0", "SOIC-8_L4.9-W3.9-P1.27", "LM358"],
        ["R3", "32.00mm", "10.00mm", "BottomLayer", "0", "R0603", "4.7k"],
        ["C3", "38.00mm", "10.00mm", "BottomLayer", "0", "C0603", "100nF"],
    ]
    pnp_buf = io.StringIO()
    csv.writer(pnp_buf).writerows(pnp_rows)
    pnp_path = out / "sample_pnp.csv"
    pnp_path.write_bytes(b"\xef\xbb\xbf" + pnp_buf.getvalue().encode("utf-8"))

    # 3. BOM CSV
    bom_rows = [
        ["No.", "Quantity", "Comment", "Designator", "Footprint", "Value", "Manufacturer Part", "Manufacturer", "Supplier Part"],
        ["1", "1", "DEMO_CTRL", "U1", "QFN-16", "DEMO_CTRL", "DEMO-QFN16", "OpenHardware", "C100001"],
        ["2", "1", "10k", "R1", "R0603", "10k", "RC0603FR-0710KL", "YAGEO", "C25804"],
        ["3", "1", "1k", "R2", "R0603", "1k", "RC0603FR-071KL", "YAGEO", "C21190"],
        ["4", "1", "10uF", "C1", "C0805", "10uF", "CL21A106KPFNNNE", "SAMSUNG", "C15850"],
        ["5", "2", "100nF", "C2, C3", "C0805", "100nF", "CL10B104KB8NNNC", "SAMSUNG", "C1591"],
        ["6", "1", "Green", "LED1", "LED_0603", "Green", "19-217/GHC-YR1S2/3T", "EVERLIGHT", "C72043"],
        ["7", "1", "PWR_IN", "J1", "HDR-4P", "2.54mm 4P", "PZ254V-11-04P", "BOOMELE", "C492401"],
        ["8", "1", "LM358", "U2", "SOIC-8", "LM358", "LM358DR", "TI", "C7950"],
        ["9", "1", "4.7k", "R3", "R0603", "4.7k", "RC0603FR-074K7L", "YAGEO", "C23162"],
    ]
    bom_buf = io.StringIO()
    csv.writer(bom_buf).writerows(bom_rows)
    bom_path = out / "sample_bom.csv"
    bom_path.write_bytes(b"\xef\xbb\xbf" + bom_buf.getvalue().encode("utf-8"))
    return zip_path, pnp_path, bom_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", default=str(Path(__file__).resolve().parents[1] / "tests" / "sample_board"))
    args = ap.parse_args()
    z, p, b = make_sample(args.out)
    print("generated:", z, p, b)
