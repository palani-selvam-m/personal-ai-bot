# On your own Windows PC, for a server too small to build the app: builds it here with Docker Desktop
# and sends it over. If the app is set up there already, it is updated as well. From the project folder:
#   powershell -ExecutionPolicy Bypass -File docker\send-to-server.ps1 -Server PUBLIC-IP -Key C:\path\to\your.key
param(
    [Parameter(Mandatory)][string]$Server,
    [Parameter(Mandatory)][string]$Key
)
$ErrorActionPreference = "Stop"
$to = "ubuntu@$Server"
$file = Join-Path ([IO.Path]::GetTempPath()) "autobot-images.tar"

function Assert-Worked($what) { if ($LASTEXITCODE -ne 0) { throw "$what did not work." } }

Push-Location (Split-Path $PSScriptRoot)
try {
    $machine = ssh -i $Key $to "uname -m"
    Assert-Worked "Signing in to the server"
    $platform = if ($machine -eq "aarch64") { "linux/arm64" } else { "linux/amd64" }
    "== Building for $platform"
    foreach ($part in "app", "backup") {
        docker build --quiet --platform $platform --target $part --tag "autobot-$part" --file docker/Dockerfile .
        Assert-Worked "Building $part"
    }
    docker save --output $file autobot-app autobot-backup
    Assert-Worked "Saving"
    "== Sending $([math]::Round((Get-Item $file).Length / 1MB)) MB"
    scp -i $Key $file "${to}:autobot-images.tar"
    Assert-Worked "Sending"
    "== Unpacking on the server"
    ssh -i $Key $to "docker load -q -i autobot-images.tar && rm autobot-images.tar && cd personal-ai-bot && if [ -f .env ]; then sh docker/update.sh --sent; fi"
    Assert-Worked "Unpacking or updating"
    "Done."
}
finally {
    Pop-Location
    if (Test-Path $file) { Remove-Item $file }
}
