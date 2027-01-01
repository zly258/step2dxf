@echo off
chcp 65001 >nul
setlocal
echo ============================================================
echo   STEP2DXF - Windows EXE + 7z 精简一键打包（不执行测试）
echo ============================================================
python scripts\build_release.py --exe --format 7z
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] 打包失败!
    pause
    exit /b %ERRORLEVEL%
)
echo [OK] 打包完成: dist\step2dxf_v*_win64.7z
pause
