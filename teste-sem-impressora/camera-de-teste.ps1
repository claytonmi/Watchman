# Camera simulada: mostra normal.png ou falha.png (desta pasta). A pagina http://localhost:8620 troca entre as duas.
# No Vigia, cadastre a camera do tipo "link" com o endereco http://localhost:8620/foto
param([int]$Porta = 8620)
$ErrorActionPreference = "Stop"
$fotos = @{}
foreach ($n in "normal", "falha") {
  $arq = Join-Path $PSScriptRoot "$n.png"
  if (-not (Test-Path -LiteralPath $arq)) { throw "Falta a foto $n.png nesta pasta." }
  $fotos[$n] = [IO.File]::ReadAllBytes($arq)
}
$atual = "normal"
$l = New-Object Net.HttpListener
$l.Prefixes.Add("http://localhost:$Porta/")
$l.Start()
Write-Host "Camera de teste ligada: http://localhost:$Porta  (feche esta janela para desligar)"
while ($true) {
  $c = $l.GetContext()
  try {
    $r = $c.Response
    $r.Headers.Add("Cache-Control", "no-store")
    if ($c.Request.HttpMethod -eq "POST") {
      if ($atual -eq "normal") { $atual = "falha" } else { $atual = "normal" }
      Write-Host "Agora a camera mostra: $atual"
      $r.Redirect("/"); $r.Close(); continue
    }
    if ($c.Request.Url.AbsolutePath -eq "/foto") { $r.ContentType = "image/png"; $b = $fotos[$atual] }
    else {
      $r.ContentType = "text/html; charset=utf-8"
      $b = [Text.Encoding]::ASCII.GetBytes("<!doctype html><title>C&acirc;mera de teste</title><body style='font:18px sans-serif;margin:24px'>" +
        "<h1>A c&acirc;mera mostra: $atual</h1><form method=post><button style='font-size:18px;padding:10px 20px'>Trocar a foto</button></form>" +
        "<p><img src=/foto style='max-width:640px;width:100%'></p>")
    }
    $r.ContentLength64 = $b.Length
    if ($c.Request.HttpMethod -ne "HEAD") { $r.OutputStream.Write($b, 0, $b.Length) }
    $r.Close()
  } catch { Write-Host "Pedido interrompido" }
}
