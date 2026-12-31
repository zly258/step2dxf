<#
.SYNOPSIS
    STEP2DXF Windows 一键精简打包脚本（直接构建 EXE 并打包 .7z，不执行任何测试）
.EXAMPLE
    .\package.ps1
    .\package.ps1 -OutPath "dist\step2dxf_custom.7z"
#>
[CmdletBinding()]
param(
    [string]$OutPath = "dist\step2dxf_v4.0.11_win64.7z",
    [switch]$ResetConfig,
    [switch]$CleanOutputs,
    [switch]$KeepSwOpenGL,
    [string]$PythonExe = ""
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

function Resolve-Step2DxfPython {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path -LiteralPath $Explicit)) { return $Explicit }
    $candidates = @()
    if ($env:STEP2DXF_PYTHON) { $candidates += $env:STEP2DXF_PYTHON }
    $candidates += @(
        (Join-Path $RootDir ".venv\Scripts\python.exe"),
        (Join-Path $RootDir "venv\Scripts\python.exe")
    )
    if ($env:CONDA_PREFIX) { $candidates += (Join-Path $env:CONDA_PREFIX "python.exe") }
    foreach ($base in @($env:USERPROFILE, "C:\ProgramData")) {
        if ($base) {
            foreach ($dist in @("miniconda3", "anaconda3", "Miniconda3", "Anaconda3")) {
                $candidates += (Join-Path $base "$dist\envs\step2dxf\python.exe")
            }
        }
    }
    foreach ($p in $candidates) {
        if ($p -and (Test-Path -LiteralPath $p)) { return $p }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw "未找到 Python 解释器。请先激活 Conda/venv 环境或通过 -PythonExe 指定路径。"
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  STEP2DXF v4.0.11 - 精简一键打包（不执行测试）" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$Py = Resolve-Step2DxfPython -Explicit $PythonExe
$env:PYTHONUTF8 = "1"
Write-Host "[1/3] Python 解释器: $Py" -ForegroundColor Green

& $Py -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[2/3] 未检测到 PyInstaller，正在自动安装..." -ForegroundColor Yellow
    & $Py -m pip install pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 安装失败。" }
}

$Has7z = [bool](Get-Command 7z -ErrorAction SilentlyContinue)
if (-not $Has7z -and (Test-Path "C:\Program Files\7-Zip\7z.exe")) {
    $env:PATH = "C:\Program Files\7-Zip;$env:PATH"; $Has7z = $true
} elseif (-not $Has7z -and (Test-Path "C:\Program Files (x86)\7-Zip\7z.exe")) {
    $env:PATH = "C:\Program Files (x86)\7-Zip;$env:PATH"; $Has7z = $true
}
if (-not $Has7z) {
    & $Py -c "import py7zr" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[2/3] 未检测到 7-Zip，正在自动安装 py7zr..." -ForegroundColor Yellow
        & $Py -m pip install py7zr
        if ($LASTEXITCODE -ne 0) { throw "py7zr 安装失败，请手动安装 7-Zip 或 py7zr。" }
    }
}
Write-Host "[2/3] 打包工具已就绪。" -ForegroundColor Green

Write-Host "[3/3] 正在构建 EXE 并压缩发布包..." -ForegroundColor Cyan
$BuildArgs = @(
    (Join-Path $RootDir "scripts\build_release.py"),
    "--exe", "--format", "7z",
    "--out", $OutPath
)
if ($CleanOutputs) { $BuildArgs += "--clean-outputs" }
if ($ResetConfig) { $BuildArgs += "--reset-config" }
if ($KeepSwOpenGL) { $BuildArgs += "--keep-sw-opengl" }

& $Py @BuildArgs
if ($LASTEXITCODE -ne 0) {
    throw "打包失败 (退出码: $LASTEXITCODE)。"
}

$ResolvedOut = if ([System.IO.Path]::IsPathRooted($OutPath)) { $OutPath } else { Join-Path $RootDir $OutPath }
if (-not (Test-Path -LiteralPath $ResolvedOut)) {
    throw "未找到输出文件: $ResolvedOut"
}
$SizeMB = [math]::Round((Get-Item -LiteralPath $ResolvedOut).Length / 1MB, 2)
Write-Host "[OK] 打包完成: $ResolvedOut ($SizeMB MB)" -ForegroundColor Green
