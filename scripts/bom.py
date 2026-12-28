# -*- coding: utf-8 -*-
"""BOM 读取：嘉立创EDA BOM（CSV/XLSX）、Altium BOM（CSV/XLSX/TXT）、PDF 手册里的 BOM 表格。

返回 {位号: {"value","pn","mfr","desc","pkg","supplier","qty","item"}}。
"""
import csv
import io
import re
from pathlib import Path

ALIASES = {
    "ref":      ["designator", "designators", "reference", "references", "ref", "refdes", "ref des", "位号", "标号", "元件位号"],
    "value":    ["value", "val", "comment", "值", "参数", "注释"],
    "pn":       ["manufacturer part", "manufacturer part number", "mfr part", "mfr. part", "mpn", "part number",
                 "mfr part number", "manufacturer pn", "型号", "制造商型号", "厂家型号", "libref", "lib ref"],
    "mfr":      ["manufacturer", "mfr", "manufacture", "制造商", "厂家", "品牌"],
    "desc":     ["description", "desc", "描述", "说明"],
    "pkg":      ["footprint", "package", "package reference", "pcb footprint", "封装"],
    "supplier": ["supplier part", "lcsc", "lcsc part", "lcsc part #", "jlcpcb part #", "供应商编号", "商城编号", "立创编号"],
    "qty":      ["quantity", "qty", "数量"],
    "item":     ["no.", "no", "item", "item number", "#", "序号"],
}


def _norm(h):
    return re.sub(r"\s+", " ", str(h or "").replace("\ufeff", "").strip().lower())


def map_header(row, aliases=ALIASES):
    """表头行 → {字段: 列号}。完全匹配优先，再做包含匹配。"""
    cols = {}
    hs = [_norm(h) for h in row]
    for key, names in aliases.items():          # 精确匹配，按别名优先级
        for n in names:
            if key in cols:
                break
            for i, h in enumerate(hs):
                if h == n and i not in cols.values():
                    cols[key] = i
                    break
    for key, names in aliases.items():
        if key in cols:
            continue
        for i, h in enumerate(hs):
            if i in cols.values() or not h:
                continue
            if any(n in h for n in names if len(n) > 3):
                cols[key] = i
                break
    return cols


def decode_bytes(raw):
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw[:200].count(b"\x00") > 20:
        return raw.decode("utf-16-le", errors="replace")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def read_table(path):
    """读取 CSV / TXT / TSV / XLSX → 行列表（字符串）。"""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        rows = []
        for ws in wb.worksheets:
            for r in ws.iter_rows(values_only=True):
                rows.append(["" if v is None else str(v) for v in r])
            if rows:
                break
        return rows
    if path.suffix.lower() == ".xls":
        raise SystemExit("暂不支持 .xls，请在 Excel / WPS 中另存为 .xlsx 或 .csv")
    text = decode_bytes(path.read_bytes())
    lines = text.splitlines()
    sample = "\n".join(lines[:60])
    delim = max([",", "\t", ";"], key=lambda d: sample.count(d))
    return [r for r in csv.reader(io.StringIO(text), delimiter=delim)]


def find_header(rows, must="ref", aliases=ALIASES, min_cols=2):
    for i, r in enumerate(rows[:80]):
        cols = map_header(r, aliases)
        if must in cols and len(cols) >= min_cols:
            return i, cols
    return None, None


def split_refs(s):
    out = []
    for tok in re.split(r"[,\s，;；、]+", s or ""):
        tok = tok.strip()
        if not tok:
            continue
        m = re.fullmatch(r"([A-Za-z_]+)(\d+)\s*[-~]\s*(?:[A-Za-z_]+)?(\d+)", tok)
        if m:                                   # R1-R5 写法
            a, b = int(m.group(2)), int(m.group(3))
            if 0 < b - a < 500:
                out += [f"{m.group(1)}{i}" for i in range(a, b + 1)]
                continue
        out.append(tok)
    return out


def _from_rows(rows):
    hi, cols = find_header(rows)
    if hi is None:
        return {}
    bom = {}
    for r in rows[hi + 1:]:
        get = lambda k: (r[cols[k]].strip() if k in cols and cols[k] < len(r) and r[cols[k]] is not None else "")
        refs = split_refs(get("ref"))
        if not refs:
            continue
        rec = {k: re.sub(r"\s*\n\s*", " ", get(k)) for k in ("value", "pn", "mfr", "desc", "pkg", "supplier", "qty", "item")}
        rec = {k: v for k, v in rec.items() if v}
        for ref in refs:
            bom[ref.upper()] = rec
    return bom


def _from_pdf(path):
    import pymupdf as fitz
    doc = fitz.open(path)
    bom = {}
    for page in doc:
        if not re.search(r"Bill of Materials|BOM|物料", page.get_text()):
            continue
        try:
            tabs = page.find_tables()
        except Exception:
            continue
        for t in tabs.tables:
            rows = t.extract()
            if rows:
                part = _from_rows([[c or "" for c in r] for r in rows])
                bom.update({k: v for k, v in part.items() if k not in bom})
    return bom


def load_bom(path, log=print):
    path = Path(path)
    bom = _from_pdf(path) if path.suffix.lower() == ".pdf" else _from_rows(read_table(path))
    log(f"[bom] {path.name}: 读到 {len(bom)} 个位号")
    return bom
