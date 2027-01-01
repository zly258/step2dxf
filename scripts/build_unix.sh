#!/usr/bin/env bash
set -euo pipefail
echo "[step2dxf] 正在精简打包源码发布包（不执行测试）..."
python3 scripts/build_release.py
echo "[OK] 打包完成: dist/step2dxf_v*_release.zip"
