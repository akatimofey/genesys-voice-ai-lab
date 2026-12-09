param([string]$Directory = (Join-Path $PSScriptRoot '../.tools/local-smoke'), [switch]$Unified)
$ErrorActionPreference = 'Stop'
$target = [IO.Path]::GetFullPath($Directory)
if (Test-Path -LiteralPath $target) { throw 'Fixture directory already exists. Use a new disposable directory.' }
$null = New-Item -ItemType Directory -Path (Join-Path $target 'secrets') -Force
$random = [byte[]]::new(32)
[Security.Cryptography.RandomNumberGenerator]::Fill($random)
[IO.File]::WriteAllText((Join-Path $target 'secrets/genesys-api-key'), [Convert]::ToHexString($random))
[Security.Cryptography.RandomNumberGenerator]::Fill($random)
[IO.File]::WriteAllText((Join-Path $target 'secrets/genesys-signing-secret'), [Convert]::ToBase64String($random))
$configName = if ($Unified) { 'unified-local.example.toml' } else { 'local.example.toml' }
$config = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot "../config/$configName")
[IO.File]::WriteAllText((Join-Path $target 'active.toml'), $config)
[IO.File]::WriteAllText((Join-Path $target 'host.toml'), $config.Replace('/run/secrets/', 'secrets/'))
if (-not $IsWindows) {
    chmod 755 $target (Join-Path $target 'secrets')
    chmod 644 (Join-Path $target 'active.toml')
    chmod 640 (Join-Path $target 'secrets/genesys-api-key') (Join-Path $target 'secrets/genesys-signing-secret')
    Write-Output 'For Docker on Linux, grant only the container GID read/traverse permission to this synthetic fixture.'
}
Write-Output $target
