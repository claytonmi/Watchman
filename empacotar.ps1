# Gera Vigia-pronto\vigia\Vigia.exe (com tudo dentro da pasta: o PC do cliente nao precisa de Python),
# confere se ele abre (Vigia.exe --conferir) e gera Vigia-pronto\Vigia-<versao>.zip, o pacote que o Emissor3D baixa.
# Para testar com o Emissor3D sem baixar, copie a pasta Vigia-pronto\vigia para o lado do .exe (ex.: src\Win32\Release\vigia).
# Para publicar, no Emissor3D: instalador\publicar-vigia.ps1 -Zip <o zip> -Versao <versao>
$ErrorActionPreference = "Stop"
$py = "$env:USERPROFILE\.venvs\vigia\Scripts\python.exe"
$raiz = $PSScriptRoot
$destino = "$env:USERPROFILE\Vigia-pronto"  # fora do OneDrive: passa de 400 MB
$modelo = if ($env:VIGIA_MODELO) { $env:VIGIA_MODELO } else { "$raiz\modelos\obico.onnx" }
if (-not (Test-Path $modelo)) { throw "Falta o modelo: rode python -m nucleo.modelo" }
$tmp = Join-Path $env:TEMP "vigia-build"
$dlls = Get-ChildItem "$env:USERPROFILE\.venvs\vigia\*.dll" | Where-Object Name -match "^(msvcp140|vcruntime140|concrt140)" | ForEach-Object { "--add-binary"; "$($_.FullName);." }
& $py -m PyInstaller --noconfirm --log-level ERROR --onedir --noconsole --name Vigia --distpath $tmp\dist --workpath $tmp\work --specpath $tmp `
  --add-data "$PSScriptRoot\web;web" --add-data "$PSScriptRoot\LICENSE;." --paths $PSScriptRoot @dlls `
  --exclude-module ai_edge_litert --exclude-module tkinter --exclude-module PyInstaller "$PSScriptRoot\servidor.py"
if ($LASTEXITCODE -ne 0) { throw "O PyInstaller falhou." }
New-Item -ItemType Directory -Force $destino | Out-Null
robocopy "$tmp\dist\Vigia" "$destino\vigia" /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Nao consegui copiar para Vigia-pronto\vigia (o Vigia esta aberto?)." }
New-Item -ItemType Directory -Force "$destino\vigia\_internal\modelos" | Out-Null
Copy-Item $modelo "$destino\vigia\_internal\modelos\obico.onnx"

# O Vigia.exe roda sem janela: o resultado vem pelo codigo de saida e pelo vigia.log
$dadosTeste = Join-Path $tmp "conferir"
Remove-Item $dadosTeste -Recurse -Force -ErrorAction SilentlyContinue
$p = Start-Process "$destino\vigia\Vigia.exe" -ArgumentList "--conferir", "--dados", "`"$dadosTeste`"" -Wait -PassThru
if ($p.ExitCode -ne 0) {
  $log = Join-Path $dadosTeste "vigia.log"
  if (Test-Path $log) { Get-Content $log | Write-Host }
  throw "O Vigia empacotado nao abriu (--conferir saiu com $($p.ExitCode))."
}
Push-Location $raiz  # o python -m acha o nucleo a partir desta pasta
try { & $py -m nucleo.pacote "$destino\vigia" $destino } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { throw "Nao consegui gerar o zip do Vigia." }
exit 0
