#Requires -Version 5.1
<#
.SYNOPSIS
    VaM 异常包管理工具 —— 一键发布到 GitHub 并创建 Release

.DESCRIPTION
    1. 检查 git / gh 环境与登录状态
    2. 初始化本地仓库（如需要），自动生成 .gitignore / README / .gitattributes
    3. 提交并推送到 GitHub（仓库不存在则自动创建）
    4. 打 tag，创建 Release 并上传 VaMPackageManager.exe

.EXAMPLE
    .\publish.ps1 -Version v1.0.0

.EXAMPLE
    .\publish.ps1 -Version v1.0.1 -Visibility private -IncludeExeInRepo -NotesFile .\RELEASE_NOTES.md

.NOTES
    请将本文件保存为 UTF-8 with BOM 编码，否则中文输出可能乱码。
#>
[CmdletBinding()]
param(
    [string]$RepoName      = "VaMPackageManager",
    [ValidateSet("public","private")]
    [string]$Visibility    = "public",
    [string]$Version       = "v1.0.0",
    [string]$ExePath       = "",
    [string]$ReleaseTitle  = "",
    [string]$NotesFile     = "",
    [string]$CommitMessage = "",
    [string]$Description   = "VaM 异常包管理工具 - 检测与管理 Virt-A-Mate 的异常/重复/缺失 Var 包",
    [switch]$IncludeExeInRepo
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

function Info($m){ Write-Host "[INFO] $m" -ForegroundColor Cyan }
function Ok($m)  { Write-Host "[ OK ] $m" -ForegroundColor Green }
function Warn($m){ Write-Host "[WARN] $m" -ForegroundColor Yellow }
function Fail($m){ Write-Host "[FAIL] $m" -ForegroundColor Red; exit 1 }

Write-Host ""
Write-Host "===============================================" -ForegroundColor Magenta
Write-Host "  VaM 异常包管理工具 · 一键发布脚本" -ForegroundColor Magenta
Write-Host "===============================================" -ForegroundColor Magenta
Write-Host ""

# ---------------------------------------------------------------- 1. 环境检查
Info "步骤 1/8 检查环境依赖..."
foreach($cmd in @("git","gh")){
    if(-not (Get-Command $cmd -ErrorAction SilentlyContinue)){
        Fail "未找到命令 '$cmd'。请先安装：`n  git: https://git-scm.com/download/win`n  gh : https://cli.github.com/"
    }
}
Ok "git / gh 已安装"

gh auth status *> $null
if($LASTEXITCODE -ne 0){
    Fail "gh 未登录 GitHub，请先在终端执行： gh auth login"
}
$GitHubUser = (gh api user -q .login).Trim()
if([string]::IsNullOrWhiteSpace($GitHubUser)){ Fail "无法获取 GitHub 用户名，请重新 gh auth login" }
Ok "已登录 GitHub 账户：$GitHubUser"

# git 身份兜底
$gName  = git config user.name  2>$null
$gEmail = git config user.email 2>$null
if([string]::IsNullOrWhiteSpace($gName) -or [string]::IsNullOrWhiteSpace($gEmail)){
    Warn "git 未配置 user.name / user.email，使用 GitHub 账户信息兜底"
    git config user.name  $GitHubUser
    git config user.email "$GitHubUser@users.noreply.github.com"
}

# ---------------------------------------------------------------- 2. 查找 exe
Info "步骤 2/8 定位 VaMPackageManager.exe ..."
$exeFull = $null
if($ExePath -and (Test-Path $ExePath)){
    $exeFull = (Resolve-Path $ExePath).Path
} else {
    $found = Get-ChildItem -Path $Root -Recurse -Filter "VaMPackageManager.exe" -File -ErrorAction SilentlyContinue |
             Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if($found){ $exeFull = $found.FullName }
}
if($exeFull){
    Ok "找到 exe：$exeFull"
    $exeSizeMB = [math]::Round((Get-Item $exeFull).Length / 1MB, 2)
    Info "大小：$exeSizeMB MB"
    if($exeSizeMB -gt 2048){ Fail "exe 超过 GitHub Release 单个附件 2GB 限制" }
} else {
    Warn "未找到 VaMPackageManager.exe，本次将只发布源码（可用 -ExePath 指定路径）"
}

# ---------------------------------------------------------------- 3. git init
Info "步骤 3/8 初始化本地 Git 仓库..."
if(-not (Test-Path (Join-Path $Root ".git"))){
    git init | Out-Null
    git symbolic-ref HEAD refs/heads/main
    Ok "已初始化仓库，默认分支 main"
} else {
    Ok "已是 Git 仓库"
}

# ---------------------------------------------------------------- 4. 生成配置文件
Info "步骤 4/8 生成 .gitignore / .gitattributes / README.md ..."

$gitignorePath = Join-Path $Root ".gitignore"
$gitignoreLines = @(
    "# ---- .NET / Visual Studio ----",
    "[Bb]in/",
    "[Oo]bj/",
    "[Dd]ebug/",
    "[Rr]elease/",
    ".vs/",
    "*.user",
    "*.suo",
    "*.pdb",
    "*.cache",
    "*.nupkg",
    "",
    "# ---- IDE ----",
    ".vscode/",
    ".idea/",
    "",
    "# ---- 系统 ----",
    "Thumbs.db",
    "Desktop.ini",
    ".DS_Store",
    "",
    "# ---- 临时 / 打包 ----",
    "*.log",
    "*.tmp",
    "dist/",
    "publish/",
    "_publish/"
)
if(-not $IncludeExeInRepo){
    $gitignoreLines += @("", "# exe 不进源码仓库，仅作为 Release 附件", "*.exe", "!*.exe.config")
}
Set-Content -Path $gitignorePath -Value $gitignoreLines -Encoding UTF8
Ok ".gitignore 已生成"

$gitattrPath = Join-Path $Root ".gitattributes"
if(-not (Test-Path $gitattrPath)){
    @(
        "* text=auto",
        "*.exe binary",
        "*.dll binary",
        "*.png binary",
        "*.jpg binary",
        "*.ico binary",
        "*.zip binary"
    ) | Set-Content -Path $gitattrPath -Encoding UTF8
    Ok ".gitattributes 已生成"
} else { Ok ".gitattributes 已存在，跳过" }

$readmePath = Join-Path $Root "README.md"
if(-not (Test-Path $readmePath)){
    $readme = @"
# VaM 异常包管理工具 (VaM Package Manager)

用于检测、排查与管理 **Virt-A-Mate (VaM)** 中异常、重复、缺失依赖的 Var 包。

## ✨ 功能特性

- 扫描 AddonPackages 目录，识别损坏 / 重复 / 缺失依赖的 Var 包
- 按依赖关系树展示异常链路，快速定位问题包
- 支持批量处理与导出异常报告
- 提供图形界面（WPF），开箱即用

> 请根据实际功能修改本节内容。

## 📥 下载

前往 **[Releases](../../releases)** 页面下载最新版 `VaMPackageManager.exe`，双击运行即可。

- 系统要求：Windows 10 / 11 (x64)
- 若提示缺少运行库，请安装 [.NET Desktop Runtime](https://dotnet.microsoft.com/download/dotnet)

## 🚀 使用方法

1. 启动 `VaMPackageManager.exe`
2. 选择 VaM 安装目录（或手动指定 AddonPackages 路径）
3. 点击「扫描」，等待分析完成
4. 查看异常列表并按需处理

## 🛠 从源码构建

```bash
git clone https://github.com/$GitHubUser/$RepoName.git
cd $RepoName
dotnet restore
dotnet build -c Release
# 或直接使用 Visual Studio 打开 .sln 生成