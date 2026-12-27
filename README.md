<h1 align="center">STEP2DXF</h1>

<p align="center">面向机械设计与非标自动化设计的 3D STEP 转 2D 工程图工具：OCP 精确消隐、GB/T·ISO·ASME·DIN 标注、装配 BOM 与 AutoCAD 兼容 DXF/PDF 导出。</p>

<p align="center">
  <a href="./README.md">简体中文</a> | <a href="./README.en.md">English</a>
</p>

<p align="center"><a href="./LICENSE"><img alt="License: GPL v3" src="https://img.shields.io/badge/License-GPLv3-22C55E?style=flat-square"></a> <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square"> <img alt="Platform: Windows | Linux" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-4B5563?style=flat-square"> <img alt="OpenCASCADE: cadquery-ocp 8.x" src="https://img.shields.io/badge/OpenCASCADE-cadquery--ocp%208.x-3776AB?style=flat-square"> <img alt="PySide6 6.x" src="https://img.shields.io/badge/PySide6-6.x-3776AB?style=flat-square"> <img alt="ezdxf 1.x" src="https://img.shields.io/badge/ezdxf-1.x-3776AB?style=flat-square"> <img alt="Version 4.0.11" src="https://img.shields.io/badge/Version-4.0.11-F59E0B?style=flat-square"></p>

<p align="center"><a href="./docs/images/social-preview-zh.png"><img src="./docs/images/social-preview-zh.png" width="820" alt="STEP2DXF 实际生成的零件图及装配图"></a></p>

<p align="center"><b><a href="https://github.com/zly258/step2dxf/releases/latest">下载 Windows 版</a> · <a href="./docs/showcase/">下载实测工程图案例</a> · <a href="./docs/使用手册.md">使用手册</a></b></p>

**STEP2DXF** 将 STEP 零件和装配体转换为可编辑的二维工程图：使用 OpenCASCADE 精确消隐、多视图投影、自动尺寸、装配序号及 BOM，支持桌面工作台和命令行批量出图。

## 实际出图：三维模型到工程图

| 37 孔换热器管板（零件图） | 四柱精密冲压模架（装配图） |
|---|---|
| [<img src="./projects/samples/thumbs/40_37孔高压换热器管板_D240.png" width="240" alt="换热器管板 STEP 模型">](./projects/samples/thumbs/40_37孔高压换热器管板_D240.png) | [<img src="./projects/samples/thumbs/56_四柱精密冲压模架总成_7件.png" width="240" alt="四柱模架 STEP 总成">](./projects/samples/thumbs/56_四柱精密冲压模架总成_7件.png) |
| [<img src="./docs/showcase/tube-sheet-drawing.jpg" width="360" alt="管板实际工程图">](./docs/showcase/tube-sheet-drawing.jpg) | [<img src="./docs/showcase/die-set-drawing.jpg" width="360" alt="模架实际工程图">](./docs/showcase/die-set-drawing.jpg) |
| 1 个实体、11 个原生尺寸实体 | 7 个实体、19 个原生尺寸实体、BOM |

两张图均由未修改的 v4.0.11 CLI 真实生成，并用 ezdxf 独立回读，审计无错误。[下载实际 DXF 与验证 JSON](./docs/showcase/drawing-samples.zip) · [复现步骤与测试边界](./docs/showcase/README.md)。

## 更多复杂工程模型

| 多级离心泵组 | 列管式换热器 | 二级直齿减速箱 |
|---|---|---|
| [<img src="./projects/samples/thumbs/49_多级离心泵组总成_6件.png" width="240" alt="多级离心泵组">](./projects/samples/thumbs/49_多级离心泵组总成_6件.png) | [<img src="./projects/samples/thumbs/50_列管式换热器总成_8件.png" width="240" alt="列管式换热器">](./projects/samples/thumbs/50_列管式换热器总成_8件.png) | [<img src="./projects/samples/thumbs/51_二级直齿减速箱总成_7件.png" width="240" alt="减速箱">](./projects/samples/thumbs/51_二级直齿减速箱总成_7件.png) |

以上模型来自已有 [STEP 示例库](./projects/samples)，并非此次新增的出图验证结果。自动生成的图纸应复核标注完整性、材质、尺寸、公差和布局后，再用于制造。

## 核心特性

| 特性 | 说明 |
|---|---|
| 精确 3D→2D 消隐 | 基于 OCP `HLRBRep` 的三维精确隐藏线消除；OCP 不可用时自动回退纯 Python B-Rep 平面求交消隐 |
| 多视图与剖视 | 第一角/第三角正交三视图 + 等轴测图、A-A 剖视（4 种工业剖面线）、B 局部放大、细长件断开画法 |
| 国标多标准标注 | GB/T、ISO、ASME、DIN 切换；最多 3 层尺寸轨避让、径向短引线、PCD 分布圆与坐标孔表 |
| 装配与 BOM | 自动区分装配体/单件，装配出图并逐件拆图；标题栏、会签/修改栏与 8 列自适应 BOM 明细表 |
| AutoCAD 兼容导出 | `ezdxf` 生成经 `audit()` 校验的原生 R2010（`AC1024`）DXF，多图可横向合并为一个文件；矢量 PDF（彩色/黑白）与 PNG 预览 |
| 桌面与命令行双入口 | 原生 PySide6 工作台内嵌 OCP 三维视口与结构树联动；同一能力经 `convert`/`batch`/`inspect` 与 `--json` 清单驱动 |

