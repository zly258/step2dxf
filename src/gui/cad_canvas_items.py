"""
2D CAD 交互画布图元与视口组件 (`gui/cad_canvas_items.py`)。

从 `pyside_app.py` 拆分出来的独立画布交互层，职责包括：
  1. `DraggableViewRectItem`：视图排版阶段可拖拽视图边框项。
  2. `DraggableSectionCutHandleItem`：剖视图 A-A 剖切平面交互拖拽手柄。
  3. `DraggableDetailCircleHandleItem`：局部放大图 B 拾取圆交互拖拽手柄。
  4. `DraggableCanvasElementItem`：视图、技术要求、总粗糙度及手工符号的通用可拖拽/删除手柄。
  5. `NativeCadGraphicsView`：支持平移、缩放、正交捕捉、右键菜单、文件拖放及暗黑/明亮主题切换的 2D CAD 视口。
"""

from typing import TYPE_CHECKING, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
)

from core.models import PlacedView2D

if TYPE_CHECKING:
    from gui.pyside_app import Step2DxfPySideWindow


class DraggableViewRectItem(QGraphicsRectItem):
    """视图布局阶段的可拖拽 CAD 视图外框图元。"""

    def __init__(
        self,
        view_name: str,
        pv: PlacedView2D,
        window_ref: "Step2DxfPySideWindow",
    ) -> None:
        self.view_name = view_name
        self.pv = pv
        self.window_ref = window_ref
        self._syncing_peer = False

        w = pv.max_x - pv.min_x
        h = pv.max_y - pv.min_y
        super().__init__(0.0, -h, w, h)
        self.setPos(pv.min_x, -pv.min_y)
        self.set_movable(not bool(getattr(window_ref, "layout_drag_locked", False)))
        self.update_border_style(colliding=False)

    def set_movable(self, movable: bool) -> None:
        """启用或禁用视图拖拽；禁用时左键可直接平移画布防误触。"""
        base_flags = (
            getattr(QGraphicsItem, "ItemIsSelectable", getattr(Qt, "ItemIsSelectable", 2))
            | getattr(QGraphicsItem, "ItemSendsGeometryChanges", getattr(Qt, "ItemSendsGeometryChanges", 8))
        )
        if movable:
            base_flags |= getattr(QGraphicsItem, "ItemIsMovable", getattr(Qt, "ItemIsMovable", 4))
        self.setFlags(base_flags)
        if hasattr(self, "setCursor"):
            self.setCursor(Qt.SizeAllCursor if movable else getattr(Qt, "OpenHandCursor", getattr(Qt, "SizeAllCursor", 0)))
        if hasattr(self, "setToolTip"):
            if movable:
                self.setToolTip("")
            else:
                lang = getattr(self.window_ref, "lang", "zh_CN")
                self.setToolTip(
                    "Layout is locked. Uncheck 'Lock Layout' to drag views."
                    if lang == "en_US"
                    else "当前已锁定布局，无法拖动视图；取消勾选「锁定布局」即可拖动"
                )

    def current_paper_bbox(self) -> Tuple[float, float, float, float]:
        """返回当前视图在图纸坐标系中的包围盒 (min_x, min_y, max_x, max_y)。"""
        pos = self.pos()
        w = self.pv.max_x - self.pv.min_x
        h = self.pv.max_y - self.pv.min_y
        min_x = float(pos.x())
        min_y = float(-pos.y())
        return (min_x, min_y, min_x + w, min_y + h)

    def update_border_style(self, colliding: bool) -> None:
        """根据是否发生视图碰撞更新边框高亮样式。"""
        pen = QPen(QColor("#dc2626" if colliding else "#0284c7"), 1.2, Qt.DashLine)
        pen.setCosmetic(True)
        self.setPen(pen)
        fill = QColor(220, 38, 38, 18) if colliding else QColor(2, 132, 199, 10)
        self.setBrush(QBrush(fill))

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged and not self._syncing_peer:
            self.window_ref.on_view_item_dragged(self)
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self.window_ref._clear_snap_guides()


