# Checks whether an Anthropic API key works and has credit, with one tiny request.
# Copy the key first; the script reads it from the clipboard, because pasting into a hidden prompt is
# unreliable. The key is sent only to api.anthropic.com, never shown or saved.
# -Workspace is only needed for keys that belong to no workspace.
param([SecureString]$Key, [ValidatePattern('^wrkspc_[A-Za-z0-9]+$')][string]$Workspace)
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
if ($Key) { $plain = [Net.NetworkCredential]::new('', $Key).Password.Trim() }
else {
    # Hidden, so that a key pasted here by habit never appears on the screen.
    $typed = Read-Host 'Copy your Anthropic API key, then just press Enter (do not paste it)' -AsSecureString
    $plain = [Net.NetworkCredential]::new('', $typed).Password.Trim()
    if ($plain -notmatch '^sk-ant-') { $plain = "$(Get-Clipboard -Raw)".Trim() }
}
# Anything else on the clipboard is private and must not be sent.
if ($plain -notmatch '^sk-ant-[A-Za-z0-9_-]{10,}$') {
    'NO KEY FOUND: an Anthropic key starts with "sk-ant-". Nothing was sent. Copy the key and run this again.'
    exit 1
}
$headers = @{ 'x-api-key' = $plain; 'anthropic-version' = '2023-06-01' }
if ($Workspace) { $headers['anthropic-workspace-id'] = $Workspace }
$body = @{
    model = 'claude-haiku-5-5'; max_tokens = 200
    output_config = @{ effort = 'low' }
    messages = @(@{ role = 'user'; content = 'Reply with the word OK.' })
} | ConvertTo-Json -Depth 5
try {
    $reply = Invoke-RestMethod 'https://api.anthropic.com/v1/messages' -Method Post -Body $body -TimeoutSec 60 `
        -ContentType 'application/json' -Headers $headers
    "WORKS: the key is valid and can be used. ($($reply.usage.input_tokens) tokens in, $($reply.usage.output_tokens) out)"
    exit 0
}
catch {
    $message = $_.Exception.Message
    $code = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode }
    if ($_.ErrorDetails.Message) {
        try { $message = ($_.ErrorDetails.Message | ConvertFrom-Json).error.message } catch { }
    }
    if ($message -match 'credit|billing') { 'NO CREDIT: the key is valid, but the account has no API credit to spend.' }
    elseif ($message -match 'not scoped to a workspace') {
        'WRONG KEY TYPE: the key is recognised, but it belongs to no workspace. Run this again with -Workspace wrkspc_..., or create a key in a workspace.'
    }
    elseif ($code -eq 401) { 'INVALID KEY: it is wrong, incomplete, disabled or deleted.' }
    elseif ($code -eq 429) { 'LIMIT REACHED: the key is valid, but a rate or spending limit applies.' }
    elseif (-not $code) { 'NO CONNECTION: Anthropic could not be reached.' }
    else { 'NOT WORKING: see the message below.' }
    "Anthropic said ($code): $message"
    exit 1
}
finally { $plain = $null; $headers = $null }
