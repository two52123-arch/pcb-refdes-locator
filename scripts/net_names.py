# -*- coding: utf-8 -*-
"""自动网络命名：从网表 (--netlist) 或原理图 PDF (Altium Ports/电源标签 / 矢量文字) 为物理铜皮网络命名。"""
import csv
import math
import re
from pathlib import Path

import pymupdf as fitz

POWER_RE = re.compile(
    r"^("
    r"P?GND|AGND|DGND|CGND|EGND|SGND|VSS|GNDA|GNDD|"
    r"V?IN|V?OUT|V?SYS|V?BAT|BAT|SYS|VAC|VCC(?:_\w+)?|VDD(?:_\w+)?|VBUS|VPP|VEE|AVCC|AVDD|DVDD|"
    r"3V3\w*|5V\w*|12V\w*|24V\w*|48V\w*|\d{1,2}V\d{1,2}|PP\d{1,2}V\w*|"
    r"REGN|SW\d{1,2}|DRV_SUP|EXT_DRV|VBAT_?\w*|VSYS_?\w*|VIN_?\w*|VOUT_?\w*"
    r")$",
    re.I,
)

# 原理图上常见的信号/电源标签过滤（避免把普通电阻阻值、说明文字、位号当成网络名）
SKIP_WORD_RE = re.compile(
    r"^("
    r"[RCLUDQJY]\d+|TP\d+|JP\d+|SH\d+|FID\d+|MH\d+|H\d+|LBL\d+|"
    r"\d+(\.\d+)?[kKmMuUnNpPfFΩVAW%]?|"
    r"SHEET|TITLE|SIZE|REV|DATE|PAGE|OF|DRAWING|NUMBER|FILE|NOTES?|NOTE|DNP|"
    r"THE|AND|FOR|WITH|FROM|TO|IN|ON|AT|OR|BY|IS|ARE|NOT|SEE|USER|GUIDE"
    r")$",
    re.I,
)


def is_power_name(name):
    return bool(name and POWER_RE.match(name.strip()))


