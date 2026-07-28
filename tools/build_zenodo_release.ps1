param(
    [string]$Python = "python",
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$version = (Get-Content -LiteralPath (Join-Path $repoRoot "VERSION") -Raw).Trim()
$releaseDir = Join-Path $repoRoot "release"
$stageDir = Join-Path $releaseDir "principle-machine-$version"
$archivePath = Join-Path $releaseDir "principle-machine-$version.zip"

if (-not $stageDir.StartsWith((Join-Path $repoRoot "release"))) {
    throw "Unexpected staging path: $stageDir"
}

New-Item -ItemType Directory -Path $releaseDir -Force | Out-Null
if (Test-Path -LiteralPath $stageDir) {
    $resolvedStage = (Resolve-Path -LiteralPath $stageDir).Path
    if ($resolvedStage -ne $stageDir) {
        throw "Unexpected existing staging path: $resolvedStage"
    }
    Remove-Item -LiteralPath $resolvedStage -Recurse -Force
}
if (Test-Path -LiteralPath $archivePath) {
    $resolvedArchive = (Resolve-Path -LiteralPath $archivePath).Path
    if ($resolvedArchive -ne $archivePath) {
        throw "Unexpected existing archive path: $resolvedArchive"
    }
    Remove-Item -LiteralPath $resolvedArchive -Force
}
New-Item -ItemType Directory -Path $stageDir -Force | Out-Null

$rootFiles = @(
    ".gitignore",
    ".python-version",
    "CHANGELOG.md",
    "CITATION.cff",
    "LICENSE",
    "LICENSE-DATA",
    "LICENSE_SCOPE.md",
    "README.md",
    "README.zh-CN.md",
    "RELEASE_NOTES.md",
    "REPRODUCIBILITY.md",
    "THIRD_PARTY_NOTICES.md",
    "VERSION",
    "ZENODO_SOFTWARE_METADATA.md",
    "requirements.in",
    "requirements.lock"
)

foreach ($name in $rootFiles) {
    Copy-Item -LiteralPath (Join-Path $repoRoot $name) -Destination $stageDir
}

Get-ChildItem -LiteralPath $repoRoot -File -Filter "*.py" |
    ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $stageDir
    }

foreach ($directory in @("examples", "schemas", "tests", "paper_experiments")) {
    Copy-Item -LiteralPath (Join-Path $repoRoot $directory) `
        -Destination (Join-Path $stageDir $directory) -Recurse
}

$configTarget = Join-Path $stageDir "configs"
New-Item -ItemType Directory -Path $configTarget -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $repoRoot "configs\models.example.json") `
    -Destination $configTarget

$docsTarget = Join-Path $stageDir "docs"
New-Item -ItemType Directory -Path $docsTarget -Force | Out-Null
$docs = @(
    "IR_V1.md",
    "T3_CANDIDATE_ADJUDICATION.md",
    "T4_EXECUTABLE_LAWS.md",
    "T4_CONTINUOUS_SIMULATION.md",
    "T5_CONTINUOUS_SIMULATION_PROTOTYPE.md",
    "ROADMAP_T0_T7_STATUS.md",
    "PAPER_V3_CLAIMS_AND_SCOPE.md",
    "PAPER_V3_EXPERIMENT_PROTOCOL.md",
    "PAPER_V3_EXPERIMENT_TASKS.md"
)
foreach ($name in $docs) {
    Copy-Item -LiteralPath (Join-Path $repoRoot "docs\$name") `
        -Destination $docsTarget
}

$toolsTarget = Join-Path $stageDir "tools"
New-Item -ItemType Directory -Path $toolsTarget -Force | Out-Null
Copy-Item -LiteralPath $PSCommandPath -Destination $toolsTarget

Get-ChildItem -LiteralPath $stageDir -Directory -Recurse -Force |
    Where-Object { $_.Name -in @("__pycache__", ".pytest_cache") } |
    Sort-Object FullName -Descending |
    Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $stageDir -File -Recurse -Force |
    Where-Object { $_.Extension -in @(".pyc", ".pyo") } |
    Remove-Item -Force

$forbidden = @(
    "configs\models.json",
    "test",
    "test1",
    "test2",
    "run_records",
    ".tmp_pdf_tooling",
    ".pnpm-store",
    "output"
)
foreach ($relative in $forbidden) {
    if (Test-Path -LiteralPath (Join-Path $stageDir $relative)) {
        throw "Forbidden release path was copied: $relative"
    }
}

if (-not $SkipTests) {
    $testReport = Join-Path $stageDir "TEST_REPORT.txt"
    Push-Location $stageDir
    try {
        # unittest writes verbose progress to stderr. Let cmd merge both streams
        # so PowerShell does not wrap successful output as NativeCommandError.
        $testCommand = "`"$Python`" -B -m unittest discover -s tests -v > `"$testReport`" 2>&1"
        & $env:ComSpec /d /c $testCommand
        $testExitCode = $LASTEXITCODE
        Get-Content -LiteralPath $testReport
        if ($testExitCode -ne 0) {
            throw "Release test suite failed with exit code $testExitCode"
        }
    }
    finally {
        Pop-Location
    }
}

$manifestPath = Join-Path $stageDir "MANIFEST.sha256"
$manifestLines = Get-ChildItem -LiteralPath $stageDir -File -Recurse |
    Where-Object { $_.FullName -ne $manifestPath } |
    Sort-Object FullName |
    ForEach-Object {
        $relative = $_.FullName.Substring($stageDir.Length + 1).Replace("\", "/")
        $hash = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        "$hash  $relative"
    }
[System.IO.File]::WriteAllLines(
    $manifestPath,
    $manifestLines,
    [System.Text.UTF8Encoding]::new($false)
)

Compress-Archive -LiteralPath $stageDir -DestinationPath $archivePath `
    -CompressionLevel Optimal
$archiveHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant()
$checksumPath = "$archivePath.sha256"
[System.IO.File]::WriteAllText(
    $checksumPath,
    "$archiveHash  $([System.IO.Path]::GetFileName($archivePath))`n",
    [System.Text.UTF8Encoding]::new($false)
)

$fileCount = (Get-ChildItem -LiteralPath $stageDir -File -Recurse).Count
$byteCount = (Get-Item -LiteralPath $archivePath).Length
Write-Output "Stage: $stageDir"
Write-Output "Archive: $archivePath"
Write-Output "Files: $fileCount"
Write-Output "Archive bytes: $byteCount"
Write-Output "SHA-256: $archiveHash"
