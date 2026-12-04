# WebCore CRM — inicializador para Windows 10/11.
# Execute pelo arquivo INICIAR_WEBCORE_CRM.bat.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$local = Join-Path $root ".local"
if (-not (Test-Path $local)) { New-Item -ItemType Directory -Path $local | Out-Null }
$secretFile = Join-Path $local "session.secret"
$dbFile = Join-Path $root "webcore_crm.sqlite3"
if (-not (Test-Path $secretFile)) {
  $rand = New-Object byte[] 48
  $rng = New-Object System.Security.Cryptography.RNGCryptoServiceProvider
  $rng.GetBytes($rand)
  $rng.Dispose()
  [System.IO.File]::WriteAllText($secretFile, [Convert]::ToBase64String($rand))
}
$env:SESSION_SECRET = [System.IO.File]::ReadAllText($secretFile).Trim()
$env:COOKIE_SECURE = "false"
Remove-Item Env:\DATABASE_URL -ErrorAction SilentlyContinue
Remove-Item Env:\RAILWAY_ENVIRONMENT -ErrorAction SilentlyContinue

$pythonCmd = Get-Command py -ErrorAction SilentlyContinue
$venv = Join-Path $root ".venv"
$exe = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $exe)) {
  Write-Host "Criando o ambiente Python da WebCore..." -ForegroundColor Cyan
  $venvCreated = $false
  if ($pythonCmd) {
    foreach ($version in @("-3.11", "-3.12", "-3.13", "-3")) {
      & py $version -m venv $venv 2>$null
      if ($LASTEXITCODE -eq 0 -and (Test-Path $exe)) { $venvCreated = $true; break }
    }
  }
  if (-not $venvCreated) {
    & python -m venv $venv
    $venvCreated = ($LASTEXITCODE -eq 0 -and (Test-Path $exe))
  }
  if (-not $venvCreated) { throw "Python 3.11 ou superior nao encontrado. Instale Python em python.org e marque Add Python to PATH." }
}
$requirementsHash = (Get-FileHash (Join-Path $root "requirements.txt") -Algorithm SHA256).Hash
$installedHashFile = Join-Path $local "requirements.sha256"
$installedHash = if (Test-Path $installedHashFile) { [System.IO.File]::ReadAllText($installedHashFile).Trim() } else { "" }
if ($installedHash -ne $requirementsHash) {
  Write-Host "Instalando as dependencias do CRM (precisa internet nesta primeira vez)..." -ForegroundColor Cyan
  & $exe -m pip install -r (Join-Path $root "requirements.txt")
  if ($LASTEXITCODE -ne 0) { throw "Instalacao de dependencias falhou." }
  [System.IO.File]::WriteAllText($installedHashFile, $requirementsHash)
}
if (Test-Path $dbFile) {
  $bkDir = Join-Path $local "backups"
  if (-not (Test-Path $bkDir)) { New-Item -ItemType Directory -Path $bkDir | Out-Null }
  $target = Join-Path $bkDir ("webcore_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".sqlite3")
  Copy-Item $dbFile $target
  Get-ChildItem $bkDir -Filter "webcore_*.sqlite3" | Sort-Object LastWriteTime -Descending | Select-Object -Skip 14 | Remove-Item -Force
  Write-Host "Backup local criado." -ForegroundColor Green
} else {
  Write-Host "Primeiro acesso: crie o administrador." -ForegroundColor Cyan
  $email = Read-Host "E-mail para login (ex.: webcoredigital@outlook.com)"
  $pwd = Read-Host "Senha forte (12 caracteres ou mais)" -AsSecureString
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($pwd)
  try { $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
  finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
  if ($plain.Length -lt 12) { throw "Senha deve ter 12 ou mais caracteres." }
  if ($email -notmatch "^[^@\s]+@[^@\s]+\.[^@\s]+$") { throw "E-mail invalido." }
  $env:ADMIN_BOOTSTRAP_EMAIL = $email
  $env:ADMIN_BOOTSTRAP_PASSWORD = $plain
  $plain = $null
  Write-Host "Conta sera criada na inicializacao." -ForegroundColor Green
}

# Cloudflare Relay is optional, configured later and encrypted by Windows DPAPI.
$relayFile = Join-Path $local "relay-config.json"
if (Test-Path $relayFile) {
  $cfg = Get-Content $relayFile -Raw | ConvertFrom-Json
  $env:WEBHOOK_RELAY_URL = [string]$cfg.url
  $protectedToken = ConvertTo-SecureString ([string]$cfg.protected_token)
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($protectedToken)
  try { $env:WEBHOOK_SYNC_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
  finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}
Write-Host ""
Write-Host "WEBCORE CRM - MODO LOCAL" -ForegroundColor Cyan
Write-Host "Painel: http://127.0.0.1:8787/login" -ForegroundColor White
Write-Host "Use Ctrl+C para encerrar. Mantenha esta janela aberta." -ForegroundColor Yellow
Write-Host "Ao ligar de novo, use o mesmo arquivo e seus dados continuarao salvos." -ForegroundColor Green
Write-Host ""
& $exe (Join-Path $root "local_server.py")
if ($LASTEXITCODE -ne 0) { throw "CRM terminou com erro: " + $LASTEXITCODE }
