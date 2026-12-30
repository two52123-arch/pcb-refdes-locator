# -*- coding: utf-8 -*-
"""全自动物理铜皮跨层连通追踪（无网表也可实现点击焊盘 → 跨层网络 X-Ray 高亮）。"""
import base64
import io

import numpy as np
from PIL import Image


def _ccl_4conn(mask):
    """快速 4-连通域标记（行游程 + 并查集），返回 (labels_int32, num_labels)。"""
    h, w = mask.shape
    padded = np.zeros((h, w + 2), dtype=np.int8)
    padded[:, 1:-1] = mask.astype(np.int8)
    diff = np.diff(padded, axis=1)
    ys_s, xs_s = np.where(diff == 1)
    _, xs_e = np.where(diff == -1)

    n = len(ys_s)
    if n == 0:
        return np.zeros((h, w), dtype=np.int32), 0

    parent = list(range(n + 1))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    # 按行分组做双指针区间重叠合并
    row_ranges = [[] for _ in range(h)]
    for idx in range(n):
        row_ranges[int(ys_s[idx])].append((int(xs_s[idx]), int(xs_e[idx]), idx + 1))

    for y in range(1, h):
        prev = row_ranges[y - 1]
        cur = row_ranges[y]
        if not prev or not cur:
            continue
        i = j = 0
        lp, lc = len(prev), len(cur)
        while i < lp and j < lc:
            ax0, ax1, aid = prev[i]
            bx0, bx1, bid = cur[j]
            if ax1 > bx0 and bx1 > ax0:
                union(aid, bid)
            if ax1 < bx1:
                i += 1
            else:
                j += 1

    remap = np.zeros(n + 1, dtype=np.int32)
    nxt = 1
    for idx in range(1, n + 1):
        r = find(idx)
        if r == idx:
            remap[idx] = nxt
            nxt += 1
    for idx in range(1, n + 1):
        r = find(idx)
        if r != idx:
            remap[idx] = remap[r]

    labels = np.zeros((h, w), dtype=np.int32)
    for idx in range(n):
        labels[ys_s[idx], xs_s[idx]:xs_e[idx]] = remap[idx + 1]
    return labels, nxt - 1


def _extract_drill_centers(board, nw, nh):
    """返回网格坐标系下的过孔/钻孔中心列表 [(vx, vy), ...]。"""
    cx, cy, cw, ch = board["clip"]
    sx, sy = nw / cw, nh / ch
    pts = []

    if board.get("drills"):
        for x, y, _ in board["drills"]:
            vx, vy = int(round((x - cx) * sx)), int(round((y - cy) * sy))
            if 0 <= vx < nw and 0 <= vy < nh:
                pts.append((vx, vy))
    else:
        dr_layers = [L for L in board["layers"] if L["kind"] == "drill"]
        for L in dr_layers:
            im = L["image"].resize((nw, nh), Image.BILINEAR)
            arr = np.asarray(im, dtype=np.uint8)
            lbl, n = _ccl_4conn(arr < 180)
            if n > 0:
                areas = np.bincount(lbl.ravel())
                ys, xs = np.mgrid[0:nh, 0:nw]
                sum_x = np.bincount(lbl.ravel(), weights=xs.ravel())
                sum_y = np.bincount(lbl.ravel(), weights=ys.ravel())
                for k in range(1, n + 1):
                    a = areas[k]
                    if 1 <= a <= 120:
                        pts.append((int(round(sum_x[k] / a)), int(round(sum_y[k] / a))))

    # 补充全部 THT 焊盘中心（保证通孔插件必跨层连通）
    for c in board["components"]:
        if c["side"] == "THT":
            for p in c["pads"]:
                b = p["b"]
                vx = int(round(((b[0] + b[2]) * 0.5 - cx) * sx))
                vy = int(round(((b[1] + b[3]) * 0.5 - cy) * sy))
                if 0 <= vx < nw and 0 <= vy < nh:
                    pts.append((vx, vy))
    return pts


