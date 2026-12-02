[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
Push-Location -LiteralPath $projectRoot
try {
    $serverOs = & docker version --format '{{.Server.Os}}'
    if ($LASTEXITCODE -ne 0) { throw 'Inicie o Docker Desktop e aguarde o engine ficar pronto.' }
    if ($serverOs -ne 'linux') { throw 'Selecione Linux containers no Docker Desktop.' }

    $images = @(
        @{ Tag = 'aps-migrate:app03-v1'; Dockerfile = 'api-alagamento-inundacao/Dockerfile'; Target = 'migrate' },
        @{ Tag = 'aps-alagamento:app03-v1'; Dockerfile = 'api-alagamento-inundacao/Dockerfile'; Target = 'runtime' },
        @{ Tag = 'aps-qualidade-ar:app03-v1'; Dockerfile = 'api-qualidade-do-ar/Dockerfile'; Target = 'runtime' },
        @{ Tag = 'aps-transito:app03-v1'; Dockerfile = 'api-transito-e-transporte/Dockerfile'; Target = 'runtime' },
        @{ Tag = 'aps-worker:app03-v1'; Dockerfile = 'api-alagamento-inundacao/Dockerfile'; Target = 'worker' },
        @{ Tag = 'aps-cliente:app05-v1'; Dockerfile = 'cliente-web/Dockerfile'; Target = 'runtime' }
    )
    foreach ($image in $images) {
        & docker build --file $image.Dockerfile --target $image.Target --tag $image.Tag .
        if ($LASTEXITCODE -ne 0) { throw "Falha ao construir $($image.Tag)." }
    }
    Write-Output 'Imagens das APIs/worker app03-v1 e cliente app05-v1 construidas. Provisionamento, migrations e transferencia dos dados devem seguir docs/isolamento-dados.md.'
} finally {
    Pop-Location
}
