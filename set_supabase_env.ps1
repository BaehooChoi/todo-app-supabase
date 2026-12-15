# Supabase 접속 정보를 .env에 안전하게 넣어 주는 스크립트.
# 입력한 키는 화면에 보이지 않고(점으로 표시), 채팅이나 화면에 출력되지 않는다.
# 필요한 것은 Project URL 과 Publishable key 두 가지뿐이다. (secret 키는 쓰지 않는다)
$ErrorActionPreference = "Stop"
$envPath = Join-Path $PSScriptRoot ".env"

function Read-Plain($prompt, $secret) {
    if ($secret) {
        $s = Read-Host $prompt -AsSecureString
        return [System.Net.NetworkCredential]::new("", $s).Password.Trim()
    }
    return (Read-Host $prompt).Trim()
}

$url = Read-Plain "1) Project URL (https://....supabase.co)" $false
$pub = Read-Plain "2) Publishable key (sb_publishable_... 또는 anon)" $true

if ($url -notmatch '^https://[a-z0-9-]+\.supabase\.co/?$') { throw "URL 모양이 올바르지 않습니다. https://xxxx.supabase.co 형태여야 합니다." }
if (-not $pub) { throw "키가 비어 있습니다." }
if ($pub -like "sb_secret_*") { throw "secret 키입니다. RLS를 건너뛰므로 쓰지 않습니다. sb_publishable_ 로 시작하는 키를 넣어 주세요." }

# 로그인 세션 서명용 임의 키 생성 (이미 긴 값이 있으면 유지)
$bytes = New-Object byte[] 32
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$newSecret = [Convert]::ToBase64String($bytes)

$values = [ordered]@{
    STORAGE                  = "supabase"
    SUPABASE_URL             = $url.TrimEnd("/")
    SUPABASE_PUBLISHABLE_KEY = $pub
}

$lines = @()
if (Test-Path $envPath) { $lines = @(Get-Content -Encoding UTF8 $envPath) }

# 예전에 넣었던 secret 키 줄은 지운다
$lines = @($lines | Where-Object { $_ -notmatch '^\s*SUPABASE_SECRET_KEY\s*=' })

# SECRET_KEY: 없거나 짧거나 기본값이면 새로 만든다
$hasGood = $false
foreach ($l in $lines) {
    if ($l -match '^\s*SECRET_KEY\s*=\s*(.+)$') {
        $v = $Matches[1].Trim()
        if ($v.Length -ge 16 -and $v -ne "change-me" -and $v -ne "dev-only-change-me") { $hasGood = $true }
    }
}
if (-not $hasGood) {
    $lines = @($lines | Where-Object { $_ -notmatch '^\s*SECRET_KEY\s*=' })
    $lines += "SECRET_KEY=$newSecret"
}

foreach ($k in $values.Keys) {
    $found = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match "^\s*$k\s*=") { $lines[$i] = "$k=$($values[$k])"; $found = $true }
    }
    if (-not $found) { $lines += "$k=$($values[$k])" }
}
[System.IO.File]::WriteAllLines($envPath, $lines, (New-Object System.Text.UTF8Encoding $false))
Write-Host "`n.env에 Supabase 정보(URL, 공개 키), STORAGE=supabase, SECRET_KEY를 저장했습니다. (값은 화면에 표시하지 않았습니다)" -ForegroundColor Green
Write-Host "로컬 SQLite로 되돌리려면 .env의 STORAGE=sqlite 로 바꾸세요."
