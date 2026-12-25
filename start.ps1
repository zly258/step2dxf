<#
.SYNOPSIS
    STEP2DXF 一键启动脚本 (支持自动查找虚拟环境/Conda/系统 Python)
.EXAMPLE
    .\start.ps1
    .\start.ps1 convert input.stp -o output.dxf
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$AppArgs
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

function Resolve-Step2DxfPython {
    $candidates = @()
    if ($env:STEP2DXF_PYTHON) { $candidates += $env:STEP2DXF_PYTHON }
    $candidates += @(
        (Join-Path $RootDir ".venv\Scripts\python.exe"),
        (Join-Path $RootDir "venv\Scripts\python.exe")
    )
    if ($env:CONDA_PREFIX) {
        $candidates += (Join-Path $env:CONDA_PREFIX "python.exe")
    }
    foreach ($base in @($env:USERPROFILE, "C:\ProgramData")) {
        if ($base) {
            foreach ($dist in @("miniconda3", "anaconda3", "Miniconda3", "Anaconda3")) {
                $candidates += (Join-Path $base "$dist\envs\step2dxf\python.exe")
            }
        }
    }
    foreach ($p in $candidates) {
        if ($p -and (Test-Path -LiteralPath $p)) {
            return $p
        }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) { return $py.Source }
    throw "未找到 Python 解释器。请先安装 Python 3.10+ 或激活对应的 Conda/venv 环境。"
}

$PythonExe = Resolve-Step2DxfPython
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = Join-Path $RootDir "src"

Write-Host "[step2dxf] 使用 Python: $PythonExe" -ForegroundColor Cyan

$MainPy = Join-Path $RootDir "main.py"
if ($AppArgs -and $AppArgs.Count -gt 0) {
    & $PythonExe $MainPy @AppArgs
} else {
    & $PythonExe $MainPy
}
exit $LASTEXITCODE
