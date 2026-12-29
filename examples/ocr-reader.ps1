# Local profile only. Set up the alias ocr-readonly in your own OpenSSH config.
function Invoke-OcrSsh {
    param([Parameter(Mandatory)][string]$Script)
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Script))
    & ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15 ocr-readonly "echo $encoded | base64 -d | bash -s"
    Write-Output "REMOTE_EXIT=$LASTEXITCODE"
}
