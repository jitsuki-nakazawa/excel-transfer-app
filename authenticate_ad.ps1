$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$entry = $null
$searcher = $null
$stage = 'initialize'
try {
    Add-Type -AssemblyName System.DirectoryServices
    $payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
    $id = [string]$payload.system_id
    $escaped = $id.Replace('\', '\5c').Replace('*', '\2a').Replace('(', '\28').Replace(')', '\29').Replace([string][char]0, '\00')
    $response = @{ status = 'invalid' }
    foreach ($base in $payload.search_bases) {
        $path = 'LDAP://' + $payload.host + '/' + $base
        $entry = New-Object System.DirectoryServices.DirectoryEntry(
            $path,
            ($id + '@' + $payload.domain),
            [string]$payload.password,
            [System.DirectoryServices.AuthenticationTypes]::FastBind
        )
        try {
            $stage = 'bind'
            $native = [System.DirectoryServices.DirectoryEntry].GetProperty('NativeObject').GetValue($entry, $null)
            $stage = 'search'
            $searcher = New-Object System.DirectoryServices.DirectorySearcher($entry)
            $searcher.Filter = '(sAMAccountName=' + $escaped + ')'
            [void]$searcher.PropertiesToLoad.Add('sAMAccountName')
            $searcher.ClientTimeout = [TimeSpan]::FromSeconds(10)
            $searcher.ServerTimeLimit = [TimeSpan]::FromSeconds(10)
            $searcher.ReferralChasing = [System.DirectoryServices.ReferralChasingOption]::None
            $found = $searcher.FindOne()
            if ($null -ne $found -and $found.Properties['samaccountname'].Count -eq 1) {
                $response = @{ status = 'success'; system_id = [string]$found.Properties['samaccountname'][0] }
                break
            }
        } finally {
            if ($null -ne $searcher) { $searcher.Dispose(); $searcher = $null }
            $entry.psbase.Dispose()
            $entry = $null
        }
    }
} catch {
    $exception = $_.Exception
    while ($null -ne $exception.InnerException) {
        $exception = $exception.InnerException
    }
    $code = $exception.HResult
    if ($code -eq -2147023570) {
        $response = @{ status = 'invalid' }
    } else {
        $response = @{ status = 'unavailable'; stage = $stage; hresult = $code }
    }
} finally {
    if ($null -ne $searcher) { $searcher.Dispose() }
    if ($null -ne $entry) { $entry.psbase.Dispose() }
}
$response | ConvertTo-Json -Compress
