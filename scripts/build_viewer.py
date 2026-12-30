# -*- coding: utf-8 -*-
"""pcb-refdes-locator：生成「PCB 位号搜索 → 高亮」离线 HTML 查看器。

用法：
  # 路径 A：Altium Smart PDF（含元件书签的 PCB 图层 PDF）
  python build_viewer.py --altium-pdf BOARD_PCBlayers.pdf [--bom BOM.xlsx|BOM.csv|手册.pdf] -o out.html

  # 路径 B：Gerber 压缩包/文件夹 + 坐标文件（嘉立创EDA / Altium / KiCad）
  python build_viewer.py --gerber Gerber.zip --pnp 坐标文件.csv [--bom BOM.csv] -o out.html

  # 附加原理图与实物照片（可选，支持三视图同屏联动）
  python build_viewer.py --altium-pdf PCBlayers.pdf --sch-pdf Schematic.pdf --photo-pdf Photo.pdf -o out.html
可选：--title 标题  --theme eda|green|black|blue|red|white|purple|paper  --lang zh|en  --px-per-mm 28
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from common import DEFAULT_ON, LAYER_KINDS, kind_base, mask_webp_data_url, nat_key, types_table  # noqa: E402

THEMES = ["eda", "green", "black", "blue", "red", "white", "purple", "paper"]


def build(args, log=print):
    if args.altium_pdf:
        import src_altium_pdf
        board = src_altium_pdf.extract(args.altium_pdf, px_per_mm=args.px_per_mm or 28.35, log=log)
        sources = [Path(args.altium_pdf).name]
    else:
        if not args.pnp:
            raise SystemExit("Gerber 模式需要同时提供 --pnp 坐标文件")
        import src_gerber
        board = src_gerber.extract(args.gerber, args.pnp, px_per_mm=args.px_per_mm, log=log)
        sources = [Path(args.gerber).name, Path(args.pnp).name]

    bom = {}
    if args.bom:
        from bom import load_bom
        for b in args.bom:
            part = load_bom(b, log)
            bom.update({k: v for k, v in part.items() if k not in bom})
            sources.append(Path(b).name)

    comps = sorted(board["components"], key=lambda c: nat_key(c["ref"]))
    for c in comps:
        rec = bom.get(c["ref"].upper())
        if rec:
            c["bom"] = rec
        elif c.get("pnp"):
            c["bom"] = {k2: c["pnp"][k1] for k1, k2 in (("val", "value"), ("fp", "pkg")) if c["pnp"].get(k1)}
            c["bom"]["_fromPnp"] = True
        c.pop("pnp", None)

    if getattr(args, "extra_layers_pdf", None):
        import src_extra_layers
        ref_im = next((L["image"] for L in board["layers"] if L["kind"] in ("top_cu", "bot_cu", "top_silk")), board["layers"][0]["image"])
        extra_layers = src_extra_layers.extract(
            args.extra_layers_pdf, board["clip"], board["outline"], ref_im.size, log=log
        )
        if extra_layers:
            insert_at = next((i + 1 for i, L in enumerate(board["layers"]) if L["kind"] == "top_cu"), len(board["layers"]))
            board["layers"][insert_at:insert_at] = extra_layers
            sources.append(Path(args.extra_layers_pdf).name)

    nets = None
    named_nets = 0
    power_nets = 0
    if not getattr(args, "no_nets", False):
        import net_trace
        nets = net_trace.build_net_maps(board, log=log)
        if nets:
            import net_names
            named_nets, power_nets = net_names.assign_net_names(
                board, nets, sch_pdf=getattr(args, "sch_pdf", None),
                netlist_path=getattr(args, "netlist", None), log=log
            )

    layers = []
    total = 0
    for L in board["layers"]:
        src, size = mask_webp_data_url(L["image"])
        total += size
        kb = kind_base(L["kind"])
        zh, en = LAYER_KINDS.get(kb, LAYER_KINDS["other"])
        if kb == "inner":
            n = L["kind"][5:] or "1"
            lbl = L["name"] if L["name"] and not L["name"].lower().endswith((".gbr", ".g1", ".g2", ".g3", ".g4")) else ""
            zh = f"内层 {n}" + (f" · {lbl}" if lbl else "")
            en = f"Inner {n}" + (f" · {lbl}" if lbl else "")
        layers.append({"id": L["id"], "kind": L["kind"], "base": kb, "zh": zh, "en": en, "file": L["name"],
                       "on": kb in DEFAULT_ON, "src": src})
        log(f"[layer] {L['id']:10s} {L['image'].width}x{L['image'].height}  {size / 1024:.0f} KB  ({L['name']})")

    if bom:
        missing = [c["ref"] for c in comps if c["ref"].upper() not in bom]
        extra = sorted(set(bom) - {c["ref"].upper() for c in comps}, key=nat_key)
        log(f"[bom] 已匹配 {len(comps) - len(missing)}/{len(comps)}；PCB 有但 BOM 无：{len(missing)}；BOM 有但 PCB 无：{len(extra)}"
            + (f"（{', '.join(extra[:15])}{' …' if len(extra) > 15 else ''}）" if extra else ""))

    schematic = None
    if getattr(args, "sch_pdf", None):
        import src_schematic
        schematic = src_schematic.extract(args.sch_pdf, known_refs=[c["ref"] for c in comps], log=log)
        sources.append(Path(args.sch_pdf).name)

    photo = None
    if getattr(args, "photo_pdf", None) or getattr(args, "photo_top", None) or getattr(args, "photo_bottom", None):
        import src_photo
        photo = src_photo.extract(
            photo_pdf=getattr(args, "photo_pdf", None),
            photo_top=getattr(args, "photo_top", None),
            photo_bottom=getattr(args, "photo_bottom", None),
            log=log,
        )
        for p in (getattr(args, "photo_pdf", None), getattr(args, "photo_top", None), getattr(args, "photo_bottom", None)):
            if p:
                sources.append(Path(p).name)

    data = {
        "app": "pcb-refdes-locator",
        "title": args.title or board.get("title") or Path(sources[0]).stem,
        "sourceType": board["sourceType"],
        "sources": sources,
        "generated": datetime.date.today().isoformat(),
        "clip": [round(v, 3) for v in board["clip"]],
        "outline": [round(v, 3) for v in board["outline"]],
        "coordMode": board["coordMode"],
        "layers": layers,
        "types": types_table(comps),
        "components": comps,
        "nets": nets,
        "schematic": schematic,
        "photo": photo,
        "defaults": {"theme": args.theme, "lang": args.lang},
    }
    tpl = (HERE / "viewer_template.html").read_text(encoding="utf-8")
    html = tpl.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    html = html.replace("__TITLE__", data["title"].replace("<", "&lt;"))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")

    sides = {}
    for c in comps:
        sides[c["side"]] = sides.get(c["side"], 0) + 1
    summary = {
        "output": str(out), "sizeMB": round(out.stat().st_size / 1048576, 2), "components": len(comps),
        "withPads": sum(1 for c in comps if c["pads"]), "sides": sides, "layers": [l["id"] for l in layers],
        "withBom": sum(1 for c in comps if c.get("bom") and not c["bom"].get("_fromPnp")),
        "schItems": len(schematic["items"]) if schematic else 0,
        "photoSides": list(photo.keys()) if photo else [],
        "nets": len(nets["nets"]) if nets else 0,
        "namedNets": named_nets,
        "powerNets": power_nets,
    }
    log("[done] " + json.dumps(summary, ensure_ascii=False))
    if board.get("_tmp"):
        board["_tmp"].cleanup()
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成 PCB 位号搜索高亮 HTML（Altium Smart PDF 或 Gerber + 坐标文件）")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--altium-pdf", help="Altium Smart PDF（PCB 图层打印，需含元件书签）")
    src.add_argument("--gerber", help="Gerber 压缩包 .zip 或解压后的文件夹")
    ap.add_argument("--pnp", help="坐标文件（Pick and Place，CSV/TXT/XLSX），Gerber 模式必填")
    ap.add_argument("--bom", action="append", help="BOM（CSV/XLSX/PDF），可多次指定")
    ap.add_argument("--sch-pdf", help="原理图 PDF（Altium Smart PDF 或嘉立创矢量 PDF）")
    ap.add_argument("--photo-pdf", help="实物电路板照片 PDF（第1页正面，第2页背面）")
    ap.add_argument("--photo-top", help="实物电路板正面照片（PNG/JPG/WEBP）")
    ap.add_argument("--photo-bottom", help="实物电路板背面照片（PNG/JPG/WEBP）")
    ap.add_argument("--extra-layers-pdf", help="补充内层矢量 PDF（如用户手册中的内层走线/地层图）")
    ap.add_argument("--netlist", help="可选网表文件（IPC-D-356 / CSV / TXT），用于为铜皮网络命名")
    ap.add_argument("--no-nets", action="store_true", help="跳过自动物理铜皮网络追踪")
    ap.add_argument("-o", "--output", required=True, help="输出 HTML 路径")
    ap.add_argument("--title", help="页面标题")
    ap.add_argument("--theme", default="eda", choices=THEMES, help="默认配色方案")
    ap.add_argument("--lang", default="zh", choices=["zh", "en"], help="默认界面语言")
    ap.add_argument("--px-per-mm", type=float, help="图层图片分辨率（像素/毫米）")
    args = ap.parse_args(argv)
    build(args)


if __name__ == "__main__":
    main()
