# STEP2DXF — 3D STEP 转 2D 工程图系统

面向机械设计与非标自动化领域的 3D STEP（ISO-10303-21）转 2D 工程图桌面与命令行工具，支持精确三视图/轴测图消隐、剖视图 A-A、局部放大图 B、国标智能尺寸标注、装配体 BOM 明细表、AutoCAD 兼容 DXF（单图及多图横向合并）及高清 PDF 导出。

## 核心特性

- **精确 3D→2D 投影与消隐**：支持 `cadquery-ocp` (OCP) 与纯 Python B-Rep 双引擎，采用三维平面多边形精确消隐，倒角、阶梯、法兰轴测图轮廓完整无缺失。
- **灵活的图幅与比例控制**：支持自动推荐国标图幅（A4~A0）与整数比例，也支持侧边栏手动选择图幅、**自定义图框宽×高（mm）**，以及**键盘直接输入任意比例**（如 `1:15`、`3:1`）。
- **国标智能标注与排版**：遵循 `h_model = h_paper × DIMSCALE` 字高法则（默认 3.5 mm × S，宽比 0.80），支持断开画法、自动 PCD 分布圆、坐标孔表；技术要求默认固定在标题栏/明细表正上方；手动拖动视图绝不触发自动排版。
- **AutoCAD 完整 DXF 导出**：优先通过 `ezdxf` 生成经 `audit()` 校验的原生 R2010（`AC1024`）DXF，支持多图「**合并为一个 DXF（横向排列）**」或分别导出。
- **清爽原生桌面界面**：零自定义 QSS，采用系统原生控件 + 微软雅黑跨平台字体，精简 4 组菜单配全套快捷键，右侧底部配备实时「运行日志」面板。

## 快速开始

```bash
pip install -r requirements.txt
python main.py
```

命令行转换与测试：

```bash
# 单文件转换
python main.py convert projects/samples/GB-105_高压化工三通法兰截止阀体.stp -o output/gb105.dxf

# 运行全量单元测试
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
```

## 详细文档

- 使用说明与快捷键速查：[docs/使用手册.md](docs/使用手册.md)
- 系统架构与二次开发文档：[docs/项目架构文档.md](docs/项目架构文档.md)