## 架构

```mermaid
flowchart LR
    subgraph Entry["入口"]
        CLI["命令行<br/>convert / batch / inspect"]
        GUI["PySide6 桌面工作台<br/>+ OCP 三维视口"]
    end
    subgraph Engine["engine：几何解析与消隐投影"]
        SR["step_reader<br/>STEP AP203/AP214 解析"]
        HLR["hlr_projector + occ_bridge<br/>OCP HLRBRep 精确消隐"]
        FE["feature_extractor<br/>孔系 / 圆弧 / 特征识别"]
    end
    subgraph Drawing["dxf：排布、标注与导出"]
        LAY["view_layout + auto_dimension"]
        TB["title_bom_block"]
        WR["layer_dxf_writer (ezdxf)"]
        OUT["DXF / 合并 DXF / PDF / PNG"]
    end
    CLI --> SR
    GUI --> SR
    GUI --> HLR
    SR --> HLR --> FE --> LAY --> TB --> WR --> OUT
```

## 安装

前置：Python 3.10+。几何内核 `cadquery-ocp` 通过 pip 安装，无需 conda。

```bash
pip install -r requirements.txt
```

主要依赖：`cadquery-ocp`（OpenCASCADE OCCT 8.x 绑定）、`PySide6`、`ezdxf`、`shapely`。可选：`matplotlib`（PNG 预览的 PDF 回退）、`pytest`（开发测试）。

Windows 用户也可直接从 [GitHub Releases](https://github.com/zly258/step2dxf/releases) 下载独立 EXE 压缩包 `step2dxf_v4.0.11_win64.7z`，解压后运行 `step2dxf\step2dxf.exe`。

## 快速开始

启动桌面工作台：

```bash
python main.py
```

把单个 STEP 转为 DXF：

```bash
python main.py convert "projects/samples/01_平焊法兰_DN50_PN16.stp" -o output/flange.dxf
```

输出为经 `audit()` 校验的 R2010 DXF。附加 `--json` 可输出结构化结果清单，`--export-png` 生成预览图。

## 命令行

| 命令 | 作用 |
|---|---|
| `python main.py` | 启动 PySide6 桌面工作台（等价 `--gui`） |
| `python main.py convert <input.stp> -o <out.dxf>` | 单模型转换 DXF（支持 `--mode`、`--views`、`--paper`、`--pdf-color`/`--pdf-bw`、`--json` 等） |
| `python main.py batch <输入目录> --out-dir <输出目录>` | 批量转换目录内全部 STEP |
| `python main.py inspect <input.stp> --json` | 仅分析（装配判定、实体数、3D 包围盒、BOM 与孔特征），不渲染 DXF |
| `python main.py --ai-schema` | 输出 AI Agent 可用的 JSON 工具 schema |

完整参数见 `python main.py convert --help`。

## 测试

```bash
python -m pytest tests/ -q
```

## 文档

| 文档 | 内容 | 链接 |
|---|---|---|
| 使用手册（中文） | 界面、快捷键、参数与配置说明 | [docs/使用手册.md](docs/使用手册.md) |
| User Guide (English) | Manual and configuration reference | [docs/USER_GUIDE.md](docs/USER_GUIDE.md) |
| 项目架构（中文） | 系统架构与二次开发说明 | [docs/项目架构文档.md](docs/项目架构文档.md) |
| 架构与目录规范 | 源码模块与标准目录结构 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |

## 赞助支持

如果这个工具有用，欢迎赞助支持作者持续维护。**完全自愿，不影响任何功能。**

<p align="center">
  <img src="./src/gui/assets/alipay_qr.png" width="150" alt="支付宝扫码赞助">
</p>
<p align="center"><b>支付宝扫码赞助</b> ｜ <a href="https://ifdian.net/order/create?user_id=3db8e630e6dc11f1b37452540025c377">爱发电赞助</a> ｜ <a href="https://ifdian.net/a/zhangly1403">创作者主页</a></p>

- **问题反馈**：[zhangly1403@qq.com](mailto:zhangly1403@qq.com) ｜ [GitHub Issues](https://github.com/zly258/step2dxf/issues)
- **启动提示规则**：首次启动显示赞助提示，之后每 7 天最多一次；勾选「不再显示赞助提示」仅关闭赞助提示，更新提示仍会正常显示；可在「关于」窗口中重新开启或手动检查更新；仅请求 GitHub Release API，无遥测。

## 许可

本项目以 **GNU General Public License v3.0（GPL-3.0-or-later）** 发布，详见 [LICENSE](./LICENSE)。

Copyright (c) 2026 zhangly1403 · [zhangly1403@qq.com](mailto:zhangly1403@qq.com)