class DraggableSectionCutHandleItem(QGraphicsRectItem):
    """父视图（主视图或俯视图）上用于调节 A-A 剖切平面位置的交互手柄。"""

    def __init__(
        self,
        tv: PlacedView2D,
        cut_coord_sheet: float,
        S: float,
        window_ref: "Step2DxfPySideWindow",
        is_vertical: bool = False,
    ) -> None:
        self.tv = tv
        self.base_coord_sheet = cut_coord_sheet
        self.window_ref = window_ref
        self.is_vertical = is_vertical
        if is_vertical:
            w = 5.0 * S
            h = (tv.max_y - tv.min_y) + 36.0 * S
            super().__init__(cut_coord_sheet - 0.5 * w, -tv.max_y - 18.0 * S, w, h)
            self.setCursor(Qt.SizeHorCursor)
        else:
            w = (tv.max_x - tv.min_x) + 36.0 * S
            h = 5.0 * S
            super().__init__(tv.min_x - 18.0 * S, -cut_coord_sheet - 0.5 * h, w, h)
            self.setCursor(Qt.SizeVerCursor)
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable)
        pen = QPen(QColor("#dc2626"), 1.3, Qt.DashDotLine)
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setBrush(QBrush(QColor(220, 38, 38, 22)))

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if self.is_vertical:
            dx_scene = float(self.pos().x())
            new_x_sheet = self.base_coord_sheet + dx_scene
            vw = max(1.0, self.tv.max_x - self.tv.min_x)
            ratio = max(0.05, min(0.95, (new_x_sheet - self.tv.min_x) / vw))
        else:
            dy_scene = float(self.pos().y())
            new_y_sheet = self.base_coord_sheet - dy_scene
            vh = max(1.0, self.tv.max_y - self.tv.min_y)
            ratio = max(0.05, min(0.95, (new_y_sheet - self.tv.min_y) / vh))
        self.window_ref.on_section_aa_handle_dragged(ratio)


class DraggableDetailCircleHandleItem(QGraphicsEllipseItem):
    """父视图上用于重新定位 B 局部放大图拾取圆的交互手柄。"""

    def __init__(
        self,
        pv: PlacedView2D,
        cx_sheet: float,
        cy_sheet: float,
        r_sheet: float,
        window_ref: "Step2DxfPySideWindow",
    ) -> None:
        self.pv = pv
        self.base_cx = cx_sheet
        self.base_cy = cy_sheet
        self.window_ref = window_ref
        super().__init__(cx_sheet - r_sheet, -cy_sheet - r_sheet, 2.0 * r_sheet, 2.0 * r_sheet)
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable)
        self.setCursor(Qt.SizeAllCursor)
        pen = QPen(QColor("#a21caf"), 1.4, Qt.DashLine)
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setBrush(QBrush(QColor(162, 28, 175, 18)))

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        dx = float(self.pos().x())
        dy = float(-self.pos().y())
        new_cx = self.base_cx + dx
        new_cy = self.base_cy + dy
        vw = max(1.0, self.pv.max_x - self.pv.min_x)
        vh = max(1.0, self.pv.max_y - self.pv.min_y)
        rx = max(0.05, min(0.95, (new_cx - self.pv.min_x) / vw))
        ry = max(0.05, min(0.95, (new_cy - self.pv.min_y) / vh))
        self.window_ref.on_detail_b_handle_dragged(rx, ry)


