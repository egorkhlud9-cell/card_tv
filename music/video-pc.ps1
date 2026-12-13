param([string]$Device)
$ErrorActionPreference = 'Stop'
if (-not $Device) { $Device = Read-Host 'SSH user@address (egor@...)' }
if ($Device -notmatch '^[a-zA-Z0-9_][a-zA-Z0-9_.@:-]*$') { throw 'Invalid SSH host' }
$dir = Join-Path $env:LOCALAPPDATA 'ZeroMusicVideo'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$python = Join-Path $dir 'venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv "$dir\venv" }
    else { python -m venv "$dir\venv" }
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.11+ required' }
}
& $python -m pip install --disable-pip-version-check --only-binary=:all: --upgrade yt-dlp yt-dlp-ejs deno pillow
if ($LASTEXITCODE -ne 0) { throw 'Video dependencies could not be installed' }
foreach ($name in 'video-link.py','cinema.py','covers.py') {
    Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/egorkhlud9-cell/card_tv/zero-music/music/$name" -OutFile "$dir\$name"
}
& $python -u "$dir\video-link.py" $Device