def _load_netlist(path, log):
    """解析通用网表文件，返回 { (REF, PIN): net_name }。支持 CSV/TSV、IPC-D-356、文本。"""
    p = Path(path)
    if not p.exists():
        log(f"[netname] 网表文件不存在: {path}")
        return {}
    text = p.read_text(encoding="utf-8-sig", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    mapping = {}

    # 1. IPC-D-356 检测（常见记录以 317 / 327 / 367 开头）
    if any(ln.startswith(("317", "327", "367")) and len(ln) > 30 for ln in lines[:40]):
        for ln in lines:
            if not ln.startswith(("317", "327", "367")):
                continue
            net = ln[3:17].strip()
            rest = ln[20:].strip()
            m = re.match(r"^([A-Za-z0-9_]+)\s*-\s*([A-Za-z0-9_]+)", rest)
            if net and m:
                mapping[(m.group(1).upper(), m.group(2).upper())] = net
        if mapping:
            log(f"[netname] 从 IPC-D-356 网表加载 {len(mapping)} 条引脚映射")
            return mapping

    # 2. CSV / TSV 检测
    delim = "\t" if "\t" in lines[0] else ("," if "," in lines[0] else None)
    if delim:
        rows = list(csv.reader(lines, delimiter=delim))
        hdr = [c.strip().lower() for c in rows[0]]
        ref_i = next((i for i, h in enumerate(hdr) if h in ("ref", "designator", "component", "part", "位号")), None)
        pin_i = next((i for i, h in enumerate(hdr) if h in ("pin", "pad", "pin_num", "引脚")), None)
        net_i = next((i for i, h in enumerate(hdr) if h in ("net", "netname", "net_name", "signal", "网络", "网络名")), None)
        start = 1 if (ref_i is not None and pin_i is not None and net_i is not None) else 0
        if start == 0 and len(rows[0]) >= 3:
            ref_i, pin_i, net_i = 0, 1, 2
        if net_i is not None:
            for r in rows[start:]:
                if len(r) > max(ref_i, pin_i, net_i):
                    ref, pin, net = r[ref_i].strip().upper(), r[pin_i].strip().upper(), r[net_i].strip()
                    if ref and pin and net:
                        mapping[(ref, pin)] = net
            if mapping:
                log(f"[netname] 从 CSV/TSV 网表加载 {len(mapping)} 条引脚映射")
                return mapping

    # 3. 简单文本格式：`NET_NAME: R1-1 C2-2`
    for ln in lines:
        if ":" in ln:
            net, rhs = ln.split(":", 1)
            net = net.strip()
            for tok in re.split(r"[\s,;]+", rhs.strip()):
                if "-" in tok:
                    ref, pin = tok.split("-", 1)
                    if ref and pin and net:
                        mapping[(ref.strip().upper(), pin.strip().upper())] = net
    if mapping:
        log(f"[netname] 从文本网表加载 {len(mapping)} 条引脚映射")
    return mapping


def _hidden_pins_on_page(page):
    """提取 Altium Smart PDF 单页隐藏引脚与元件坐标：{ (REF, PIN): (cx, cy) }。"""
    words = {}
    cur, box = "", None

    def flush():
        nonlocal cur, box
        if cur:
            words.setdefault(cur, []).append(box)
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

    pins = []  # [(ref, pin, cx, cy)]
    for w, bs in words.items():
        m = re.match(r"^PI([A-Za-z]+\d+[A-Za-z]*)0(\d+)$", w, re.I)
        if m:
            ref, pin = m.group(1).upper(), m.group(2).upper()
            for x0, y0, x1, y1 in bs:
                pins.append((ref, pin, (x0 + x1) * 0.5, (y0 + y1) * 0.5))
    return pins


def _extract_sch_labels(sch_pdf, known_refs, log):
    """从原理图 PDF 提取 (ref, pin) -> [(label, weight, page_idx, bbox), ...]。"""
    doc = fitz.open(sch_pdf)
    toc = doc.get_toc(simple=False)
    port_names = set()
    port_starts = [i for i, e in enumerate(toc) if e[1].strip().lower() == "ports"]
    for pi in port_starts:
        plvl = toc[pi][0]
        for e in toc[pi + 1:]:
            if e[0] <= plvl:
                break
            if e[0] == plvl + 1:
                port_names.add(e[1].strip().upper())

    known_up = {r.upper() for r in (known_refs or ())}
    pin_votes = {}  # (ref, pin) -> [(label, weight, pi, box)]
    is_altium = False

    for pi in range(doc.page_count):
        pg = doc[pi]
        pins = _hidden_pins_on_page(pg)
        if pins:
            is_altium = True
        words = pg.get_text("words")

        # 收集候选网络标签文字
        cand_words = []
        for x0, y0, x1, y1, txt, *_ in words:
            w = txt.strip()
            wu = w.upper()
            if len(wu) < 2 or len(wu) > 22:
                continue
            if wu in known_up or SKIP_WORD_RE.match(wu):
                continue
            if wu in port_names:
                cand_words.append((w, 3.0, (x0, y0, x1, y1)))
            elif is_power_name(wu):
                cand_words.append((w, 2.8, (x0, y0, x1, y1)))
            elif re.match(r"^/?[A-Z][A-Z0-9_]{1,14}$", wu) and not re.match(r"^\d", wu):
                cand_words.append((w, 1.2, (x0, y0, x1, y1)))

        if pins:
            for lbl, wt, (x0, y0, x1, y1) in cand_words:
                lx, ly = (x0 + x1) * 0.5, (y0 + y1) * 0.5
                best = None
                best_d = 58.0
                for ref, pin, px, py in pins:
                    d = math.hypot(lx - px, ly - py)
                    if d < best_d:
                        best_d = d
                        best = (ref, pin)
                if best:
                    score = wt * (1.2 if best[0].startswith(("TP", "J")) else 1.0) * (1.0 - best_d / 90.0)
                    pin_votes.setdefault(best, []).append((lbl, score, pi, [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]))
        else:
            # 通用矢量 PDF 兜底：找页内器件位号文字，把附近电源/端口词关联到该器件第 1 脚
            ref_pts = []
            for x0, y0, x1, y1, txt, *_ in words:
                wu = txt.strip().upper()
                if wu in known_up:
                    ref_pts.append((wu, "1", (x0 + x1) * 0.5, (y0 + y1) * 0.5))
            for lbl, wt, (x0, y0, x1, y1) in cand_words:
                if wt < 2.5:
                    continue
                lx, ly = (x0 + x1) * 0.5, (y0 + y1) * 0.5
                best = None
                best_d = 48.0
                for ref, pin, px, py in ref_pts:
                    d = math.hypot(lx - px, ly - py)
                    if d < best_d:
                        best_d = d
                        best = (ref, pin)
                if best:
                    pin_votes.setdefault(best, []).append((lbl, wt * (1.0 - best_d / 80.0), pi, [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]))

    doc.close()
    mode = "Altium Smart PDF" if is_altium else "矢量 PDF"
    log(f"[netname] 从{mode}原理图提取 {len(pin_votes)} 个引脚的网络标签候选（端口库 {len(port_names)} 个）")
    return pin_votes


def assign_net_names(board, nets, sch_pdf=None, netlist_path=None, log=print):
    """为 nets['nets'] 注入 name / aliases / isPower / schSpots，返回 (named_count, power_count)。"""
    if not nets or not nets.get("nets"):
        return 0, 0

    pin_to_net = {}
    for nid, info in nets["nets"].items():
        for rp in info.get("pins", []):
            if "-" in rp:
                ref, pin = rp.split("-", 1)
                pin_to_net[(ref.upper(), pin.upper())] = nid

    # 1. 网表直连（最高优先级）
    netlist_map = _load_netlist(netlist_path, log) if netlist_path else {}
    net_votes = {}   # nid -> { name_upper: (display_name, score) }
    net_spots = {}   # nid -> { name_upper: [(pi, box), ...] }

    for (ref, pin), net_name in netlist_map.items():
        nid = pin_to_net.get((ref, pin))
        if nid:
            nu = net_name.upper()
            cur = net_votes.setdefault(nid, {}).get(nu, (net_name, 0.0))
            net_votes[nid][nu] = (net_name, cur[1] + 10.0)

    # 2. 原理图自动提取
    if sch_pdf:
        known_refs = [c["ref"] for c in board["components"]]
        pin_votes = _extract_sch_labels(sch_pdf, known_refs, log)
        for (ref, pin), cands in pin_votes.items():
            nid = pin_to_net.get((ref, pin))
            if not nid:
                continue
            for lbl, score, pi, box in cands:
                lu = lbl.upper()
                cur = net_votes.setdefault(nid, {}).get(lu, (lbl, 0.0))
                net_votes[nid][lu] = (lbl, cur[1] + score)
                net_spots.setdefault(nid, {}).setdefault(lu, []).append({"p": pi, "b": box})

    named_cnt = 0
    power_cnt = 0
    for nid, info in nets["nets"].items():
        votes = net_votes.get(nid)
        if not votes:
            continue
        ranked = sorted(
            votes.items(),
            key=lambda kv: (1 if is_power_name(kv[1][0]) else 0, kv[1][1]),
            reverse=True,
        )
        primary_u, (primary_name, _) = ranked[0]
        aliases = [disp for _, (disp, sc) in ranked[1:5] if disp.upper() != primary_u and sc >= 2.0]
        info["name"] = primary_name
        if aliases:
            info["aliases"] = aliases
        if is_power_name(primary_name) or any(is_power_name(a) for a in aliases):
            info["isPower"] = True
            power_cnt += 1
        spots = net_spots.get(nid, {}).get(primary_u, [])
        if spots:
            # 去重并限制最多 12 个原理图热点
            seen_s = set()
            uniq_spots = []
            for sp in spots:
                k = (sp["p"], round(sp["b"][0]), round(sp["b"][1]))
                if k not in seen_s:
                    seen_s.add(k)
                    uniq_spots.append(sp)
                    if len(uniq_spots) >= 12:
                        break
            info["schSpots"] = uniq_spots
        named_cnt += 1

    log(f"[netname] 成功命名 {named_cnt}/{len(nets['nets'])} 个网络（电源/地/开关节点 {power_cnt} 个）")
    return named_cnt, power_cnt
