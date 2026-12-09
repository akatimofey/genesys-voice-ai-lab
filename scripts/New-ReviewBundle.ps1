#requires -Version 7.0
param([Parameter(Mandatory)][ValidateSet('OpenAI','Full','DeployOpenAI','DeployFull')][string]$Kind)
$ErrorActionPreference = 'Stop'

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$bundleDir = Join-Path $root 'review-bundles'
$names = @{
    OpenAI = 'Genesys-Voice-AI-Lab_OPENAI_RC_REVIEW.zip'
    Full = 'Genesys-Voice-AI-Lab_FULL_REVIEW.zip'
    DeployOpenAI = 'Genesys-Voice-AI-Lab_OPENAI_RC_DEPLOY.zip'
    DeployFull = 'Genesys-Voice-AI-Lab_v0.1.0-alpha.1_DEPLOY.zip'
}
$allowlist = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'release-allowlist.txt') | Where-Object { $_ -and -not $_.StartsWith('#') }
$files = [Collections.Generic.SortedDictionary[string,byte[]]]::new([StringComparer]::Ordinal)
$encoding = [Text.UTF8Encoding]::new($false, $true)
$mode = if ($Kind.StartsWith('Deploy')) { 'deploy' } else { 'review' }
$scope = if ($Kind.EndsWith('Full')) { 'full' } else { 'openai' }

foreach ($row in $allowlist) {
    $tags, $name = $row.Split(' ', 2)
    $selectors = $tags.Split(',')
    if ($mode -notin $selectors -or ('all' -notin $selectors -and $scope -notin $selectors)) { continue }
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
