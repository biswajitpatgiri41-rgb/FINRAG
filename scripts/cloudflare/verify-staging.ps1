[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [uri]$WebUrl,
    [Parameter(Mandatory)]
    [uri]$ApiUrl
)

$ErrorActionPreference = "Stop"
foreach ($url in @($WebUrl, $ApiUrl)) {
    if (-not $url.IsAbsoluteUri -or $url.Scheme -ne "https" -or $url.UserInfo) {
        throw "WebUrl and ApiUrl must be HTTPS origins without embedded credentials."
    }
}

$webResponse = Invoke-WebRequest -Uri $WebUrl -Method Get -TimeoutSec 30
if ($webResponse.StatusCode -ne 200) {
    throw "Frontend smoke check did not return HTTP 200."
}

$health = Invoke-RestMethod -Uri ($ApiUrl.ToString().TrimEnd("/") + "/health") -TimeoutSec 30
if ($health.status -ne "ok") {
    throw "API liveness check returned an unexpected response."
}

$readiness = Invoke-RestMethod -Uri ($ApiUrl.ToString().TrimEnd("/") + "/ready") -TimeoutSec 30
if ($readiness.status -ne "ready") {
    throw "API readiness check returned an unexpected response."
}

Write-Output "Frontend HTTP 200; API liveness and readiness passed."
