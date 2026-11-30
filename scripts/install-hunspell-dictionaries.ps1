[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$DictionaryRoot = Join-Path $ProjectRoot "backend\engine\table_extraction\dictionaries"
$UpstreamCommit = "79195b017e6d70151337856c59e7d13d311d6630"
$RawBase = "https://raw.githubusercontent.com/LibreOffice/dictionaries/$UpstreamCommit"

if (-not (Test-Path (Join-Path $ProjectRoot "backend\requirements.txt"))) {
    throw "Jalankan script dari dalam project DocuFlow: backend/requirements.txt tidak ditemukan."
}

# Windows PowerShell 5.1 compatibility: use TLS 1.2 for upstream HTTPS.
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
} catch {
    # PowerShell 7 may already use modern TLS defaults.
}

function Get-GitBlobSha1 {
    param([Parameter(Mandatory = $true)][string]$Path)

    $Bytes = [System.IO.File]::ReadAllBytes($Path)
    $Header = [System.Text.Encoding]::ASCII.GetBytes("blob $($Bytes.Length)`0")
    $Stream = New-Object System.IO.MemoryStream
    $Hasher = [System.Security.Cryptography.SHA1]::Create()
    try {
        $Stream.Write($Header, 0, $Header.Length)
        $Stream.Write($Bytes, 0, $Bytes.Length)
        $HashBytes = $Hasher.ComputeHash($Stream.ToArray())
        return (($HashBytes | ForEach-Object { $_.ToString("x2") }) -join "")
    }
    finally {
        $Hasher.Dispose()
        $Stream.Dispose()
    }
}

$Files = @(
    @{ Source = "id/id_ID.aff"; Destination = "id/id_ID.aff"; GitBlobSha1 = "6b1b68cdc83246434c2c87358dbd56470c26b17a" },
    @{ Source = "id/id_ID.dic"; Destination = "id/id_ID.dic"; GitBlobSha1 = "b7dbe8e70d11262536d56d710a9072b6e186084a" },
    @{ Source = "id/LICENSE-dict"; Destination = "id/LICENSE-dict"; GitBlobSha1 = "341c30bda4457610db4829294e5d7e526d4c835b" },
    @{ Source = "id/README-dict.adoc"; Destination = "id/README-dict.adoc"; GitBlobSha1 = "e619633d9f439495cd39488282e45a2c2880e210" },
    @{ Source = "en/en_US.aff"; Destination = "en/en_US.aff"; GitBlobSha1 = "290acfe87caf0f7ef44cf04dba4cd3b3cf2dbc58" },
    @{ Source = "en/en_US.dic"; Destination = "en/en_US.dic"; GitBlobSha1 = "b41fd203e6daf76934db99dec6572a230516368a" },
    @{ Source = "en/en_GB.aff"; Destination = "en/en_GB.aff"; GitBlobSha1 = "9a084c73a41341c96ca25cb35d35aba8542d56f2" },
    @{ Source = "en/en_GB.dic"; Destination = "en/en_GB.dic"; GitBlobSha1 = "3237865eb11f85c34a650f18757c9c54f3d98bd3" },
    @{ Source = "en/license.txt"; Destination = "en/license.txt"; GitBlobSha1 = "e37680cf1385db400bff88ac103d30e876a5103e" },
    @{ Source = "en/README.txt"; Destination = "en/README.txt"; GitBlobSha1 = "16ef20b51bac8b73e625836ec71ee90a717409cb" },
    @{ Source = "en/README_en_US.txt"; Destination = "en/README_en_US.txt"; GitBlobSha1 = "4585c30cedd1d06508b0a0b488ddbf27c3094cdd" },
    @{ Source = "en/README_en_GB.txt"; Destination = "en/README_en_GB.txt"; GitBlobSha1 = "505bc27b56627ede5febbeb38d9ee2ede892d0ec" },
    @{ Source = "en/package-description.txt"; Destination = "en/package-description.txt"; GitBlobSha1 = "d178665cbe788d1b9e7d1056eda93493efa80e36" }
)

New-Item -ItemType Directory -Path $DictionaryRoot -Force | Out-Null
$Installed = 0
$AlreadyValid = 0

foreach ($Entry in $Files) {
    $Destination = Join-Path $DictionaryRoot ($Entry.Destination -replace '/', '\')
    $DestinationFolder = Split-Path -Parent $Destination
    New-Item -ItemType Directory -Path $DestinationFolder -Force | Out-Null

    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        $ExistingHash = Get-GitBlobSha1 -Path $Destination
        if ($ExistingHash -eq $Entry.GitBlobSha1) {
            $AlreadyValid++
            continue
        }
    }

    $Partial = "$Destination.download"
    if (Test-Path -LiteralPath $Partial) {
        Remove-Item -LiteralPath $Partial -Force
    }

    $Uri = "$RawBase/$($Entry.Source)"
    try {
        Invoke-WebRequest -Uri $Uri -OutFile $Partial -UseBasicParsing
        $ActualHash = Get-GitBlobSha1 -Path $Partial
        if ($ActualHash -ne $Entry.GitBlobSha1) {
            throw "Upstream content verification failed for $($Entry.Source). Expected $($Entry.GitBlobSha1), got $ActualHash."
        }
        Move-Item -LiteralPath $Partial -Destination $Destination -Force
        $Installed++
        Write-Host "Verified: $($Entry.Destination)" -ForegroundColor Green
    }
    catch {
        if (Test-Path -LiteralPath $Partial) {
            Remove-Item -LiteralPath $Partial -Force
        }
        throw "Gagal memasang $($Entry.Source): $($_.Exception.Message)"
    }
}

$RequiredPairs = @(
    (Join-Path $DictionaryRoot "id\id_ID.aff"),
    (Join-Path $DictionaryRoot "id\id_ID.dic"),
    (Join-Path $DictionaryRoot "en\en_US.aff"),
    (Join-Path $DictionaryRoot "en\en_US.dic"),
    (Join-Path $DictionaryRoot "en\en_GB.aff"),
    (Join-Path $DictionaryRoot "en\en_GB.dic")
)
$Missing = @($RequiredPairs | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Leaf) })
if ($Missing.Count -gt 0) {
    throw "Instalasi dictionary belum lengkap: $($Missing -join ', ')"
}

Write-Host "`nHunspell dictionary payloads siap." -ForegroundColor Green
Write-Host "File baru/terunduh : $Installed"
Write-Host "File sudah valid   : $AlreadyValid"
Write-Host "Bahasa             : Indonesia, English (US), English (UK)"
Write-Host "Sumber             : LibreOffice/dictionaries @ $UpstreamCommit"
Write-Host "Verifikasi         : Git blob SHA-1 per file berhasil"
Write-Host "Runtime            : bisa digunakan offline setelah dependency Spylls dipasang"
