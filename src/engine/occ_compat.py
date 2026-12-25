"""
Runtime OpenCASCADE compatibility shim (`OCC.Core.*` -> `OCP.*`).

When `pythonocc-core` (`OCC.Core`) is not installed but `OCP` (CadQuery / OCCT 7.x-8.x)
is available, this module registers a lightweight `sys.meta_path` finder so the full
OpenCASCADE HLR projection and B-Rep engine activates automatically instead of
falling back to the pure-Python STEP parser.
"""

from __future__ import annotations

import importlib
import importlib.machinery
import importlib.util
import sys
import types


def _make_static_proxy(cls):
    class _Proxy:
        def __getattr__(self, name: str):
            if hasattr(cls, name + "_s"):
                return getattr(cls, name + "_s")
            return getattr(cls, name)
    return _Proxy()


class _CoreLoader:
    def __init__(self, ocp_mod, modname: str):
        self.ocp_mod = ocp_mod
        self.modname = modname

    def create_module(self, spec):
        m = types.ModuleType(spec.name)
        for k in dir(self.ocp_mod):
            setattr(m, k, getattr(self.ocp_mod, k))
        if self.modname == "BRepBndLib" and hasattr(self.ocp_mod, "BRepBndLib"):
            p = _make_static_proxy(self.ocp_mod.BRepBndLib)
            m.brepbndlib = p
            m.brepbndlib_Add = p.Add
            m.brepbndlib_AddOptimal = p.AddOptimal
        elif self.modname == "BRepGProp" and hasattr(self.ocp_mod, "BRepGProp"):
            p = _make_static_proxy(self.ocp_mod.BRepGProp)
            m.brepgprop = p
            m.brepgprop_VolumeProperties = p.VolumeProperties
        elif self.modname == "TopoDS" and hasattr(self.ocp_mod, "TopoDS"):
            p = _make_static_proxy(self.ocp_mod.TopoDS)
            m.topods = p
            m.topods_Solid = p.Solid
            m.topods_Face = p.Face
            m.topods_Edge = p.Edge
        elif self.modname == "BRepLib" and hasattr(self.ocp_mod, "BRepLib"):
            p = _make_static_proxy(self.ocp_mod.BRepLib)
            m.breplib = p
            m.breplib_BuildCurve3d = p.BuildCurve3d
            m.breplib_BuildCurves3d = p.BuildCurves3d
        elif self.modname == "Interface" and hasattr(self.ocp_mod, "Interface_Static"):
            m.Interface_Static = _make_static_proxy(self.ocp_mod.Interface_Static)
        return m

    def exec_module(self, module):
        pass


class _PkgLoader:
    def create_module(self, spec):
        m = types.ModuleType(spec.name)
        m.__path__ = []
        return m

    def exec_module(self, module):
        pass


class _CoreFinder:
    def find_spec(self, fullname: str, path=None, target=None):
        if fullname == "OCC":
            spec = importlib.machinery.ModuleSpec(fullname, _PkgLoader(), is_package=True)
            spec.submodule_search_locations = []
            return spec
        if fullname == "OCC.Core":
            spec = importlib.machinery.ModuleSpec(fullname, _PkgLoader(), is_package=True)
            spec.submodule_search_locations = []
            return spec
        if fullname.startswith("OCC.Core."):
            modname = fullname[len("OCC.Core."):]
            try:
                ocp_mod = importlib.import_module(f"OCP.{modname}")
            except ImportError:
                return None
            return importlib.machinery.ModuleSpec(fullname, _CoreLoader(ocp_mod, modname))
        return None


def ensure_occ_compat() -> bool:
    """Activate OCP->OCC.Core shim if OCC.Core is missing and OCP is available."""
    if importlib.util.find_spec("OCC") is not None:
        return True
    if importlib.util.find_spec("OCP") is None:
        return False
    try:
        from OCP.Bnd import Bnd_Box as _OCP_Bnd_Box

        def _bnd_box_get(self):
            cmin = self.CornerMin()
            cmax = self.CornerMax()
            return (cmin.X(), cmin.Y(), cmin.Z(), cmax.X(), cmax.Y(), cmax.Z())

        _OCP_Bnd_Box.Get = _bnd_box_get
    except Exception:
        pass
    if not any(isinstance(f, _CoreFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _CoreFinder())
    return True
