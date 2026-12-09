#requires -Version 7.0
param([Parameter(Mandatory)][ValidateSet('OpenAI','Full','DeployOpenAI','DeployFull','Security','DeployOpenAIReviewed','UnifiedDeploy','UnifiedReview','AlphaReview')][string]$Kind)
$ErrorActionPreference = 'Stop'

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$bundleDir = Join-Path $root 'review-bundles'
$names = @{
    OpenAI = 'Genesys-Voice-AI-Lab_OPENAI_RC_REVIEW.zip'
    Full = 'Genesys-Voice-AI-Lab_FULL_REVIEW.zip'
    DeployOpenAI = 'Genesys-Voice-AI-Lab_OPENAI_RC_DEPLOY.zip'
    DeployFull = 'Genesys-Voice-AI-Lab_v0.1.0-alpha.1_DEPLOY.zip'
    Security = 'Genesys-Voice-AI-Lab_SECURITY_REVIEW.zip'
    DeployOpenAIReviewed = 'Genesys-Voice-AI-Lab_OPENAI_RC_DEPLOY_SECURITY_REVIEW.zip'
    UnifiedDeploy = 'Genesys-Voice-AI-Lab_UNIFIED_DEPLOY.zip'
    UnifiedReview = 'Genesys-Voice-AI-Lab_UNIFIED_REVIEW.zip'
    AlphaReview = 'Genesys-Voice-AI-Lab_GITHUB_ALPHA_REVIEW.zip'
}
$allowlist = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'release-allowlist.txt') | Where-Object { $_ -and -not $_.StartsWith('#') }
$files = [Collections.Generic.SortedDictionary[string,byte[]]]::new([StringComparer]::Ordinal)
$encoding = [Text.UTF8Encoding]::new($false, $true)
$alpha = $Kind -eq 'AlphaReview'
$unified = $Kind.StartsWith('Unified') -or $alpha
$mode = if ($Kind -eq 'Security') { 'security' } elseif ($Kind.StartsWith('Deploy') -or $Kind -eq 'UnifiedDeploy') { 'deploy' } else { 'review' }
$scope = if ($unified -or $Kind.EndsWith('Full')) { 'full' } else { 'openai' }

foreach ($row in $allowlist) {
    $tags, $name = $row.Split(' ', 2)
    $selectors = $tags.Split(',')
    if ($mode -notin $selectors -and -not ($Kind -eq 'UnifiedDeploy' -and 'unifieddeploy' -in $selectors)) { continue }
    if ($mode -ne 'security' -and 'all' -notin $selectors -and $scope -notin $selectors -and -not ($unified -and 'unified' -in $selectors) -and -not ($alpha -and 'alpha' -in $selectors)) { continue }
    if ($name -notmatch '^(?:[.A-Za-z0-9_-]+/)*[.A-Za-z0-9_-]+$' -or $name -match '(^|/)\.{1,2}(/|$)') {
        throw "Invalid allowlist path: $name"
    }
    if ($name -match '(^|/)(\.git|\.venv|\.tools|\.scratch|local-operator|secrets|captures|recordings|review-bundles|\.env)(/|\.|$)' -or
        $name -match '\.(?:zip|pem|pfx|key|wav|pcm|pcmu|pcap|log)$') { throw "Excluded artifact class: $name" }
    $path = Join-Path $root $name
    $item = Get-Item -LiteralPath $path
    $parent = $item.Directory
    while ($null -ne $parent -and $parent.FullName -ne $root) {
        if ($parent.LinkType) { throw "Allowlist parent is a link: $name" }
        $parent = $parent.Parent
    }
    if ($item.PSIsContainer -or $item.LinkType -or $item.Length -gt 3MB) { throw "Unsafe allowlist item: $name" }
    $bytes = [IO.File]::ReadAllBytes($item.FullName)
    $contents = $encoding.GetString($bytes)
    if ($contents -match 'BEGIN (?:OPENSSH|RSA|EC|DSA)? ?PRIVATE KEY|\bgh[pousr]_[A-Za-z0-9]{28,}|\bgithub_pat_[A-Za-z0-9_]{40,}|\bsk-(?:proj-)?[A-Za-z0-9_-]{35,}') {
        throw "Credential-pattern hit in allowlisted content: $name"
    }
    $files.Add($name, $bytes)
}

function Digest([byte[]]$bytes) {
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant()
}

