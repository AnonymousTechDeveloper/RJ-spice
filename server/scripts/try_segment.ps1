# Sends scripts/sample_segment.json to a running server, prints the RJ script
# and plays the generated audio. Usage (from the server folder):
#   powershell -ExecutionPolicy Bypass -File scripts\try_segment.ps1 [-Style fact]
param(
    [string]$Server = "http://127.0.0.1:8765",
    [ValidateSet("", "mood", "fact", "context", "intro", "outro")]
    [string]$Style = ""
)

$body = Get-Content -Raw (Join-Path $PSScriptRoot "sample_segment.json") | ConvertFrom-Json
if ($Style) { $body | Add-Member -NotePropertyName style -NotePropertyValue $Style -Force }
$json = $body | ConvertTo-Json -Depth 6

$res = Invoke-RestMethod -Method Post -Uri "$Server/segment" -ContentType "application/json" -Body $json
Write-Host "Style   : $($res.style)"
Write-Host "LLM     : $($res.llm_provider)"
Write-Host "TTS     : $($res.tts_provider)"
Write-Host "Timings : $($res.timings_ms | ConvertTo-Json -Compress)"
Write-Host "Facts   :"; $res.facts_used | ForEach-Object { Write-Host "  - $_" }
Write-Host "`nScript  : $($res.script)`n"

if ($res.audio_url) {
    $out = Join-Path $env:TEMP "spotify-rj-test.wav"
    Invoke-WebRequest -Uri $res.audio_url -OutFile $out
    (New-Object Media.SoundPlayer $out).PlaySync()
}
