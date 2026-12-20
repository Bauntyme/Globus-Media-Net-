Push-Location $PSScriptRoot
try {
    $ErrorActionPreference = "Stop"
    if (!(Test-Path -LiteralPath ".env")) { throw ".env fayli topilmadi" }
    python -X utf8 -c "import psycopg2, dotenv, requests, bs4, aiohttp" 2>$null
    if ($LASTEXITCODE -ne 0) {
        python -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw "Kutubxonalarni o'rnatib bo'lmadi" }
    }
    if (!(Test-Path -LiteralPath ".tools/cloudflared.exe")) {
        New-Item -ItemType Directory -Force -Path .tools | Out-Null
        $release = Invoke-RestMethod https://api.github.com/repos/cloudflare/cloudflared/releases/latest
        $asset = $release.assets | Where-Object { $_.name -eq 'cloudflared-windows-amd64.exe' }
        if (!$asset.digest) { throw "Cloudflared nazorat summasi topilmadi" }
        Invoke-WebRequest -UseBasicParsing -Uri $asset.browser_download_url -OutFile .tools/cloudflared.tmp
        if ("sha256:$((Get-FileHash .tools/cloudflared.tmp).Hash)" -ne $asset.digest) { throw "Cloudflared tekshiruvdan o'tmadi" }
        Rename-Item -LiteralPath .tools/cloudflared.tmp -NewName cloudflared.exe
    }
    python -X utf8 -u server.py
} finally {
    Pop-Location
}
