#Requires -RunAsAdministrator
param(
    [string]$SiteName = 'Default Web Site'
)

$ErrorActionPreference = 'Stop'
Add-Type -Path "$env:windir\System32\inetsrv\Microsoft.Web.Administration.dll"
$manager = New-Object Microsoft.Web.Administration.ServerManager
try {
    if ($null -eq $manager.Sites[$SiteName]) {
        throw "IIS site not found: $SiteName"
    }
    $applicationConfig = $manager.GetApplicationHostConfiguration()
    $proxy = $applicationConfig.GetSection('system.webServer/proxy')
    if (-not [bool]$proxy.GetAttributeValue('enabled')) {
        throw 'ARR proxy is disabled. Enable proxy in IIS ARR Server Proxy Settings, then run this script again.'
    }
    $config = $manager.GetWebConfiguration($SiteName)
    $rules = $config.GetSection('system.webServer/rewrite/rules').GetCollection()
    [xml]$source = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'iis\shared-http-rules.xml') -Raw
    foreach ($definition in $source.rules.rule) {
        foreach ($existing in $rules) {
            if ($existing.GetAttributeValue('name') -eq $definition.name) {
                throw "Rule already exists: $($definition.name). No changes made."
            }
        }
    }
    $backup = 'BeforeExcelTransferHttp_' + (Get-Date -Format 'yyyyMMdd_HHmmss')
    & "$env:windir\System32\inetsrv\appcmd.exe" add backup $backup
    if ($LASTEXITCODE -ne 0) {
        throw 'IIS backup failed. No changes made.'
    }
    $siteRoot = [Environment]::ExpandEnvironmentVariables(
        $manager.Sites[$SiteName].Applications['/'].VirtualDirectories['/'].PhysicalPath
    )
    $webConfig = Join-Path $siteRoot 'web.config'
    if (Test-Path -LiteralPath $webConfig) {
        $backupDirectory = Join-Path (Split-Path -Parent $PSScriptRoot) "data\$backup"
        New-Item -ItemType Directory -Path $backupDirectory | Out-Null
        Copy-Item -LiteralPath $webConfig -Destination (Join-Path $backupDirectory 'web.config')
        Write-Host "Existing web.config backup: $backupDirectory"
    }
    $position = 0
    foreach ($definition in $source.rules.rule) {
        $rule = $rules.CreateElement('rule')
        $rule.SetAttributeValue('name', [string]$definition.name)
        $rule.SetAttributeValue('stopProcessing', $true)
        $rule.GetChildElement('match').SetAttributeValue('url', [string]$definition.match.url)
        $action = $rule.GetChildElement('action')
        $action.SetAttributeValue('type', [string]$definition.action.type)
        $action.SetAttributeValue('url', [string]$definition.action.url)
        $action.SetAttributeValue('appendQueryString', $true)
        if ($definition.action.redirectType) {
            $action.SetAttributeValue('redirectType', [string]$definition.action.redirectType)
        }
        $rules.AddAt($position, $rule)
        $position++
    }
    $manager.CommitChanges()
    Write-Host "Added Excel Transfer rules to: $SiteName"
    Write-Host "Backup: $backup"
    Write-Host 'Next: start run_iis_http_test.bat using your normal account.'
    Write-Host 'Test URL: http://10.168.122.60/excel-transfer/'
} finally {
    $manager.Dispose()
}