def build_net_maps(board, max_dim=1300, log=print):
    """为所有铜层构建跨层连通网络索引和 16-bit PNG 标签图。"""
    cu_layers = [L for L in board["layers"] if L["kind"] == "top_cu" or L["kind"] == "bot_cu" or L["kind"].startswith("inner")]
    if not cu_layers:
        return None

    cx, cy, cw, ch = board["clip"]
    scale = min(1.0, max_dim / max(cw, ch))
    # 用第一张铜层宽高比例确定网格尺寸
    ref_im = cu_layers[0]["image"]
    s_px = min(1.0, max_dim / max(ref_im.width, ref_im.height))
    nw = max(1, int(round(ref_im.width * s_px)))
    nh = max(1, int(round(ref_im.height * s_px)))

    layer_labels = []
    areas_all = []
    offsets = [0]
    for L in cu_layers:
        im = L["image"].resize((nw, nh), Image.NEAREST)
        arr = np.asarray(im, dtype=np.uint8)
        lbl, n = _ccl_4conn(arr < 128)
        layer_labels.append((L, lbl, n))
        areas_all.append(np.bincount(lbl.ravel()) if n > 0 else np.zeros(1, dtype=np.int64))
        offsets.append(offsets[-1] + n)

    total_local = offsets[-1]
    if total_local == 0:
        return None

    parent = list(range(total_local + 1))
    is_inner = [L["kind"].startswith("inner") for L, _, _ in layer_labels]
    root_outer_area = np.zeros(total_local + 1, dtype=np.int64)
    for idx, (_, _, n) in enumerate(layer_labels):
        if not is_inner[idx] and n > 0:
            root_outer_area[offsets[idx] + 1:offsets[idx] + n + 1] = areas_all[idx][1:n + 1]

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b, guard_outer=False):
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if guard_outer and root_outer_area[ra] >= 20000 and root_outer_area[rb] >= 20000:
            return
        if ra < rb:
            parent[rb] = ra
            root_outer_area[ra] += root_outer_area[rb]
        else:
            parent[ra] = rb
            root_outer_area[rb] += root_outer_area[ra]

    # 三阶段分策略过孔桥接：
    # Pass 1a：外层(top/bot)直连；Pass 1b：内层细走线/小焊盘(30..7999px)用 ring5 桥接(带外层大铜皮防误并保护)；
    # Pass 2：内层大铜皮(>=8000px)按过孔多数投票归属到主网络，防反焊盘擦边误连。
    ring3 = [(dx, dy) for dy in range(-3, 4) for dx in range(-3, 4) if 2.0 <= dx * dx + dy * dy <= 9.0]
    ring5 = [(dx, dy) for dy in range(-5, 6) for dx in range(-5, 6) if dx * dx + dy * dy <= 25]
    ring6 = [(dx, dy) for dy in range(-6, 7) for dx in range(-6, 7) if dx * dx + dy * dy <= 36]
    vias = _extract_drill_centers(board, nw, nh)
    via_touched = []
    via_inner_small = []
    via_inner_pour = []
    via_out_primary = []
    bridged = 0
    for vx, vy in vias:
        out_g = []
        in_small = []
        in_pour = []
        for idx, (L, lbl, _) in enumerate(layer_labels):
            if not is_inner[idx]:
                vals = []
                for dx, dy in ring3:
                    xx, yy = vx + dx, vy + dy
                    if 0 <= xx < nw and 0 <= yy < nh:
                        v = int(lbl[yy, xx])
                        if v > 0:
                            vals.append(v)
                if len(vals) >= 6:
                    best_l = max(set(vals), key=vals.count)
                    out_g.append(offsets[idx] + best_l)
            else:
                areas = areas_all[idx]
                p_vals = []
                for dx, dy in ring3:
                    xx, yy = vx + dx, vy + dy
                    if 0 <= xx < nw and 0 <= yy < nh:
                        v = int(lbl[yy, xx])
                        if v > 0 and areas[v] >= 8000:
                            p_vals.append(v)
                if len(p_vals) >= 19:
                    best_l = max(set(p_vals), key=p_vals.count)
                    in_pour.append((offsets[idx] + best_l, len(p_vals)))

                s_vals = []
                for dx, dy in ring5:
                    xx, yy = vx + dx, vy + dy
                    if 0 <= xx < nw and 0 <= yy < nh:
                        v = int(lbl[yy, xx])
                        if v > 0 and 30 <= areas[v] < 8000:
                            s_vals.append(v)
                if len(s_vals) >= 4:
                    best_l = max(set(s_vals), key=s_vals.count)
                    in_small.append(offsets[idx] + best_l)

        if len(out_g) >= 2:
            bridged += 1
            for g in out_g[1:]:
                union(out_g[0], g, guard_outer=False)
        if out_g and in_small:
            via_inner_small.append((out_g[0], in_small))
        elif len(in_small) >= 2:
            via_inner_small.append((in_small[0], in_small[1:]))
        if out_g and in_pour:
            via_inner_pour.append((out_g[0], in_pour))
        if out_g:
            via_out_primary.append((vx, vy, out_g[0]))
            via_touched.append((vx, vy, out_g[0]))
        elif in_small:
            via_touched.append((vx, vy, in_small[0]))
        elif in_pour:
            via_touched.append((vx, vy, in_pour[0][0]))

    for base, s_list in via_inner_small:
        bridged += 1
        for g in s_list:
            union(base, g, guard_outer=True)

    # Pass 1c：仅对仍未连到任何外层的孤立内层细走线(30..7999px)，用 ring6(min_nz=2) 兜底桥接
    for vx, vy, og in via_out_primary:
        for idx, (L, lbl, _) in enumerate(layer_labels):
            if not is_inner[idx]:
                continue
            areas = areas_all[idx]
            s_vals = []
            for dx, dy in ring6:
                xx, yy = vx + dx, vy + dy
                if 0 <= xx < nw and 0 <= yy < nh:
                    v = int(lbl[yy, xx])
                    if v > 0 and 30 <= areas[v] < 8000:
                        g = offsets[idx] + v
                        if root_outer_area[find(g)] == 0:
                            s_vals.append(g)
            if len(s_vals) >= 2:
                best_g = max(set(s_vals), key=s_vals.count)
                union(og, best_g, guard_outer=True)

    pour_votes = {}
    for sg, pt_list in via_inner_pour:
        r = find(sg)
        for pg, rcnt in pt_list:
            pour_votes.setdefault(pg, {}).setdefault(r, []).append(rcnt)

    for pg, rmap in pour_votes.items():
        ranked = sorted(rmap.items(), key=lambda kv: (len(kv[1]), sum(kv[1])), reverse=True)
        best_r, best_cnts = ranked[0]
        union(pg, best_r, guard_outer=False)
        bridged += 1
        max_v = len(best_cnts)
        for r, cnts in ranked[1:]:
            if len(cnts) >= max(5, int(0.10 * max_v)) and (sum(cnts) / len(cnts)) >= 20.0:
                union(pg, r, guard_outer=False)

    # 映射每个器件焊盘到全局 root
    sx, sy = nw / cw, nh / ch
    pad_roots = {}
    top_idx = next((i for i, (L, _, _) in enumerate(layer_labels) if L["kind"] == "top_cu"), None)
    bot_idx = next((i for i, (L, _, _) in enumerate(layer_labels) if L["kind"] == "bot_cu"), None)

    for c in board["components"]:
        if not c["pads"]:
            continue
        if c["side"] == "T" and top_idx is not None:
            cand_idxs = [top_idx]
        elif c["side"] == "B" and bot_idx is not None:
            cand_idxs = [bot_idx]
        else:
            cand_idxs = [i for i in (top_idx, bot_idx) if i is not None] or list(range(len(layer_labels)))

        for p in c["pads"]:
            b = p["b"]
            px0 = max(0, int((b[0] - cx) * sx))
            px1 = min(nw, int((b[2] - cx) * sx) + 1)
            py0 = max(0, int((b[1] - cy) * sy))
            py1 = min(nh, int((b[3] - cy) * sy) + 1)
            if px1 <= px0:
                px1 = min(nw, px0 + 1)
            if py1 <= py0:
                py1 = min(nh, py0 + 1)
            best_root = 0
            best_cnt = 0
            for idx in cand_idxs:
                _, lbl, _ = layer_labels[idx]
                nz = lbl[py0:py1, px0:px1]
                nz = nz[nz > 0]
                if nz.size > best_cnt:
                    vals, cnts = np.unique(nz, return_counts=True)
                    best_cnt = int(cnts.max())
                    best_root = find(offsets[idx] + int(vals[np.argmax(cnts)]))
            if best_root > 0:
                pad_roots[(c["ref"], p["n"])] = best_root

    # 统计有效全局网络（有焊盘连接或面积 >= 15 像素）
    valid_roots = set(pad_roots.values())
    root_map = {}
    for idx, (_, lbl, n) in enumerate(layer_labels):
        if n == 0:
            continue
        areas = np.bincount(lbl.ravel())
        for loc in range(1, n + 1):
            r = find(offsets[idx] + loc)
            if r in valid_roots or areas[loc] >= 15:
                if r not in root_map:
                    root_map[r] = len(root_map) + 1

    # 写回焊盘 netId，构建 nets 索引
    nets = {}
    for c in board["components"]:
        for p in c["pads"]:
            r = pad_roots.get((c["ref"], p["n"]))
            nid = root_map.get(r, 0) if r else 0
            if nid > 0:
                p["net"] = nid
                rec = nets.setdefault(str(nid), {"layers": [], "pins": []})
                rec["pins"].append(f"{c['ref']}-{p['n']}")

    # 为每层铜皮生成 16-bit PNG 标签图并记录每个网络经过的层
    out_layers = []
    for idx, (L, lbl, n) in enumerate(layer_labels):
        lut = np.zeros(n + 1, dtype=np.uint16)
        touched_nets = set()
        for loc in range(1, n + 1):
            nid = root_map.get(find(offsets[idx] + loc), 0)
            lut[loc] = nid
            if nid > 0:
                touched_nets.add(nid)
        for nid in touched_nets:
            rec = nets.setdefault(str(nid), {"layers": [], "pins": []})
            if L["id"] not in rec["layers"]:
                rec["layers"].append(L["id"])

        g_lbl = lut[lbl]
        vals, cnts = np.unique(g_lbl, return_counts=True)
        for v, cnt in zip(vals, cnts):
            if v > 0:
                rec = nets[str(int(v))]
                rec["area"] = rec.get("area", 0) + int(cnt)
        rgba = np.zeros((nh, nw, 4), dtype=np.uint8)
        rgba[:, :, 0] = (g_lbl & 0xFF).astype(np.uint8)
        rgba[:, :, 1] = ((g_lbl >> 8) & 0xFF).astype(np.uint8)
        rgba[:, :, 3] = np.where(g_lbl > 0, 255, 0).astype(np.uint8)
        buf = io.BytesIO()
        Image.fromarray(rgba, mode="RGBA").save(buf, "PNG", optimize=True)
        out_layers.append({
            "id": L["id"],
            "src": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
        })

    # 去重并输出全部有效过孔坐标 [[x_mm, y_mm, netId], ...] 供点击与发光高亮
    via_out = []
    seen_grid = set()
    for vx, vy, g0 in via_touched:
        nid = root_map.get(find(g0), 0)
        if nid <= 0:
            continue
        key = (vx // 2, vy // 2)
        if key in seen_grid:
            continue
        seen_grid.add(key)
        via_out.append([round(cx + (vx + 0.5) / sx, 2), round(cy + (vy + 0.5) / sy, 2), nid])

    # 过滤掉既无引脚又只剩孤立小块的杂散网络，保留有引脚的网络优先排序
    pin_nets = {k: v for k, v in nets.items() if v["pins"]}
    log(f"[net] 铜层 {len(cu_layers)} 个，过孔桥接 {bridged}/{len(vias)}（有效过孔 {len(via_out)}），识别网络 {len(nets)} 个（含器件引脚 {len(pin_nets)} 个）")
    return {"w": nw, "h": nh, "layers": out_layers, "nets": nets, "vias": via_out}
