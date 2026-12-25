"""
机械制图国标标注规则引擎 (`dxf/dimension_rules.py`)。

提供两项核心工业级工程规范能力：
  1. 封闭尺寸链检测与自动解闭 (`detect_closed_dimension_chains` / `resolve_closed_dimension_chains`)：
     遵循 GB/T 4458.4，检测同一视图同一轴向上是否存在“若干首尾相接的分段尺寸之和恰好等于总尺寸”的过约束闭环，
     支持在审计报告中预警，或在启用解闭开关时将冗余分段自动标注为参考尺寸 `(数值)`。
  2. GB/T 1800.2 常用基孔制/基轴制配合公差带查表与智能推荐 (`lookup_fit_deviation_um` / `recommend_fit_tolerance`)：
     内置 1~500 mm 常用尺寸分段下 H7/H8/JS7/K7（孔）与 h6/g6/f7/k6/m6/js6（轴）的精确极限偏差表（单位 µm），
     支持为精密孔径与轴颈自动生成规范配合代号与上下偏差文本。
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from core.models import PlannedDimension


# =============================================================================
# 1. GB/T 4458.4 封闭尺寸链检测与自动解闭
# =============================================================================

@dataclass
class ClosedChainIssue:
    """单条封闭尺寸链诊断记录。"""
    view_name: str
    kind: str
    overall_text: str
    segment_texts: List[str]
    marked_ref_text: str = ""


def _dim_interval_1d(d: PlannedDimension) -> Tuple[float, float]:
    """提取线性尺寸在对应轴向上的 1D 坐标区间 (lo, hi)。"""
    if d.kind == "LINEAR_H":
        return (min(float(d.x1), float(d.x2)), max(float(d.x1), float(d.x2)))
    return (min(float(d.y1), float(d.y2)), max(float(d.y1), float(d.y2)))


def _is_already_reference_dim(text: str) -> bool:
    """判断尺寸文本是否已经被括号包裹为参考尺寸，如 `(25)`。"""
    s = str(text or "").strip()
    return len(s) >= 3 and s.startswith("(") and s.endswith(")")


def _find_exact_covering_chain(
    target_lo: float,
    target_hi: float,
    segments: List[Tuple[int, float, float]],
    tol_mm: float = 0.45,
) -> Optional[List[int]]:
    """
    在候选分段列表中搜索是否存在由至少 2 段首尾相接组成的链条，
    恰好覆盖区间 [target_lo, target_hi]（容差 tol_mm）。
    """
    # 按起点升序排序，便于深度优先搜索
    ordered = sorted(segments, key=lambda it: (it[1], it[2]))
    n = len(ordered)

    def _dfs(cur_pos: float, start_idx: int, chosen: List[int]) -> Optional[List[int]]:
        if len(chosen) >= 2 and abs(cur_pos - target_hi) <= tol_mm:
            return list(chosen)
        if len(chosen) >= 8:
            return None
        for idx in range(start_idx, n):
            orig_i, seg_lo, seg_hi = ordered[idx]
            if seg_lo > cur_pos + tol_mm:
                # 后续分段起点更大，剪枝退出
                break
            if abs(seg_lo - cur_pos) <= tol_mm and seg_hi <= target_hi + tol_mm and seg_hi > cur_pos + tol_mm:
                chosen.append(orig_i)
                res = _dfs(seg_hi, idx + 1, chosen)
                if res is not None:
                    return res
                chosen.pop()
        return None

    return _dfs(target_lo, 0, [])


def resolve_closed_dimension_chains(
    planned: List[PlannedDimension],
    auto_mark_ref: bool = False,
    tol_mm: float = 0.45,
) -> List[ClosedChainIssue]:
    """
    检查所有视图的线性尺寸（`LINEAR_H` / `LINEAR_V`）是否存在封闭尺寸链。

    参数：
      - planned: 当前已规划的尺寸列表（若 `auto_mark_ref=True`，将原地修改冗余分段文本为 `(原值)`）。
      - auto_mark_ref: 是否自动将封闭链中最长非总长分段标记为参考尺寸。
      - tol_mm: 端点坐标重合判定容差（mm）。
    返回：
      - 检测到的封闭尺寸链诊断列表。
    """
    issues: List[ClosedChainIssue] = []
    groups: Dict[Tuple[str, str], List[PlannedDimension]] = {}
    for d in planned:
        if d.kind in ("LINEAR_H", "LINEAR_V") and d.text:
            groups.setdefault((d.view_name, d.kind), []).append(d)

    for (vname, kind), dims in groups.items():
        if len(dims) < 3:
            continue
        intervals = [_dim_interval_1d(d) for d in dims]
        spans = [hi - lo for (lo, hi) in intervals]

        # 按跨度从大到小枚举可能作为“总尺寸”的候选
        order_desc = sorted(range(len(dims)), key=lambda i: spans[i], reverse=True)
        for ov_idx in order_desc:
            ov_dim = dims[ov_idx]
            if _is_already_reference_dim(ov_dim.text):
                continue
            ov_lo, ov_hi = intervals[ov_idx]
            ov_span = spans[ov_idx]
            if ov_span <= 2.0 * tol_mm:
                continue

            # 收集严格短于总尺寸且尚未标记为参考尺寸的分段
            sub_segs: List[Tuple[int, float, float]] = []
            for j, (s_lo, s_hi) in enumerate(intervals):
                if j == ov_idx:
                    continue
                if _is_already_reference_dim(dims[j].text):
                    continue
                if (s_hi - s_lo) < ov_span - tol_mm and s_lo >= ov_lo - tol_mm and s_hi <= ov_hi + tol_mm:
                    sub_segs.append((j, s_lo, s_hi))

            if len(sub_segs) < 2:
                continue

            chain_idxs = _find_exact_covering_chain(ov_lo, ov_hi, sub_segs, tol_mm=tol_mm)
            if not chain_idxs:
                continue

            seg_texts = [dims[ci].text for ci in chain_idxs]
            marked_text = ""
            if auto_mark_ref:
                # 优先将链中跨度最大的分段（通常为非关键工艺余量段）转为参考尺寸
                weakest_idx = max(chain_idxs, key=lambda ci: spans[ci])
                raw_txt = str(dims[weakest_idx].text).strip()
                if not _is_already_reference_dim(raw_txt):
                    dims[weakest_idx].text = f"({raw_txt})"
                    marked_text = dims[weakest_idx].text

            issues.append(
                ClosedChainIssue(
                    view_name=vname,
                    kind=kind,
                    overall_text=ov_dim.text,
                    segment_texts=seg_texts,
                    marked_ref_text=marked_text,
                )
            )
    return issues


def detect_closed_dimension_chains(
    planned: List[PlannedDimension],
    tol_mm: float = 0.45,
) -> List[ClosedChainIssue]:
    """只读模式检测封闭尺寸链（不修改原始尺寸文本），供预导出审计调用。"""
    return resolve_closed_dimension_chains(planned, auto_mark_ref=False, tol_mm=tol_mm)


# =============================================================================
# 2. GB/T 1800.2 常用配合公差带极限偏差表（单位：微米 µm）
# =============================================================================

# 尺寸分段上限表：(下限(不含), 上限(含))，首段包含 1.0 mm
_ISO_SIZE_STEPS_MM: Tuple[Tuple[float, float], ...] = (
    (0.0, 3.0),
    (3.0, 6.0),
    (6.0, 10.0),
    (10.0, 18.0),
    (18.0, 30.0),
    (30.0, 50.0),
    (50.0, 80.0),
    (80.0, 120.0),
    (120.0, 180.0),
    (180.0, 250.0),
    (250.0, 315.0),
    (315.0, 400.0),
    (400.0, 500.0),
)

# 各常用公差带对应的 (上极限偏差 ES/es, 下极限偏差 EI/ei)，单位 µm
_GB_FIT_DEVIATIONS_UM: Dict[str, Tuple[Tuple[float, float], ...]] = {
    # 常用基孔制孔公差带
    "H7": (
        (10, 0), (12, 0), (15, 0), (18, 0), (21, 0), (25, 0), (30, 0),
        (35, 0), (40, 0), (46, 0), (52, 0), (57, 0), (63, 0),
    ),
    "H8": (
        (14, 0), (18, 0), (22, 0), (27, 0), (33, 0), (39, 0), (46, 0),
        (54, 0), (63, 0), (72, 0), (81, 0), (89, 0), (97, 0),
    ),
    "JS7": (
        (5, -5), (6, -6), (7.5, -7.5), (9, -9), (10.5, -10.5), (12.5, -12.5), (15, -15),
        (17.5, -17.5), (20, -20), (23, -23), (26, -26), (28.5, -28.5), (31.5, -31.5),
    ),
    "K7": (
        (0, -10), (3, -9), (5, -10), (6, -12), (6, -15), (7, -18), (9, -21),
        (10, -25), (12, -28), (13, -33), (16, -36), (17, -40), (18, -45),
    ),
    # 常用基轴制轴公差带
    "h6": (
        (0, -6), (0, -8), (0, -9), (0, -11), (0, -13), (0, -16), (0, -19),
        (0, -22), (0, -25), (0, -29), (0, -32), (0, -36), (0, -40),
    ),
    "g6": (
        (-2, -8), (-4, -12), (-5, -14), (-6, -17), (-7, -20), (-9, -25), (-10, -29),
        (-12, -34), (-14, -39), (-15, -44), (-17, -49), (-18, -54), (-20, -60),
    ),
    "f7": (
        (-6, -16), (-10, -22), (-13, -28), (-16, -34), (-20, -41), (-25, -50), (-30, -60),
        (-36, -71), (-43, -83), (-50, -96), (-56, -108), (-62, -119), (-68, -131),
    ),
    "js6": (
        (3, -3), (4, -4), (4.5, -4.5), (5.5, -5.5), (6.5, -6.5), (8, -8), (9.5, -9.5),
        (11, -11), (12.5, -12.5), (14.5, -14.5), (16, -16), (18, -18), (20, -20),
    ),
    "k6": (
        (6, 0), (9, 1), (10, 1), (12, 1), (15, 2), (18, 2), (21, 2),
        (25, 3), (28, 3), (33, 4), (36, 4), (40, 4), (45, 5),
    ),
    "m6": (
        (8, 2), (12, 4), (15, 6), (18, 7), (21, 8), (25, 9), (30, 11),
        (35, 13), (40, 15), (46, 17), (52, 20), (57, 21), (63, 23),
    ),
}


def lookup_fit_deviation_um(nominal_mm: float, fit_code: str) -> Optional[Tuple[float, float]]:
    """
    按 GB/T 1800.2 查表返回指定公称直径与公差带代号的极限偏差 (upper_um, lower_um)。
    超出 1~500 mm 或未知代号时返回 None。
    """
    if nominal_mm <= 0.0 or nominal_mm > 500.0:
        return None
    table = _GB_FIT_DEVIATIONS_UM.get(str(fit_code or "").strip())
    if table is None:
        return None
    for idx, (lo, hi) in enumerate(_ISO_SIZE_STEPS_MM):
        if lo < nominal_mm <= hi:
            return table[idx]
    return None


def _fmt_dev_mm(um_val: float) -> str:
    """将微米偏差格式化为工程图毫米偏差字符串，如 `+0.025`、`-0.009`、`0`。"""
    if abs(um_val) < 1e-6:
        return "0"
    mm_val = um_val / 1000.0
    sign = "+" if mm_val > 0 else "-"
    abs_str = f"{abs(mm_val):.4f}".rstrip("0").rstrip(".")
    return f"{sign}{abs_str}"


def recommend_fit_tolerance(
    nominal_mm: float,
    feature_role: str = "HOLE",
    include_deviations: bool = True,
) -> Optional[str]:
    """
    根据特征类型与公称直径智能推荐 GB/T 1800.2 配合公差后缀。

    参数：
      - nominal_mm: 圆柱公称直径（mm）。
      - feature_role: `"HOLE"`（精密孔/轴承座孔，默认推荐 `H7`）、`"SHAFT"`（阶梯轴/轴承颈，推荐 `k6`/`h6`）、`"CLEARANCE_SHAFT"`（间隙配合轴，推荐 `g6`）。
      - include_deviations: 是否附加括号极限偏差，如 `H7(+0.025/0)`。
    """
    if nominal_mm < 6.0 or nominal_mm > 500.0:
        return None
    role = str(feature_role or "HOLE").upper()
    if role == "HOLE":
        # 典型轴承孔与精密定位孔优先基孔制 H7
        code = "H7"
    elif role == "SHAFT":
        # 中小轴颈推荐过渡配合 k6 或基准轴 h6
        code = "k6" if 12.0 <= nominal_mm <= 180.0 else "h6"
    elif role == "CLEARANCE_SHAFT":
        code = "g6"
    else:
        code = "H7"

    devs = lookup_fit_deviation_um(nominal_mm, code)
    if devs is None:
        return None
    if not include_deviations:
        return code
    es_s = _fmt_dev_mm(devs[0])
    ei_s = _fmt_dev_mm(devs[1])
    return f"{code}({es_s}/{ei_s})"


def apply_fit_tolerances_to_planned_dims(
    planned: List[PlannedDimension],
    include_deviations: bool = True,
) -> int:
    """
    为自动标注中的关键单个精密圆孔尺寸（如 `%%c50`）智能附加配合公差代号（如 `%%c50H7(+0.025/0)`）。
    跳过阵列螺栓孔（带 `×`/`-` 前缀）、螺纹孔（`M` 开头）及已含公差括号的尺寸。
    返回附加公差的尺寸数量。
    """
    import re

    single_dia_re = re.compile(r"^(?:%%c|Φ)(\d+(?:\.\d+)?)$")
    count = 0
    for d in planned:
        if d.kind != "DIAMETER_LEADER":
            continue
        raw = str(d.text or "").strip()
        m = single_dia_re.match(raw)
        if not m:
            continue
        dia = float(m.group(1))
        # 仅对主基准/轴承/精密配合区间直径（>= 16 mm）自动推荐 H7
        if dia < 16.0 or dia > 500.0:
            continue
        suffix = recommend_fit_tolerance(dia, feature_role="HOLE", include_deviations=include_deviations)
        if suffix:
            d.text = f"{raw}{suffix}"
            count += 1
    return count
