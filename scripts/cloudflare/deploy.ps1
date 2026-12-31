[CmdletBinding()]
param(
    [ValidateSet("staging", "production")]
    [string]$Environment = "staging",
    [Parameter(Mandatory)]
    [uri]$ApiUrl,
    [switch]$MigrationsApplied,
    [switch]$ConfirmProduction
)

$ErrorActionPreference = "Stop"
$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

if (-not $ApiUrl.IsAbsoluteUri -or $ApiUrl.Scheme -ne "https" -or $ApiUrl.UserInfo) {
    throw "ApiUrl must be an HTTPS origin without embedded credentials."
}
if ($ApiUrl.AbsolutePath -notin @("", "/") -or $ApiUrl.Query -or $ApiUrl.Fragment) {
    throw "ApiUrl must be an origin without a path, query, or fragment."
}
if (-not $MigrationsApplied) {
    throw "Apply and verify the target database migration before deploying."
}
if ($Environment -eq "production" -and -not $ConfirmProduction) {
    throw "Production deployment requires the explicit -ConfirmProduction switch."
}
if ($Environment -eq "production" -and $ApiUrl.IsLoopback) {
    throw "Production ApiUrl must not be a loopback address."
}
if ($Environment -eq "staging" -and $ApiUrl.IsLoopback) {
    throw "Staging ApiUrl must be a deployed HTTPS origin."
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Wrangler must build the API Container image; run this script on a Docker-compatible Linux runner or use Workers Builds."
}
if ((Get-Content (Join-Path $repositoryRoot "wrangler.jsonc") -Raw).Contains("example.invalid")) {
    throw "Replace the example.invalid staging/production origins in wrangler.jsonc with verified HTTPS origins."
}

$previousApiUrl = $env:NEXT_PUBLIC_FINRAG_API_URL
Push-Location $repositoryRoot
try {
    pnpm exec wrangler whoami
    if ($LASTEXITCODE -ne 0) {
        throw "Wrangler authentication is unavailable."
    }

    $env:NEXT_PUBLIC_FINRAG_API_URL = $ApiUrl.GetLeftPart([System.UriPartial]::Authority).TrimEnd("/")
    pnpm --filter @finrag/web run cf:build
    if ($LASTEXITCODE -ne 0) {
        throw "OpenNext Cloudflare build failed."
    }

    pnpm exec wrangler deploy --config wrangler.jsonc --env $Environment
    if ($LASTEXITCODE -ne 0) {
        throw "API Worker/Container deployment failed."
    }

    pnpm exec wrangler deploy --config apps/web/wrangler.jsonc --env $Environment
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend Worker deployment failed."
    }
}
finally {
    if ($null -eq $previousApiUrl) {
        Remove-Item Env:\NEXT_PUBLIC_FINRAG_API_URL -ErrorAction SilentlyContinue
    }
    else {
        $env:NEXT_PUBLIC_FINRAG_API_URL = $previousApiUrl
    }
    Pop-Location
}
