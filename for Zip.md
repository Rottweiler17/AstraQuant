# AstraQuant — Safe Snapshot ZIP Packaging Script

Run the following PowerShell script from the repository root (`D:\Trading\AstraQuant`) to create a clean, portable ZIP snapshot without secrets, virtual environments, IDE config, caches, logs, local databases, market data dumps, or nested ZIP archives.

```powershell
$ErrorActionPreference = "Stop"

$sourceRoot = (Resolve-Path "D:\Trading\AstraQuant").Path
$destZip    = "D:\Trading\AstraQuant_ADR010_AngelOne_Phase1.zip"
$destZipFull = [System.IO.Path]::GetFullPath($destZip)

# Directories excluded at ANY depth (never descended into)
$excludedDirs = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
@(
    ".git",
    ".venv",
    "venv",
    "env",
    ".vscode",
    ".idea",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".next",
    "out",
    "dist",
    "build",
    "htmlcov",
    "logs",
    "data",
    "pgdata"
) | ForEach-Object { [void]$excludedDirs.Add($_) }

# Exact filenames excluded at ANY depth
$excludedFiles = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
@(
    ".env",
    ".coverage",
    ".DS_Store",
    "Thumbs.db"
) | ForEach-Object { [void]$excludedFiles.Add($_) }

# Extensions excluded at ANY depth
$excludedExtensions = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
@(
    ".pyc",
    ".pyo",
    ".pyd",
    ".pem",
    ".key",
    ".log",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".duckdb",
    ".wal",
    ".parquet",
    ".csv",
    ".gz",
    ".zip",
    ".tsbuildinfo"
) | ForEach-Object { [void]$excludedExtensions.Add($_) }

function Test-ShouldExcludeFile {
    param(
        [System.IO.FileInfo]$File,
        [string]$DestZipFullPath
    )

    if ([string]::Equals($File.FullName, $DestZipFullPath, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }

    $name = $File.Name
    if ($excludedFiles.Contains($name)) {
        return $true
    }

    # Exclude all .env.* files EXCEPT .env.example
    if ($name -like ".env.*" -and -not [string]::Equals($name, ".env.example", [System.StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }

    # Exclude Node debug logs and coverage shards
    if ($name -like "npm-debug.log*" -or $name -like "yarn-debug.log*" -or $name -like "pnpm-debug.log*" -or $name -like ".coverage.*") {
        return $true
    }

    if ($excludedExtensions.Contains($File.Extension)) {
        return $true
    }

    return $false
}

function Get-SafePackageFiles {
    param(
        [string]$DirectoryPath,
        [string]$DestZipFullPath
    )

    $dirInfo = [System.IO.DirectoryInfo]::new($DirectoryPath)

    foreach ($file in $dirInfo.GetFiles()) {
        if (-not (Test-ShouldExcludeFile -File $file -DestZipFullPath $DestZipFullPath)) {
            $file
        }
    }

    foreach ($subDir in $dirInfo.GetDirectories()) {
        if ($excludedDirs.Contains($subDir.Name) -or $subDir.Name -like "*.egg-info") {
            continue
        }
        Get-SafePackageFiles -DirectoryPath $subDir.FullName -DestZipFullPath $DestZipFullPath
    }
}

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

if (Test-Path $destZipFull) {
    Remove-Item -Path $destZipFull -Force
}

$filesToZip = @(Get-SafePackageFiles -DirectoryPath $sourceRoot -DestZipFullPath $destZipFull)

$archive = [System.IO.Compression.ZipFile]::Open($destZipFull, [System.IO.Compression.ZipArchiveMode]::Create)
try {
    foreach ($file in $filesToZip) {
        $relPath = $file.FullName.Substring($sourceRoot.Length).TrimStart('\', '/').Replace('\', '/')
        [void][System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $archive,
            $file.FullName,
            $relPath,
            [System.IO.Compression.CompressionLevel]::Optimal
        )
    }
}
finally {
    $archive.Dispose()
}

# Validate generated ZIP contents
$verifyArchive = [System.IO.Compression.ZipFile]::OpenRead($destZipFull)
try {
    $entries = @($verifyArchive.Entries | ForEach-Object { $_.FullName })
    $forbidden = @(
        $entries | Where-Object {
            $_ -match '(^|/)(\.git|\.venv|venv|env|\.vscode|\.idea|__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache|node_modules|\.next|out|dist|build|htmlcov|logs|data|pgdata)(/|$)' -or
            $_ -match '(^|/)\.env$' -or
            ($_ -match '(^|/)\.env\.[^/]+$' -and $_ -notmatch '(^|/)\.env\.example$') -or
            $_ -match '\.(pyc|pyo|pyd|pem|key|log|db|sqlite|sqlite3|duckdb|wal|parquet|csv|gz|zip|tsbuildinfo)$'
        }
    )

    if ($forbidden.Count -gt 0) {
        throw "Forbidden entries detected in ZIP: $($forbidden -join ', ')"
    }

    $required = @(
        ".env.example",
        "pyproject.toml",
        "uv.lock",
        "backend/app/main.py",
        "backend/app/db/migrations/versions/20261207_0001_initial_sprint1_foundation.py",
        "backend/app/db/migrations/versions/20261207_0002_sprint2_market_data_tables.py",
        "backend/app/db/migrations/versions/20261208_0003_sprint2_qa_and_batch_integrity.py",
        "backend/app/db/migrations/versions/20261208_0004_sprint2_stream_and_optchain_caps.py",
        "backend/app/db/migrations/versions/20261208_0005_sprint2_batch_publication_state.py",
        "backend/app/db/migrations/versions/20261208_0006_sprint3a_contract_master_foundation.py",
        "backend/app/db/migrations/versions/20261208_0007_sprint3a_review_corrections.py",
        "backend/app/db/migrations/versions/20261208_0008_sprint3a_tick_source_reference.py",
        "backend/app/db/migrations/versions/20261208_0009_sprint3a_tick_verification_default.py",
        "backend/app/db/migrations/versions/20261208_0010_sprint3a_tick_obs_source_guard.py",
        "backend/app/db/migrations/versions/20261208_0011_sprint3a_tick_null_guard.py",
        "frontend/package.json",
        "frontend/src/components/ContractCoveragePanel.tsx",
        "docs/MASTER_ARCHITECTURE.md",
        "docs/SPRINT2_ACCEPTANCE_REPORT.md",
        "docs/SPRINT3_ACCEPTANCE_REPORT.md",
        "docs/SPRINT3B_IMPLEMENTATION_PLAN.md",
        "docs/SPRINT3B_MATHEMATICAL_SPECIFICATION.md",
        "docs/SPRINT3B_REFERENCE_RATE_RESEARCH.md",
        "docs/SPRINT3B_API_CONTRACTS.md",
        "docs/SPRINT3B_TEST_STRATEGY.md",
        "docs/ADR/006-sprint3b-rate-benchmark-and-discounting.md",
        "docs/ADR/007-sprint3b-derivatives-pricing-and-greek-conventions.md",
        "docs/SPRINT3B_ARCHITECT_REVIEW.md",
        "docs/ARCHITECT_HANDOFF_REPORT.md",
        "backend/app/db/migrations/versions/20261215_0012_sprint3b_macro_rates_and_quant_runs.py",
        "backend/app/domain/quant.py",
        "backend/app/services/quant/rates.py",
        "backend/app/services/quant/pricing.py",
        "backend/app/services/quant/greeks.py",
        "backend/app/services/quant/iv_solver.py",
        "backend/app/services/quant/valuation.py",
        "tests/test_sprint3b_rates_and_migration.py",
        "tests/test_sprint3b_pricing_greeks_iv.py",
        "scripts/verify_and_package.cmd",
        "scripts/sql/pg_fresh_migration_checks.sql",
        "backend/app/domain/analytics.py",
        "backend/app/services/quant/volatility.py",
        "backend/app/services/quant/statistics.py",
        "tests/test_sprint3b3_volatility_statistics.py",
        "tests/test_sprint3b3_review_corrections.py",
        "backend/app/domain/risk.py",
        "backend/app/services/quant/monte_carlo.py",
        "backend/app/services/quant/risk_metrics.py",
        "tests/test_sprint3b4_monte_carlo_risk.py",
        "tests/test_sprint3b4_r12_rate_provenance.py",
        "backend/app/api/v1/quant.py",
        "backend/app/services/quant/facade.py",
        "tests/test_sprint3b5_quant_api.py",
        "frontend/src/app/quant/page.tsx",
        "frontend/src/lib/quantTypes.ts",
        "frontend/src/components/quant/QuantCommon.tsx",
        "frontend/src/components/quant/QuantRateInputs.tsx",
        "frontend/src/components/quant/QuantWorkbench.tsx",
        "frontend/src/components/quant/QuantPricingPanel.tsx",
        "frontend/src/components/quant/QuantVolatilityPanel.tsx",
        "frontend/src/components/quant/QuantStatisticsPanel.tsx",
        "frontend/src/components/quant/QuantMonteCarloPanel.tsx",
        "frontend/src/components/quant/QuantRiskPanel.tsx",
        "frontend/src/__tests__/quant.test.tsx",
        "tests/test_sprint3b5_r13_r14.py",
        "tests/test_sprint3b5_r15_cache_headers.py",
        "docs/PRODUCT_VISION_RECONCILIATION.md",
        "docs/SPRINT4_ARCHITECTURE_AND_DATA_READINESS.md",
        "docs/DECISION_REGISTER.md",
        "docs/PRODUCT_VISION.md",
        "CLAUDE.md",
        ".gitattributes",
        ".claude/settings.json",
        ".claude/agents/principal-architect.md",
        ".claude/agents/implementation-lead.md",
        ".claude/agents/quant-reviewer.md",
        ".claude/agents/market-data-reviewer.md",
        ".claude/agents/security-reviewer.md",
        ".claude/agents/qa-reviewer.md",
        ".claude/agents/frontend-reviewer.md",
        ".githooks/pre-commit",
        ".githooks/commit-msg",
        ".githooks/pre-push",
        "scripts/governance/protected_paths.txt",
        "scripts/governance/guard_lib.py",
        "scripts/governance/claude_pre_tool_guard.py",
        "scripts/governance/git_pre_commit.py",
        "scripts/governance/git_commit_msg.py",
        "scripts/governance/git_pre_push.py",
        "scripts/governance/check_review_evidence.py",
        "tests/test_governance_guards.py",
        "docs/governance/AGENT_GOVERNANCE.md",
        "docs/governance/REVIEW_CHECKLIST.md",
        "docs/governance/SPRINT_ACCEPTANCE_TEMPLATE.md",
        "docs/governance/DECISION_REGISTER.md",
        "docs/governance/KNOWN_RISKS.md",
        "docs/REPOSITORY_AUDIT_AND_RECONCILIATION_2026-12-16.md",
        "docs/SPRINT4_ARCHITECTURE.md",
        "docs/SPRINT4_DATA_REQUIREMENTS.md",
        "docs/SPRINT4_ORDERFLOW_MATHEMATICAL_SPECIFICATION.md",
        "docs/SPRINT4_TEST_STRATEGY.md",
        "docs/SPRINT4_PROVIDER_EVALUATION.md",
        "docs/SPRINT4_ACCEPTANCE_CRITERIA.md",
        "docs/ADR/008-aggressor-classification-from-order-match.md",
        "docs/governance/reviews/GOV-1_PRINCIPAL_ARCHITECT_REVIEW.md",
        "docs/governance/reviews/GOV-1_PA_VERIFICATION_ROUND1.md",
        "docs/governance/reviews/GOV-1_PA_VERIFICATION_ROUND2.md",
        "docs/governance/reviews/GOV-1_PA_VERIFICATION_ROUND3.md",
        "docs/governance/reviews/GOV-1_PA_VERIFICATION_ROUND4.md",
        "docs/governance/reviews/GOV-1_CORRECTIONS_AND_VERIFICATION.md",
        "docs/reviews/SPRINT4_MATH_SPEC_INDEPENDENT_REVIEW_R1.md",
        "docs/reviews/SPRINT4_MATH_SPEC_INDEPENDENT_REVIEW_R2.md",
        "docs/reviews/SPRINT4_MATH_SPEC_INDEPENDENT_REVIEW_R3.md",
        "docs/reviews/SPRINT4_SLICE41_INDEPENDENT_REVIEW.md",
        "backend/app/services/orderflow/__init__.py",
        "backend/app/services/orderflow/grid.py",
        "backend/app/services/orderflow/models.py",
        "backend/app/services/orderflow/classification.py",
        "backend/app/services/orderflow/footprint.py",
        "backend/app/services/orderflow/cvd.py",
        "tests/test_sprint4_1_orderflow.py",
        "backend/app/services/orderflow/profile.py",
        "tests/test_sprint4_2_volume_profile.py",
        "docs/reviews/SPRINT4_SLICE42_INDEPENDENT_REVIEW.md",
        "backend/app/services/orderflow/facade.py",
        "backend/app/api/v1/orderflow.py",
        "tests/test_sprint4_3_orderflow_api.py",
        "tests/golden/sprint4_3/footprint.json",
        "scripts/benchmarks/orderflow_compute_on_read.py",
        "docs/reviews/SPRINT4_SLICE43_INDEPENDENT_REVIEW.md",
        "frontend/src/lib/orderflowApi.ts",
        "frontend/src/components/orderflow/OrderFlowWorkbench.tsx",
        "frontend/src/app/orderflow/page.tsx",
        "frontend/src/__tests__/orderflow.test.tsx",
        "docs/reviews/SPRINT4_SLICE44_INDEPENDENT_REVIEW.md",
        "docs/ADR/010-read-only-broker-market-data-angel-one.md",
        "backend/app/ingestion/angel_one.py",
        "backend/app/ingestion/angel_one_cli.py",
        "tests/test_angel_one_adapter.py",
        "docs/reviews/ADR010_ANGEL_ONE_PHASE1_REVIEW.md"
    )
    foreach ($req in $required) {
        if ($entries -notcontains $req) {
            throw "Required entry missing from ZIP: $req"
        }
    }

    Write-Output "ZIP_CREATED: $destZipFull"
    Write-Output "TOTAL_ENTRIES: $($entries.Count)"
    Write-Output "FORBIDDEN_ENTRIES: 0"
    Write-Output "ZIP_SIZE_BYTES: $((Get-Item $destZipFull).Length)"
}
finally {
    $verifyArchive.Dispose()
}
```
