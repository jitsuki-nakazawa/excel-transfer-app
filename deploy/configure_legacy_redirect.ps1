#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
$siteName = 'Legacy-ExcelTransfer'
$binding = '10.168.122.60:5101:'
$physicalPath = Join-Path $PSScriptRoot 'iis\legacy'
Add-Type -Path "$env:windir\System32\inetsrv\Microsoft.Web.Administration.dll"
$manager = New-Object Microsoft.Web.Administration.ServerManager
try {
    if ($null -ne $manager.Sites[$siteName]) {
        throw "Site already exists: $siteName. No changes made. Verify its bindings and redirect in IIS."
    }
    if ($null -ne $manager.ApplicationPools[$siteName]) {
        throw "Application pool already exists: $siteName. No changes made."
    }
    foreach ($site in $manager.Sites) {
        foreach ($existing in $site.Bindings) {
            if ($existing.BindingInformation -match ':5101:') {
                throw "Port 5101 is already configured in IIS site: $($site.Name). No changes made."
            }
        }
    }
    $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop |
        Where-Object { $_.LocalPort -eq 5101 })
    if ($listeners.Count -gt 0) {
        throw "Port 5101 is in use (PID: $($listeners.OwningProcess -join ', ')). Stop the old Excel Transfer backend first. No changes made."
    }
    if (-not (Test-Path -LiteralPath (Join-Path $physicalPath 'web.config'))) {
        throw 'Legacy redirect web.config is missing.'
    }
    $backup = 'BeforeExcelTransferLegacy_' + (Get-Date -Format 'yyyyMMdd_HHmmss')
    & "$env:windir\System32\inetsrv\appcmd.exe" add backup $backup
    if ($LASTEXITCODE -ne 0) {
        throw 'IIS backup failed. No changes made.'
    }
    $pool = $manager.ApplicationPools.Add($siteName)
    $pool.ManagedRuntimeVersion = ''
    $site = $manager.Sites.Add($siteName, 'http', $binding, $physicalPath)
    $site.Applications['/'].ApplicationPoolName = $siteName
    $manager.CommitChanges()
    & icacls.exe $physicalPath /grant "IIS AppPool\${siteName}:(OI)(CI)(RX)"
    if ($LASTEXITCODE -ne 0) {
        throw "Site was created, but directory permission setup failed. Grant read/execute permission to IIS AppPool\$siteName on $physicalPath before testing."
    }
    Write-Host "Created redirect site: $siteName"
    Write-Host "Backup: $backup"
    Write-Host 'Read/execute permission granted to the dedicated IIS application pool on the redirect directory only.'
    Write-Host 'Old URL: http://10.168.122.60:5101/'
    Write-Host 'Expected: HTTP 302 to http://10.168.122.60/excel-transfer/'
} finally {
    $manager.Dispose()
}
