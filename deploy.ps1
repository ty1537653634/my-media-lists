# 一键推送到 GitHub（在项目目录运行）
# 用法：.\deploy.ps1 -RepoUrl "https://github.com/你的用户名/my-media-lists.git"
param(
    [Parameter(Mandatory = $true)]
    [string]$RepoUrl
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if (-not (Test-Path .git)) {
    git init -b main
}

$remote = git remote get-url origin 2>$null
if ($LASTEXITCODE -eq 0) {
    git remote set-url origin $RepoUrl
} else {
    git remote add origin $RepoUrl
}

git add -A
$status = git status --porcelain
if ($status) {
    git commit -m "chore: setup self-hosted media lists"
} else {
    Write-Host "没有新的改动，直接推送。" -ForegroundColor Yellow
}

git push -u origin main
if ($LASTEXITCODE -ne 0) {
    Write-Host "推送失败（git 退出码 $LASTEXITCODE），请按上方 git 提示处理后重试。" -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host @'

推送完成！接下来在 GitHub 网页上做 3 步：
  1. Settings -> Pages -> Build and deployment -> Source 选 "GitHub Actions"
  2. Settings -> Actions -> General -> Workflow permissions 选 "Read and write permissions" -> Save
  3. Actions -> 左侧选 update-and-deploy -> 右上 Run workflow -> Run

等绿色勾后，访问：
  https://<你的用户名>.github.io/<仓库名>/
把里面的 valid_tvbox.json 地址填到 Koreplay 即可（手机/电视也能直接访问，不再需要电脑开机跑服务）。
'@ -ForegroundColor Green
