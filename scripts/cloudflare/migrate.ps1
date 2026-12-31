[CmdletBinding()]
param(
    [ValidateSet("staging", "production")]
    [Parameter(Mandatory)]
    [string]$Environment
)

$ErrorActionPreference = "Stop"
$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

if (-not $env:DATABASE_URL) {
    throw "DATABASE_URL must be supplied through the approved secret injection mechanism."
}
if ($env:FINRAG_ENV -ne $Environment) {
    throw "Set FINRAG_ENV to the requested target environment before running migrations."
}

Push-Location $repositoryRoot
try {
    uv run --package finrag-api alembic -c services/api/alembic.ini current
    if ($LASTEXITCODE -ne 0) {
        throw "Could not read the current database revision."
    }
    uv run --package finrag-api alembic -c services/api/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) {
        throw "Database migration failed."
    }
    uv run --package finrag-api alembic -c services/api/alembic.ini current
    if ($LASTEXITCODE -ne 0) {
        throw "Could not verify the resulting database revision."
    }
}
finally {
    Pop-Location
}