class DraggableCanvasElementItem(QGraphicsRectItem):
    """
    通用可选中、可拖拽、支持 Delete 删除的 2D 画布元素手柄：
      - 已放置视图 (`kind == "VIEW"`, `target_id == view_name`)
      - 技术要求文本块 (`kind == "TECH_REQS"`)
      - 右上角总粗糙度符号 (`kind == "GEN_ROUGHNESS"`)
      - 用户手动放置的工程符号 (`kind == "MANUAL_SYM"`, `target_id == index`)
    """

    def __init__(
        self,
        kind: str,
        target_id: str | int,
        x0_sheet: float,
        y0_sheet: float,
        x1_sheet: float,
        y1_sheet: float,
        window_ref: "Step2DxfPySideWindow",
        color_hex: str = "#0284c7",
        fill_alpha: int = 12,
    ) -> None:
        self.element_kind = kind
        self.target_id = target_id
        self.base_x0 = float(x0_sheet)
        self.base_y0 = float(y0_sheet)
        self.base_x1 = float(x1_sheet)
        self.base_y1 = float(y1_sheet)
        self.window_ref = window_ref
        w = max(4.0, self.base_x1 - self.base_x0)
        h = max(4.0, self.base_y1 - self.base_y0)
        super().__init__(0.0, -h, w, h)
        self.setPos(self.base_x0, -self.base_y0)
        can_move = not (kind == "VIEW" and bool(getattr(window_ref, "layout_drag_locked", False)))
        self.set_movable(can_move)
        pen = QPen(QColor(color_hex), 1.0, Qt.DotLine)
        pen.setCosmetic(True)
        self.setPen(pen)
        c_fill = QColor(color_hex)
        if hasattr(c_fill, "setAlpha"):
            c_fill.setAlpha(fill_alpha)
        self.setBrush(QBrush(c_fill))

    def set_movable(self, movable: bool) -> None:
        base_flags = (
            getattr(QGraphicsItem, "ItemIsSelectable", getattr(Qt, "ItemIsSelectable", 2))
            | getattr(QGraphicsItem, "ItemSendsGeometryChanges", getattr(Qt, "ItemSendsGeometryChanges", 8))
        )
        if movable:
            base_flags |= getattr(QGraphicsItem, "ItemIsMovable", getattr(Qt, "ItemIsMovable", 4))
        self.setFlags(base_flags)
        if hasattr(self, "setCursor"):
            self.setCursor(Qt.SizeAllCursor if movable else getattr(Qt, "OpenHandCursor", getattr(Qt, "SizeAllCursor", 0)))
        if hasattr(self, "setToolTip"):
            if movable:
                self.setToolTip("")
            else:
                lang = getattr(self.window_ref, "lang", "zh_CN")
                self.setToolTip(
                    "Layout is locked. Uncheck 'Lock Layout' to drag views."
                    if lang == "en_US"
                    else "当前已锁定布局，无法拖动视图；取消勾选「锁定布局」即可拖动"
                )

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged and self.element_kind == "VIEW":
            try:
                pos = self.pos()
                self.window_ref.on_dimensioned_view_handle_moving(
                    str(self.target_id), float(pos.x()), float(-pos.y())
                )
            except Exception:
                pass
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.element_kind in ("MANUAL_SYM", "GEN_ROUGHNESS", "TECH_REQS"):
            self.window_ref.on_edit_selected_annotation(self.element_kind, self.target_id)
            if hasattr(event, "accept"):
                event.accept()
            return
        if self.element_kind == "VIEW":
            self.window_ref.on_zoom_to_view(str(self.target_id))
            if hasattr(event, "accept"):
                event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self.window_ref._clear_snap_guides()
        new_x0 = float(self.pos().x())
        new_y0 = float(-self.pos().y())
        dx = new_x0 - self.base_x0
        dy = new_y0 - self.base_y0
        if abs(dx) < 2.0 and abs(dy) < 2.0:
            self.setPos(self.base_x0, -self.base_y0)
            self.window_ref.on_canvas_element_selected(self.element_kind, self.target_id)
            return
        self.window_ref.on_canvas_element_dragged(
            self.element_kind, self.target_id, new_x0, new_y0, dx, dy
        )


