# On your own Windows PC: makes .env.server from your .env, ready to be copied to the server.
# Shows no keys. From the project folder:
#   powershell -ExecutionPolicy Bypass -File docker\make-server-env.ps1
param(
    [string]$Url = (Read-Host "Address of the app, such as https://autobot.duckdns.org"),
    [string]$Admins = (Read-Host "ERP email of the administrators, with commas between them"),
    [string]$Folder = (Split-Path $PSScriptRoot)
)
$ErrorActionPreference = "Stop"
$Url = $Url.Trim().TrimEnd("/")
if ($Url -notmatch '^https://[A-Za-z0-9.-]+$') { throw "The address must look like https://autobot.duckdns.org" }
if (-not $Admins.Trim()) { throw "At least one administrator is needed." }
$lines = [System.Collections.Generic.List[string]][IO.File]::ReadAllLines("$Folder\.env")

function Get-Setting($name) {
    $found = $lines | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -Last 1
    if ($found) { ($found -split "=", 2)[1].Trim().Trim('"', "'") } else { "" }
}
function Set-Setting($name, $value) {
    [void]$lines.RemoveAll([Predicate[string]] { param($l) $l -match "^\s*$name\s*=" })
    $lines.Add("$name=$value")
}

$notes = @()
if (-not (Get-Setting "DATABASE_URL")) { throw "DATABASE_URL is empty in .env, so there is nothing to host yet." }
if (-not (Get-Setting "ENCRYPTION_KEY")) {
    $key = "$Folder\backend\data\secret.key"
    if (-not (Test-Path $key)) { throw "No ENCRYPTION_KEY in .env and no backend\data\secret.key. Without the key, saved chats cannot be opened." }
    Set-Setting "ENCRYPTION_KEY" ([IO.File]::ReadAllText($key).Trim())
    $notes += "The key from backend\data\secret.key is in it as ENCRYPTION_KEY."
}
if (Get-Setting "GOOGLE_PUBSUB_KEY_FILE") {
    $notes += "GOOGLE_PUBSUB_KEY_FILE was a path on this PC, so it is empty now. See HOSTING.md, 'New mail'."
}
if ((Get-Setting "AI_PROVIDER") -eq "gemini") {
    $notes += "AI_PROVIDER is gemini: on its free plan Google may read and keep what is sent."
}
Set-Setting "PUBLIC_URL" $Url
Set-Setting "ADMIN_EMAILS" $Admins.Trim()
Set-Setting "ONBOARDING_ENABLED" "true"
Set-Setting "GOOGLE_PUBSUB_KEY_FILE" ""
Set-Setting "TEAMS_MCP_PATH" ""
Set-Setting "TEMPORAL_ADDRESS" ""
Set-Setting "COMPOSE_PROFILES" ""
$bytes = New-Object byte[] 24
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
Set-Setting "POSTGRES_PASSWORD" (($bytes | ForEach-Object { $_.ToString("x2") }) -join "")
Set-Setting "BACKUP_UPLOAD_URL" (Get-Setting "BACKUP_UPLOAD_URL")

# Docker takes $ for the name of another setting, unless the value is in single quotes.
for ($i = 0; $i -lt $lines.Count; $i++) {
    if ($lines[$i] -match "^\s*([A-Za-z_]+)\s*=\s*(.*[$].*)$") {
        $value = $Matches[2].Trim().Trim('"', "'")
        if ($value.Contains("'")) { throw "$($Matches[1]) has both a dollar sign and a quote in it. Choose another password." }
        $lines[$i] = "$($Matches[1])='$value'"
    }
}
[IO.File]::WriteAllText("$Folder\.env.server", (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
"Made $Folder\.env.server"
$notes | ForEach-Object { "- $_" }
"It holds all your keys: delete it here once it is on the server."
