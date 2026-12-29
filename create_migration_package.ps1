<#
.SYNOPSIS
    このアプリ一式を別PCへ移行するためのZIPパッケージを作成します。

.DESCRIPTION
    .venv / __pycache__ / .pytest_cache は除外します（新PCで setup.bat により再作成するため）。
    output フォルダ内の生成済みExcelファイルと、data フォルダ内の利用者DB(users.accdb)は
    既定では除外します（新PCでは空の状態から開始し、初回起動時に自動再作成されます）。
    テスト用に既存データも一緒に移行したい場合は -IncludeOutputFiles / -IncludeUsageData を指定してください。

.EXAMPLE
    .\create_migration_package.ps1
    .\create_migration_package.ps1 -IncludeUsageData -IncludeOutputFiles -Destination "D:\移行用"
#>
param(
    [string]$Destination = "$PSScriptRoot\..",
    [switch]$IncludeUsageData,
    [switch]$IncludeSavedItems,
    [switch]$IncludeOutputFiles
)

$ErrorActionPreference = "Stop"

$sourceRoot = $PSScriptRoot
$projectName = Split-Path -Leaf $sourceRoot
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$stagingDir = Join-Path $env:TEMP "migration_staging_$stamp"
$zipName = "${projectName}_移行用_$stamp.zip"
$zipPath = Join-Path $Destination $zipName

if (-not (Test-Path $Destination)) {
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
}

Write-Host "ステージング用フォルダを作成します: $stagingDir"
New-Item -ItemType Directory -Path $stagingDir -Force | Out-Null

# .venv / __pycache__ / .pytest_cache を除外してコピー（robocopyの終了コード1,2,3は正常）
$robocopyArgs = @(
    $sourceRoot, $stagingDir, "/E", "/XD", ".venv", "__pycache__", ".pytest_cache", ".git",
    "/XF", ".session_secret", ".env",
    "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS"
)
robocopy @robocopyArgs | Out-Null
if ($LASTEXITCODE -ge 8) {
    throw "robocopyでのコピーに失敗しました（終了コード: $LASTEXITCODE）"
}

if (-not $IncludeOutputFiles) {
    $stagedOutput = Join-Path $stagingDir "output"
    if (Test-Path $stagedOutput) {
        Get-ChildItem -Path $stagedOutput -File | Remove-Item -Force
        Write-Host "output フォルダ内の生成済みファイルを除外しました。"
    }
}

if (-not $IncludeUsageData) {
    $stagedDb = Join-Path $stagingDir "data\users.accdb"
    if (Test-Path $stagedDb) {
        Remove-Item $stagedDb -Force
        Write-Host "data\users.accdb（利用者DB）を除外しました。新PCの初回起動時に自動再作成されます。"
    }
}

if (-not $IncludeSavedItems) {
    foreach ($name in @('saved_items.sqlite3', 'saved_items.sqlite3-journal', 'saved_items.sqlite3-wal', 'saved_items.sqlite3-shm')) {
        $stagedItems = Join-Path $stagingDir "data\$name"
        if (Test-Path -LiteralPath $stagedItems) {
            Remove-Item -LiteralPath $stagedItems -Force
        }
    }
}

if (Test-Path $zipPath) {
    Remove-Item $zipPath -Force
}
Write-Host "ZIPを作成します: $zipPath"
Compress-Archive -Path (Join-Path $stagingDir "*") -DestinationPath $zipPath -CompressionLevel Optimal

Remove-Item $stagingDir -Recurse -Force

Write-Host ""
Write-Host "完成しました: $zipPath"
Write-Host "この ZIP を移行先PCへコピーし、移行マニュアル(MIGRATION.md)の手順に従ってください。"
