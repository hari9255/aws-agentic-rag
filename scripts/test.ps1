# Live test of the three APIs. You type the tokens here; they are hidden and never printed.
param([string]$Api = "https://823uyoosyf.execute-api.ap-south-1.amazonaws.com")

function Read-Token($label) {
    $secure = Read-Host $label -AsSecureString
    return (New-Object System.Net.NetworkCredential("", $secure)).Password.Trim()
}

function Invoke-Step($title, $request) {
    Write-Host "`n== $title"
    foreach ($attempt in 1..3) {
        try {
            $reply = Invoke-RestMethod @request -UseBasicParsing
            Write-Host ($reply | ConvertTo-Json -Depth 5)
            return
        } catch {
            $code = [int]$_.Exception.Response.StatusCode
            Write-Host "HTTP $code $($_.ErrorDetails.Message)"
            if ($code -ne 503 -and $code -ne 504) { return }
            Write-Host "Database or function still starting, retrying in 20 seconds..."
            Start-Sleep 20
        }
    }
}

$apiToken = Read-Token "Client token (api token)"
$adminToken = Read-Token "Admin token"

$handbook = Join-Path $PSScriptRoot "..\sample_docs\company_handbook.md"
Invoke-Step "Upload the sample handbook" @{
    Method = "Post"; Uri = "$Api/documents?filename=company_handbook.md&category=hr"
    Headers = @{ "x-admin-token" = $adminToken }
    ContentType = "application/octet-stream"; InFile = $handbook
}
Start-Sleep 15
Invoke-Step "List documents" @{
    Uri = "$Api/documents"; Headers = @{ "x-admin-token" = $adminToken }
}
Invoke-Step "Ask a question" @{
    Method = "Post"; Uri = "$Api/chat"; Headers = @{ "x-api-token" = $apiToken }
    ContentType = "application/json"; Body = '{"message":"How many remote days are allowed?"}'
}
Write-Host "`nTEST FINISHED"
