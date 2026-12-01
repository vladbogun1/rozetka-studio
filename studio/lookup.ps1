# Rozetka dictionaries for Codex: asks the running Rozetka Studio (no password, no exe start in the sandbox).
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File lookup.ps1 <categories|producers|series|attributes|values|photos|page> key=value ...
#   photos: words without "=" are joined into query, e.g.  photos MSI Thin 15 B12UCX
# ASCII only: Windows PowerShell 5.1 reads BOM-less files in the ANSI code page.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$kind = $args[0]
$params = @{}
$words = @()
foreach ($a in $args[1..($args.Count)]) {
    if ($a -and "$a".Contains("=")) {
        $k, $v = "$a".Split("=", 2)
        $params[$k] = $v
    } elseif ($a) {
        $words += "$a"
    }
}
if ($kind -eq "photos" -and $words.Count -gt 0) {
    $params["query"] = ((@($params["query"]) + $words) | Where-Object { $_ }) -join " "
}
$url = $env:RS_STUDIO_URL
if (-not $url) { $url = "http://127.0.0.1:8765" }
$json = @{ kind = $kind; params = $params } | ConvertTo-Json -Compress
$bytes = [Text.Encoding]::UTF8.GetBytes($json)
try {
    $r = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$url/api/lookup" -Body $bytes `
        -ContentType "application/json; charset=utf-8" -Headers @{ "X-Studio" = "1" } -TimeoutSec 60
    $raw = $r.RawContentStream.ToArray()
} catch {
    $resp = $_.Exception.Response
    if (-not $resp) { Write-Output ('{"error": "Rozetka Studio is not running: ' + $_.Exception.Message + '"}'); exit 1 }
    $ms = New-Object IO.MemoryStream
    $resp.GetResponseStream().CopyTo($ms)
    $raw = $ms.ToArray()
}
$text = [Text.Encoding]::UTF8.GetString($raw)
Write-Output $text
if (($text | ConvertFrom-Json).ok -ne $true) { exit 1 }
