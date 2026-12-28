# Altium Designer 导出指南

Altium Designer 支持两种方式，**优先推荐方式一（Smart PDF）**，焊盘与位号标签 100% 精确；若你手头只有制造文件，也可以走方式二。

---

## 方式一：Smart PDF（推荐，精确到每个焊盘和丝印位号）

1. 在 Altium Designer 中打开 `.PcbDoc` 文件。
2. 菜单：**File → Smart PDF...**
3. **Choose Export Target**：选择输出路径与文件名（如 `BOARD_PCBlayers.pdf`）。
4. **Choose Project Files**：勾选当前 `.PcbDoc`（如果只需 PCB，可取消勾选原理图）。
5. **Layer Setup**（关键）：确保至少包含以下图层（每层单独一页）：
   - `Top Overlay`（顶层丝印）
   - `Top Solder`（顶层阻焊）
   - `Top Layer`（顶层铜）
   - `Bottom Layer`（底层铜）
   - `Bottom Solder`（底层阻焊）
   - `Bottom Overlay`（底层丝印）
   - `Drill Drawing`（钻孔图，可选）
   - `Board Dimensions` / `Keep-Out`（板框，可选）
   - 缩放比例建议选 **1:1**（Scaled Print, Scale = `1.00`）。
6. **Additional PDF Settings**（最关键，决定能否识别位号）：
   - 勾选 **Generate nets information**
   - 勾选 **Component**（或 **Global Bookmarks for Components and Nets**），确保生成的 PDF 左侧书签里包含 `Components` 节点。
7. 可选同时导出 **BOM**：**Reports → Bill of Materials**，导出为 `.xlsx` 或 `.csv`。

### 需要上传的文件
- `BOARD_PCBlayers.pdf`（必需）
- `BOM.xlsx` 或 `BOM.csv`（可选，提供料号/参数/封装详情）

---

## 方式二：Gerber + 坐标文件（Pick and Place）

1. 导出 Gerber：**File → Fabrication Outputs → Gerber Files**（建议单位 `Millimeters`，格式 `4:4`），再导出钻孔 **NC Drill Files**，将所有输出打包为 `.zip`。
2. 导出坐标文件：**File → Assembly Outputs → Generates pick and place files**，格式选 **CSV**，单位选 **Metric (mm)**。
3. 可选导出 BOM：**Reports → Bill of Materials**（`.csv` / `.xlsx`）。

> 注意：导出 Gerber、NC Drill 和 Pick and Place 时请使用**相同的 PCB 原点**。
