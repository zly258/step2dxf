"""
7-Stage Pipeline Progress Tracking & Cancellation System (`core/progress.py`).
Emits structured `ProgressEvent` snapshots to both CLI progress displays and the Tkinter GUI
`ttk.Progressbar` / stage indicator via thread-safe callbacks or `queue.Queue`.
"""

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional


class PipelineStage( str, Enum ):
    INIT             = "STAGE_0_INIT"
    STEP_IMPORT      = "STAGE_1_STEP"
    FEATURE_3D       = "STAGE_2_FEAT3D"
    HLR_PROJECTION   = "STAGE_3_HLR2D"
    ORTHO_LAYOUT     = "STAGE_4_LAYOUT"
    AUTO_DIMENSION   = "STAGE_5_AUTODIM"
    DXF_GENERATION   = "STAGE_6_DXF"
    PREVIEW_RENDER   = "STAGE_7_RENDER"
    COMPLETED        = "STAGE_8_DONE"
    FAILED           = "STAGE_9_ERROR"


STAGE_WEIGHTS: Dict[PipelineStage, Tuple[int, int, str]] if False else None
STAGE_METADATA = {
    PipelineStage.INIT:           (0,   5,   "初始化转换上下文"),
    PipelineStage.STEP_IMPORT:    (5,   20,  "Stage 1/7: 读取 3D STEP 拓扑与分解 BOM"),
    PipelineStage.FEATURE_3D:     (20,  35,  "Stage 2/7: 识别 3D 圆柱孔、圆角与倒角特征"),
    PipelineStage.HLR_PROJECTION: (35,  60,  "Stage 3/7: 计算三视图 HLR 消隐与 Shapely 净化"),
    PipelineStage.ORTHO_LAYOUT:   (60,  70,  "Stage 4/7: 执行四象限正交三视图对齐排版"),
    PipelineStage.AUTO_DIMENSION: (70,  85,  "Stage 5/7: 分配一维尺寸轨道与引线防碰撞路由"),
    PipelineStage.DXF_GENERATION: (85,  95,  "Stage 6/7: 构建国标图层、宋体 3.5×0.8 与标题栏 DXF"),
    PipelineStage.PREVIEW_RENDER: (95,  99,  "Stage 7/7: 渲染 300 DPI 白底黑线预览图"),
    PipelineStage.COMPLETED:      (100, 100, "已完成 STEP → 国标工程 DXF 转换"),
    PipelineStage.FAILED:         (0,   0,   "转换任务异常中止"),
}


@dataclass
class ProgressEvent:
    stage: PipelineStage
    stage_label: str
    percent: float
    detail: str
    elapsed_ms: float
    batch_index: int = 1
    batch_total: int = 1

    @property
    def overall_percent(self) -> float:
        if self.batch_total <= 1:
            return round(self.percent, 1)
        base = ((self.batch_index - 1) / self.batch_total) * 100.0
        span = self.percent / self.batch_total
        return round(min(100.0, base + span), 1)


ProgressCallback = Callable[[ProgressEvent], None]


class PipelineCancelledError(RuntimeError):
    """Raised when the user clicks 'Cancel' in the Tkinter GUI during a background run."""


class ProgressTracker:
    """
    Tracks elapsed time per stage, computes smooth 0..100% progress, checks cancellation tokens,
    and invokes registered callbacks (e.g., Tkinter GUI queue or CLI status bar).
    """

    def __init__(
        self,
        callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
        batch_index: int = 1,
        batch_total: int = 1,
    ) -> None:
        self.callback = callback
        self.cancel_event = cancel_event or threading.Event()
        self.batch_index = batch_index
        self.batch_total = batch_total
        self.start_time = time.perf_counter()
        self.current_stage: PipelineStage = PipelineStage.INIT
        self.stage_start_time = self.start_time
        self.stage_timings_ms: Dict[str, float] = {}
        self.history: List[ProgressEvent] = []

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise PipelineCancelledError("用户已取消当前 STEP → DXF 转换任务")

    def begin_stage(self, stage: PipelineStage, detail: str = "") -> ProgressEvent:
        self.check_cancelled()
        now = time.perf_counter()
        if self.current_stage != PipelineStage.INIT:
            prev_dur = (now - self.stage_start_time) * 1000.0
            self.stage_timings_ms[self.current_stage.value] = round(prev_dur, 2)

        self.current_stage = stage
        self.stage_start_time = now
        p_start, _, label = STAGE_METADATA.get(stage, (0, 100, stage.value))
        return self._emit(stage, label, float(p_start), detail or label)

    def update_stage(self, fraction: float, detail: str) -> ProgressEvent:
        """Update intra-stage progress with `fraction` in [0.0, 1.0]."""
        self.check_cancelled()
        p_start, p_end, label = STAGE_METADATA.get(self.current_stage, (0, 100, self.current_stage.value))
        clamped = max(0.0, min(1.0, fraction))
        pct = p_start + (p_end - p_start) * clamped
        return self._emit(self.current_stage, label, pct, detail)

    def complete(self, detail: str = "DXF 工程图纸导出完成") -> ProgressEvent:
        now = time.perf_counter()
        if self.current_stage != PipelineStage.INIT:
            prev_dur = (now - self.stage_start_time) * 1000.0
            self.stage_timings_ms[self.current_stage.value] = round(prev_dur, 2)
        self.current_stage = PipelineStage.COMPLETED
        _, _, label = STAGE_METADATA[PipelineStage.COMPLETED]
        return self._emit(PipelineStage.COMPLETED, label, 100.0, detail)

    def fail(self, error_msg: str) -> ProgressEvent:
        self.current_stage = PipelineStage.FAILED
        _, _, label = STAGE_METADATA[PipelineStage.FAILED]
        return self._emit(PipelineStage.FAILED, label, 0.0, error_msg)

    @property
    def total_elapsed_ms(self) -> float:
        return round((time.perf_counter() - self.start_time) * 1000.0, 2)

    def _emit(self, stage: PipelineStage, stage_label: str, percent: float, detail: str) -> ProgressEvent:
        evt = ProgressEvent(
            stage=stage,
            stage_label=stage_label,
            percent=round(percent, 1),
            detail=detail,
            elapsed_ms=self.total_elapsed_ms,
            batch_index=self.batch_index,
            batch_total=self.batch_total,
        )
        self.history.append(evt)
        if self.callback is not None:
            self.callback(evt)
        return evt
