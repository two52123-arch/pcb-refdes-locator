# -*- coding: utf-8 -*-
"""公共工具：数据模型、类别名称、图层种类、图片编码。

所有来源（Altium PDF / Gerber）统一输出下面的数据结构，坐标单位 mm，y 轴向下：
    board = {
        "title": str, "source": str, "sourceType": "altium-pdf" | "gerber",
        "clip": [x, y, w, h],                 # 图层图片覆盖的范围
        "outline": [x0, y0, x1, y1],          # 板框外接矩形
        "coordMode": "board-ll" | "abs",      # 信息卡坐标：相对板框左下角 / EDA 原始坐标
        "layers": [{"id", "kind", "name", "image": PIL.Image(L, 墨=暗)}],
        "components": [{"ref", "side": T|B|THT, "bbox", "label", "pads": [{"n", "b"}], "bom"?}],
    }
"""
import base64
import io
import re

from PIL import Image

PT2MM = 25.4 / 72.0

# ---------------------------------------------------------------- 图层种类
LAYER_KINDS = {
    #  kind        中文名            English
    "top_silk":  ("顶层丝印",       "Top Silkscreen"),
    "top_paste": ("顶层钢网",       "Top Paste"),
    "top_mask":  ("顶层阻焊开窗",   "Top Solder Mask"),
    "top_cu":    ("顶层铜",         "Top Copper"),
    "inner":     ("内层铜",         "Inner Copper"),
    "bot_cu":    ("底层铜",         "Bottom Copper"),
    "bot_mask":  ("底层阻焊开窗",   "Bottom Solder Mask"),
    "bot_paste": ("底层钢网",       "Bottom Paste"),
    "bot_silk":  ("底层丝印",       "Bottom Silkscreen"),
    "drill":     ("钻孔",           "Drill"),
    "outline":   ("板框",           "Board Outline"),
    "other":     ("其它",           "Other"),
}
DEFAULT_ON = {"top_cu", "top_silk", "outline"}


def kind_base(kind):
    return re.sub(r"\d+$", "", kind)


# ---------------------------------------------------------------- 器件类别
TYPE_NAMES = {
    "C": ("电容", "Capacitor"), "R": ("电阻", "Resistor"), "L": ("电感", "Inductor"),
    "D": ("二极管/LED", "Diode/LED"), "LED": ("LED", "LED"), "Q": ("三极管/MOS", "Transistor/MOSFET"),
    "U": ("芯片 IC", "IC"), "IC": ("芯片 IC", "IC"), "J": ("连接器", "Connector"),
    "CN": ("连接器", "Connector"), "P": ("连接器", "Connector"), "JP": ("跳线", "Jumper"),
    "TP": ("测试点", "Test point"), "SH": ("跳线帽", "Shunt"), "H": ("脚垫/孔", "Bumpon/Hole"),
    "MH": ("安装孔", "Mounting hole"), "FID": ("光学定位点", "Fiducial"), "MARK": ("光学定位点", "Fiducial"),
    "LBL": ("标签", "Label"), "LOGO": ("Logo/标识", "Logo"), "ZZ": ("装配说明", "Assembly note"),
    "F": ("保险丝", "Fuse"), "FB": ("磁珠", "Ferrite bead"), "Y": ("晶振", "Crystal"), "X": ("晶振", "Crystal"),
    "SW": ("开关/按键", "Switch"), "K": ("继电器", "Relay"), "T": ("变压器", "Transformer"),
    "BZ": ("蜂鸣器", "Buzzer"), "RN": ("排阻", "Resistor array"), "VR": ("电位器", "Potentiometer"),
    "TVS": ("TVS 管", "TVS"), "ZD": ("稳压管", "Zener"), "NTC": ("热敏电阻", "Thermistor"),
}


def ref_type(ref):
    if ref.upper().startswith("SH"):
        return "SH"
    m = re.match(r"[A-Za-z_]+", ref)
    return m.group(0).upper().rstrip("_") if m else ref


def nat_key(s):
    m = re.match(r"([A-Za-z_\-]+)(\d*)(.*)", s)
    if not m:
        return (s, 0, "")
    return (m.group(1).upper(), int(m.group(2) or 0), m.group(3))


def types_table(components):
    out = {}
    for c in components:
        t = c["type"]
        zh, en = TYPE_NAMES.get(t, (t, t))
        out[t] = {"zh": zh, "en": en}
    return out


# ---------------------------------------------------------------- 图片
def mask_webp_data_url(gray):
    """灰度图（墨=暗）→ 带 alpha 的 WebP data URL，前端用 CSS mask 上色。"""
    ink = gray.point(lambda v: 255 - v)
    img = Image.new("LA", gray.size, 0)
    img.putalpha(ink)
    buf = io.BytesIO()
    img.convert("RGBA").save(buf, "WEBP", lossless=True, quality=100, method=6)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode(), len(buf.getvalue())


def r2(v):
    return round(float(v), 3)


def box_union(boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
