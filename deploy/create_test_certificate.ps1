#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'

$ipAddress = '10.168.122.60'
$projectRoot = Split-Path -Parent $PSScriptRoot
$certificatePath = Join-Path $projectRoot 'data\excel-transfer-test.cer'
if (-not (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -eq $ipAddress })) {
    throw "This PC does not own $ipAddress. Confirm the server IP before creating a certificate."
}
if (Test-Path -LiteralPath $certificatePath) {
    throw "Certificate export already exists: $certificatePath. Verify the existing certificate before creating another one."
}

$certificate = New-SelfSignedCertificate `
    -Type Custom `
    -Subject "CN=$ipAddress" `
    -FriendlyName 'Excel Transfer LAN Test (90 days)' `
    -CertStoreLocation 'Cert:\LocalMachine\My' `
    -KeyAlgorithm RSA `
    -KeyLength 2048 `
    -HashAlgorithm SHA256 `
    -KeyUsage DigitalSignature, KeyEncipherment `
    -KeyExportPolicy NonExportable `
    -NotAfter (Get-Date).AddDays(90) `
    -TextExtension @(
        "2.5.29.17={text}IPAddress=$ipAddress",
        '2.5.29.37={text}1.3.6.1.5.5.7.3.1',
        '2.5.29.19={text}CA=false'
    )

New-Item -ItemType Directory -Path (Split-Path -Parent $certificatePath) -Force | Out-Null
Export-Certificate -Cert $certificate -FilePath $certificatePath -Type CERT | Out-Null
Write-Host "Public certificate: $certificatePath"
Write-Host "Thumbprint: $($certificate.Thumbprint)"
Write-Host "Expires: $($certificate.NotAfter.ToString('yyyy-MM-dd HH:mm:ss'))"
Write-Host 'Keep the private key on this server. Distribute only the .cer file via a trusted channel.'
Write-Host 'Next: configure the dedicated IIS HTTPS site as described in MIGRATION.md.'
