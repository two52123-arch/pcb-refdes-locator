# pcb-refdes-locator · PCB 位号搜索高亮工具 & Agent Skill

> An offline, single-file interactive PCB designator locator and highlighter for **Altium Designer** (Smart PDF) and **JLCEDA / EasyEDA / KiCad** (Gerber + Pick-and-Place + BOM).
>
> 把 PCB 图层与位号坐标打包成一个**零依赖、离线可双击打开**的 HTML 查看器：输入位号即自动缩放并高亮到对应焊盘，点击板面任意器件即可反查料号与参数。

![3-Way Sync (Schematic + Layout + Real Board Photo)](docs/screenshots/sample_3way.png)
![Top U1 Highlight](docs/screenshots/u1_top_highlight.png)
![Bottom U2 & Layer Controls](docs/screenshots/u2_bottom_layers.png)

---

## 核心特性 / Features

- **双输入路径**：
  - **Altium Designer**：读取 Smart PDF（PCB 图层打印 + 元件书签），100% 精确到每个焊盘与丝印位号。
  - **嘉立创EDA / EasyEDA / KiCad / AD Gerber**：读取 Gerber 压缩包 + 坐标文件 CSV/XLSX，自动识别单位（mm/mil）、对齐原点并把焊盘归属到对应器件。
- **多种搜索方式**：
  - 单个位号（`U1`）、多个位号（`U1 Q1 L1`）、范围（`R20-R30`）、整类（`TP` / `Q`）、通配符（`C5*`）、按参数值/料号/封装（`0.1uF`、`QFN`）。
  - 点击板面任意器件**反向查位号与 BOM**，悬停即时提示。
- **三视图同屏与双向联动（v2）**：
  - 顶部切换栏支持 **[原理图] [实物板] [Layout]** 自由组合（单屏 / 双栏 / 三栏可拖拽分屏）。
  - **原理图联动**：支持 Altium Smart PDF 与嘉立创矢量 PDF 多页原理图，搜/点位号自动翻页并高亮，点击原理图器件反向定位 Layout 与实物板。
  - **实物电路板照片联动**：支持正/反面实物照片（PDF 或图片），自动识别板边并通过单应变换把焊盘框精准映射到实物照片，内置「校准板角」拖拽微调。
- **自动切层与快捷键**：
  - 选到底面器件自动镜像切到底面（只显底层铜 + 底层阻焊 + 底层丝印），隐藏所有顶层；顶面器件反之。
  - **`Shift+S`** 循环切换单层模式（**当前面完整 → 单层隔离 → 双面全显**），**`B`** 键一键翻转顶/底面，**`Z`** 键（及顶部「自动放大」开关键）控制选中器件时是保持固定比例高亮还是自动放大居中。
- **内层支持与跨层网络 X-Ray 高亮**：
  - 完整支持多层板内层铜皮（Gerber `G1/G2/...` 或 `--extra-layers-pdf` 提取手册内层图），各内层独立配色、开关与调透明度；**点击左侧图层名称**（或按数字键 **`1`~`9`**）即可直接**独占高亮**该铜层并保留淡色丝印做位置参考，再点一次或按 `Esc` 恢复。
  - **电源 / 网络搜索高亮对应铜皮**：自动从原理图（`--sch-pdf`）或可选网表（`--netlist`，支持 IPC-D-356 / CSV / TXT）为铜皮网络命名，在左侧生成 **「电源 / 常用网络」** 快捷标签栏，并在顶部搜索框支持直接输入 `VIN`、`PGND`、`SW1`、`3V3` 等电源/网络名（带联想下拉）一键点亮全层铜皮、发光过孔与相连引脚，原理图同步联动。
  - **无需网表即可查网络**：自动对所有铜层 + 钻孔/过孔做两阶段物理连通追踪。开启顶部 **「查网络 · N」**、直接点击过孔或按住 **`Ctrl + 点击`** 任意焊盘/走线，即按各层专属颜色穿透叠亮整条网络（X-Ray 风格），并在左侧列出经过的铜层（可单层过滤）与相连的全部引脚。
- **可自定义配色与图层**：
  - 8 套内置阻焊配色一键切换：**EDA 深色 / 绿油 / 黑油 / 蓝油 / 红油 / 白油 / 紫油 / 纸面**。
  - 每个图层（顶/底层铜、阻焊开窗、钢网、丝印、钻孔、板框、内层）、板底颜色、背景颜色、高亮颜色与压暗程度均可在网页内实时调节，自动保存至浏览器 `localStorage`，并支持导出 / 导入配色 JSON。
- **双面与双语**：支持顶面视图 / 底面镜像视图一键切换，界面支持 **中文 / English** 一键切换。

---

## 安装为 Agent Skill / Install as Skill

兼容 **Antigravity / Claude Code / Codex** 等支持 `SKILL.md` 的助手：

```bash
# Antigravity 全局技能目录 (Windows PowerShell)
git clone https://github.com/two52123-arch/pcb-refdes-locator.git "$env:USERPROFILE\.gemini\config\skills\pcb-refdes-locator"

# macOS / Linux
git clone https://github.com/two52123-arch/pcb-refdes-locator.git ~/.gemini/config/skills/pcb-refdes-locator
```

安装后即可在对话中直接说：「帮我做一个 PCB 位号搜索高亮页面」，助手会引导你导出并上传所需文件。

---

## 命令行用法 / CLI Usage

### 1. 安装依赖
```bash
python -m venv .venv
# Windows: .venv\Scripts\python -m pip install -r requirements.txt
# Linux/macOS: .venv/bin/pip install -r requirements.txt
```

### 2. Altium Designer Smart PDF
```bash
python scripts/build_viewer.py \
  --altium-pdf path/to/PCBlayers.pdf \
  --bom path/to/BOM.xlsx \
  --title "My Board" \
  -o output.html
```
> 导出设置见 [references/export_altium.md](references/export_altium.md)（Smart PDF 需勾选元件书签 `Components`）。

### 3. 嘉立创EDA / Gerber + 坐标文件
```bash
python scripts/build_viewer.py \
  --gerber path/to/Gerber.zip \
  --pnp path/to/PickAndPlace.csv \
  --bom path/to/BOM.csv \
  --theme green \
  -o output.html
```
> 导出步骤见 [references/export_jlceda.md](references/export_jlceda.md)。

### 4. 附加原理图与实物照片（可选，三视图联动）
```bash
python scripts/build_viewer.py \
  --altium-pdf path/to/PCBlayers.pdf \
  --bom path/to/BOM.xlsx \
  --sch-pdf path/to/Schematic.pdf \
  --photo-pdf path/to/BoardPhotos.pdf \
  -o output.html
```
> 也可用 `--photo-top top.png --photo-bottom bottom.png` 分别传入正反面照片。

---

## 自测与示例 / Self-Test

仓库内置脚本生成的 60×40 mm 双面测试小板（无第三方版权文件）：

```bash
python -m unittest discover -s tests -v
```

若想用开源评估板体验 Altium Smart PDF 路径，可从 TI 官网下载 [BQ25756EVM (BMS042A) 设计文件](https://www.ti.com/tool/BQ25756EVM) 测试。

---

## License

[MIT](LICENSE) © 2026 TWO
