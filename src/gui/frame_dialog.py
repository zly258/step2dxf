"""
Compatibility shim for the split GUI dialogs.

Public names remain importable from ``gui.frame_dialog``:
``FrameTemplateAndBlockDialog``, ``FrameCustomizeDialog``, ``DimensionSettingsDialog``,
``LayerConfigDialog``, ``BomCustomizeDialog``, ``BatchConvertDialog``,
``BatchConvertWorker``, and the preview helpers used by tests.
"""

from gui.batch_convert_dialog import BatchConvertDialog, BatchConvertWorker
from gui.bom_customize_dialog import BomCustomizeDialog
from gui.dialog_previews import (
    _create_color_swatch_icon,
    _create_dim_symbol_preview_pixmap,
    _create_frame_module_mini_icon,
    _create_frame_template_preview_pixmap,
    _unpack_attdef_item,
)
from gui.dimension_settings_dialog import DimensionSettingsDialog
from gui.frame_template_dialog import FrameCustomizeDialog, FrameTemplateAndBlockDialog
from gui.layer_config_dialog import LayerConfigDialog

__all__ = [
    "BatchConvertDialog",
    "BatchConvertWorker",
    "BomCustomizeDialog",
    "DimensionSettingsDialog",
    "FrameCustomizeDialog",
    "FrameTemplateAndBlockDialog",
    "LayerConfigDialog",
    "_create_color_swatch_icon",
    "_create_dim_symbol_preview_pixmap",
    "_create_frame_module_mini_icon",
    "_create_frame_template_preview_pixmap",
    "_unpack_attdef_item",
]