$index = @(
    '# Genesys Voice AI Lab bundle', '',
    "Scope: $Kind · v0.1.0-alpha.1", '',
    'Read the release notes, public installation docs, the Architect quickstart and the applicable qualification evidence.',
    'The OpenAI review evidence is the original local milestone. The full review includes the later regression evidence.',
    'Deployment scope requires the recorded technical and owner gates. No operator credentials or tenant coordinates are included.'
)
if ($Kind -eq 'Security') {
    $index = @(
        '# Genesys Voice AI Lab security review', '',
        '- [Owner report in Russian](reports/RELEASE_SECURITY_REVIEW_RU.md)',
        '- [CVE triage](evidence/CVE_TRIAGE.md) and [full Trivy report](evidence/TRIVY_OPENAI_RC_FULL.json)',
        '- [Exact OpenAI RC qualification](evidence/OPENAI_RC_READINESS.json)',
        '- [Source and history audit](evidence/RELEASE_SOURCE_AUDIT.json)',
        '- [Deployment instructions](docs/DEPLOYMENT_PLAN.md)',
        '- [Operator runbook in Russian](reports/DEV_OPERATOR_RUNBOOK_RU.md)',
        '- [Stage 00 deployment design snapshot](docs/STAGE_00_DEPLOYMENT_PLAN.md)'
    )
}
if ($unified) {
    $index = @(
        '# Genesys Voice AI Lab unified candidate', '',
        "Scope $Kind · v0.1.0-alpha.1", '',
        '- [Install, activate, update and roll back](docs/DEPLOYMENT_PLAN.md)',
        '- [Architect handoff](docs/ARCHITECT_QUICKSTART.md)',
        '- [Profiles and capabilities](docs/PROVIDER_CAPABILITIES.md)',
        '- [Release notes and known lab limitations](docs/RELEASE_NOTES.md)'
    )
    if ($Kind -eq 'UnifiedReview' -or $alpha) {
        $index += '- [Regression and exact deployment qualification](evidence/UNIFIED_QUALIFICATION.json)',
            '- [Full unified image scan](evidence/UNIFIED_TRIVY_FULL.json)',
            '- [Functional parity](docs/FEATURE_PARITY_MATRIX.md)'
    }
    if ($alpha) {
        $index += '- [GitHub alpha owner report](reports/GITHUB_ALPHA_RELEASE_RU.md)'
    }
}
$files.Add('REVIEW_INDEX.md', $encoding.GetBytes(($index -join "`n") + "`n"))
$inventory = foreach ($file in $files.GetEnumerator()) {
    [ordered]@{ path = $file.Key; bytes = $file.Value.Length; sha256 = (Digest $file.Value) }
}
$manifest = [ordered]@{ schema = 1; release = 'v0.1.0-alpha.1'; bundle = $Kind; files = @($inventory) }
$files.Add('MANIFEST.json', $encoding.GetBytes(($manifest | ConvertTo-Json -Depth 5) + "`n"))
$sums = foreach ($file in $files.GetEnumerator()) { "$(Digest $file.Value)  $($file.Key)" }
$files.Add('SHA256SUMS.txt', $encoding.GetBytes(($sums -join "`n") + "`n"))

$null = New-Item -ItemType Directory -Force -Path $bundleDir
$final = Join-Path $bundleDir $names[$Kind]
$temporary = "$final.partial"
$stream = [IO.File]::Open($temporary, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None)
try {
    $archive = [IO.Compression.ZipArchive]::new($stream, [IO.Compression.ZipArchiveMode]::Create, $false)
    try {
        foreach ($file in $files.GetEnumerator()) {
            $entry = $archive.CreateEntry($file.Key, [IO.Compression.CompressionLevel]::Optimal)
            $entry.LastWriteTime = [DateTimeOffset]::new(1980, 1, 1, 0, 0, 0, [TimeSpan]::Zero)
            $entryStream = $entry.Open()
            try { $entryStream.Write($file.Value) } finally { $entryStream.Dispose() }
        }
    } finally { $archive.Dispose() }
} finally { $stream.Dispose() }

$archive = [IO.Compression.ZipFile]::OpenRead($temporary)
try {
    if ($archive.Entries.Count -ne $files.Count) { throw 'Unexpected archive entry count.' }
    $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    foreach ($entry in $archive.Entries) {
        if (-not $files.ContainsKey($entry.FullName) -or -not $seen.Add($entry.FullName)) { throw 'Unexpected archive entry.' }
        $entryStream = $entry.Open()
        try { $hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($entryStream)).ToLowerInvariant() }
        finally { $entryStream.Dispose() }
        if ($hash -ne (Digest $files[$entry.FullName])) { throw "Invalid archive checksum: $($entry.FullName)" }
    }
} finally { $archive.Dispose() }
[IO.File]::Move($temporary, $final, $true)
Get-FileHash -LiteralPath $final -Algorithm SHA256 | Select-Object Path, Hash