class NativeCadGraphicsView(QGraphicsView):
    """
    基于 `QGraphicsView` 的 2D CAD 视口组件：
      1. 支持视图/标注交互拖拽、正交对齐捕捉、双击编辑与 Delete 快捷删除；
      2. 支持实时坐标追踪、滚轮缩放、中键双击自适应满屏及右键上下文菜单；
      3. 支持工程纸张白底与经典 AutoCAD 暗黑画布背景一键切换。
    """

    def __init__(self, window_ref: "Step2DxfPySideWindow", parent=None) -> None:
        super().__init__(parent)
        self.window_ref = window_ref
        self._zoom_factor = 1.0
        self._dark_theme = False
        self._panning = False
        self._pan_last_pos = None
        self._space_pressed = False
        self.cad_scene = QGraphicsScene(self)
        if hasattr(QGraphicsScene, "NoIndex"):
            self.cad_scene.setItemIndexMethod(QGraphicsScene.NoIndex)
        self.setScene(self.cad_scene)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        if hasattr(QGraphicsView, "SmartViewportUpdate"):
            self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        if hasattr(QGraphicsView, "DontSavePainterState"):
            self.setOptimizationFlags(
                QGraphicsView.DontSavePainterState | QGraphicsView.DontAdjustForAntialiasing
            )
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.apply_canvas_theme(dark=False)
        if hasattr(self, "setMouseTracking"):
            self.setMouseTracking(True)
        if hasattr(self, "setAcceptDrops"):
            self.setAcceptDrops(True)

    def apply_canvas_theme(self, dark: bool) -> None:
        """切换 2D 画布外围底色（明亮工程纸外框 vs 经典 CAD 暗黑底色）。"""
        self._dark_theme = bool(dark)
        bg_hex = "#14181f" if self._dark_theme else "#dde3ea"
        self.setBackgroundBrush(QBrush(QColor(bg_hex)))

    def dragEnterEvent(self, event) -> None:
        if hasattr(event, "mimeData") and event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        if hasattr(event, "mimeData") and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local_p = url.toLocalFile() if hasattr(url, "toLocalFile") else ""
                if local_p and self.window_ref.handle_dropped_file(local_p):
                    event.acceptProposedAction()
                    return
        super().dropEvent(event)

    def keyPressEvent(self, event) -> None:
        if hasattr(event, "key") and event.key() == getattr(Qt, "Key_Space", 0x20):
            if not (hasattr(event, "isAutoRepeat") and event.isAutoRepeat()):
                self._space_pressed = True
                if hasattr(self, "viewport") and hasattr(self.viewport(), "setCursor"):
                    self.viewport().setCursor(getattr(Qt, "OpenHandCursor", getattr(Qt, "SizeAllCursor", 0)))
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if hasattr(event, "key") and event.key() == getattr(Qt, "Key_Space", 0x20):
            if not (hasattr(event, "isAutoRepeat") and event.isAutoRepeat()):
                self._space_pressed = False
                if not self._panning and hasattr(self, "viewport") and hasattr(self.viewport(), "unsetCursor"):
                    self.viewport().unsetCursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._panning and self._pan_last_pos is not None and hasattr(event, "pos"):
            cur_p = event.pos()
            delta = cur_p - self._pan_last_pos
            self._pan_last_pos = cur_p
            if hasattr(self, "horizontalScrollBar") and self.horizontalScrollBar() is not None:
                self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            if hasattr(self, "verticalScrollBar") and self.verticalScrollBar() is not None:
                self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            if hasattr(event, "accept"):
                event.accept()
            return
        try:
            scene_pt = self.mapToScene(event.pos())
            paper_x = float(scene_pt.x())
            paper_y = float(-scene_pt.y())
            self.window_ref.update_live_cursor_coords(paper_x, paper_y)
            if getattr(self.window_ref, "active_canvas_tool", ""):
                self.window_ref.on_canvas_tool_hover(paper_x, paper_y)
        except Exception:
            pass
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._panning:
            self._panning = False
            self._pan_last_pos = None
            if hasattr(self, "viewport") and hasattr(self.viewport(), "unsetCursor"):
                self.viewport().unsetCursor()
            if hasattr(event, "accept"):
                event.accept()
            return
        super().mouseReleaseEvent(event)

    def mousePressEvent(self, event) -> None:
        btn = event.button() if hasattr(event, "button") else 0
        right_btn = getattr(Qt, "RightButton", 2)
        mid_btn = getattr(Qt, "MiddleButton", 4)
        left_btn = getattr(Qt, "LeftButton", 1)
        # Middle-button drag or Space+Left drag ALWAYS pans canvas smoothly without ever touching views
        if btn == mid_btn or (btn == left_btn and self._space_pressed):
            self._panning = True
            self._pan_last_pos = event.pos() if hasattr(event, "pos") else None
            if hasattr(self, "viewport") and hasattr(self.viewport(), "setCursor"):
                self.viewport().setCursor(getattr(Qt, "ClosedHandCursor", getattr(Qt, "SizeAllCursor", 0)))
            if hasattr(event, "accept"):
                event.accept()
            return
        if getattr(self.window_ref, "active_canvas_tool", ""):
            if btn == left_btn:
                scene_pt = self.mapToScene(event.pos())
                paper_x = float(scene_pt.x())
                paper_y = float(-scene_pt.y())
                self.window_ref.on_canvas_tool_clicked(paper_x, paper_y)
                event.accept()
                return
            elif btn == right_btn:
                self.window_ref.cancel_active_canvas_tool()
                event.accept()
                return
        elif btn == right_btn:
            try:
                scene_pt = self.mapToScene(event.pos())
                paper_x = float(scene_pt.x())
                paper_y = float(-scene_pt.y())
                gpos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else (
                    event.globalPos() if hasattr(event, "globalPos") else None
                )
                self.window_ref.show_canvas_context_menu(paper_x, paper_y, gpos)
                event.accept()
                return
            except Exception:
                pass
        if (
            btn == left_btn
            and not self._space_pressed
            and not getattr(self.window_ref, "active_canvas_tool", "")
            and bool(getattr(self.window_ref, "layout_drag_locked", False))
            and hasattr(self, "itemAt")
            and hasattr(event, "pos")
        ):
            hit = self.itemAt(event.pos())
            cur = hit
            locked_vn = None
            while cur is not None:
                if isinstance(cur, DraggableViewRectItem):
                    locked_vn = cur.view_name
                    break
                if isinstance(cur, DraggableCanvasElementItem) and cur.element_kind == "VIEW":
                    locked_vn = str(cur.target_id)
                    break
                cur = cur.parentItem() if hasattr(cur, "parentItem") else None
            if locked_vn is not None and hasattr(self.window_ref, "notify_layout_locked_drag_attempt"):
                self.window_ref.notify_layout_locked_drag_attempt(locked_vn)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        btn = event.button() if hasattr(event, "button") else 0
        mid_btn = getattr(Qt, "MiddleButton", 4)
        left_btn = getattr(Qt, "LeftButton", 1)
        if btn == mid_btn:
            self.window_ref.on_fit_view()
            event.accept()
            return
        if btn == left_btn and not getattr(self.window_ref, "active_canvas_tool", ""):
            hit_it = self.itemAt(event.pos()) if hasattr(self, "itemAt") and hasattr(event, "pos") else None
            if not isinstance(hit_it, (DraggableCanvasElementItem, DraggableViewRectItem)):
                try:
                    sp = self.mapToScene(event.pos())
                    hit_dim = self.window_ref._find_dimension_at_paper_xy(float(sp.x()), float(-sp.y()))
                    if hit_dim is not None:
                        self.window_ref.on_edit_selected_annotation("AUTO_DIM", hit_dim)
                        event.accept()
                        return
                except Exception:
                    pass
                self.window_ref.on_fit_view()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        key = event.key() if hasattr(event, "key") else 0
        del_keys = (getattr(Qt, "Key_Delete", 0x01000007), getattr(Qt, "Key_Backspace", 0x01000003))
        esc_key = getattr(Qt, "Key_Escape", 0x01000000)
        g_key = getattr(Qt, "Key_G", 0x47)
        left_k = getattr(Qt, "Key_Left", 0x01000012)
        up_k = getattr(Qt, "Key_Up", 0x01000013)
        right_k = getattr(Qt, "Key_Right", 0x01000014)
        down_k = getattr(Qt, "Key_Down", 0x01000015)

        if key in del_keys:
            self.window_ref.on_delete_selected_canvas_items()
            event.accept()
            return
        if key == esc_key and getattr(self.window_ref, "active_canvas_tool", ""):
            self.window_ref.cancel_active_canvas_tool()
            event.accept()
            return
        if key == g_key and not (hasattr(event, "modifiers") and int(event.modifiers()) != 0):
            self.window_ref.on_toggle_canvas_grid()
            event.accept()
            return
        if key in (left_k, right_k, up_k, down_k):
            mods = int(event.modifiers()) if hasattr(event, "modifiers") else 0
            shift_m = int(getattr(Qt, "ShiftModifier", 0x02000000))
            ctrl_m = int(getattr(Qt, "ControlModifier", 0x04000000))
            step = 5.0 if (mods & shift_m) else (0.5 if (mods & ctrl_m) else 1.0)
            dx = -step if key == left_k else (step if key == right_k else 0.0)
            dy = step if key == up_k else (-step if key == down_k else 0.0)
            if self.window_ref.on_nudge_selected_canvas_item(dx, dy):
                event.accept()
                return
        super().keyPressEvent(event)

    def wheelEvent(self, event) -> None:
        angle = event.angleDelta().y()
        if angle == 0:
            return
        factor = 1.18 if angle > 0 else (1.0 / 1.18)
        self._zoom_factor = max(0.15, min(12.0, self._zoom_factor * factor))
        self.scale(factor, factor)
        self.window_ref.update_zoom_readout(self._zoom_factor * 100.0)

    def fit_drawing(self, sheet_w: float, sheet_h: float) -> None:
        if sheet_w <= 0 or sheet_h <= 0:
            return
        pad = max(sheet_w, sheet_h) * 0.04
        rect = QRectF(-pad, -(sheet_h + pad), sheet_w + 2 * pad, sheet_h + 2 * pad)
        self.cad_scene.setSceneRect(rect)
        self.resetTransform()
        self.fitInView(rect, Qt.KeepAspectRatio)
        self._zoom_factor = 1.0
        self.window_ref.update_zoom_readout(100.0)
