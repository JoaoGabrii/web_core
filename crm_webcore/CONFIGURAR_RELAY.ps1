# Configuração opcional: executar após publicar o Cloudflare Worker.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$local = Join-Path $root ".local"
if (-not (Test-Path $local)) { New-Item -ItemType Directory -Path $local | Out-Null }
$url = (Read-Host "URL HTTPS do seu Cloudflare Relay (ex.: https://webcore-whatsapp-relay.seuusuario.workers.dev)").Trim().TrimEnd("/")
if (-not $url.StartsWith("https://")) { throw "Obrigatório HTTPS" }
$token = Read-Host "Chave WEBHOOK_SYNC_TOKEN (não será exibida)" -AsSecureString
$encoded = ConvertFrom-SecureString $token
if (-not $encoded) { throw "Chave vazia" }
$config = @{ url=$url; protected_token=$encoded } | ConvertTo-Json
[System.IO.File]::WriteAllText((Join-Path $local "relay-config.json"),$config)
Write-Host "Configurado com token criptografado pelo Windows. Reinicie o CRM." -ForegroundColor Green
