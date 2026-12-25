@echo off
chcp 65001 >nul
echo [step2dxf] 正在精简打包源码发布包（不执行测试）...
python scripts\build_release.py --clean-outputs --out dist\step2dxf_v4.0.11_release.zip
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] 打包失败!
    exit /b %ERRORLEVEL%
)
echo [OK] 打包完成: dist\step2dxf_v4.0.11_release.zip
