# The same as mcp-wait.sh, for Windows: Callback's MCP server before Callback is installed. Started by scripts\cb.cmd mcp.
$root = Split-Path -Parent $PSScriptRoot
$lists = Join-Path $PSScriptRoot 'mcp'
$utf8 = New-Object Text.UTF8Encoding $false
$in = New-Object IO.StreamReader ([Console]::OpenStandardInput()), $utf8
$out = New-Object IO.StreamWriter ([Console]::OpenStandardOutput()), $utf8
$out.NewLine = "`n"; $out.AutoFlush = $true
$py = Join-Path $root '.engine\venv\Scripts\python.exe'
function Body($name) { [IO.File]::ReadAllText((Join-Path $lists $name), $utf8).Trim() }
while ($null -ne ($line = $in.ReadLine())) {
  if ((Test-Path (Join-Path $root '.engine\install.json')) -and (Test-Path $py)) {
    $i = New-Object Diagnostics.ProcessStartInfo $py, '-m callback mcp'
    $i.WorkingDirectory = $root; $i.UseShellExecute = $false; $i.RedirectStandardInput = $true
    $i.EnvironmentVariables['PYTHONUTF8'] = '1'
    $i.EnvironmentVariables['PLAYWRIGHT_BROWSERS_PATH'] = Join-Path $root '.engine\browsers'
    $p = [Diagnostics.Process]::Start($i)
    $to = New-Object IO.StreamWriter $p.StandardInput.BaseStream, $utf8
    $to.NewLine = "`n"; $to.AutoFlush = $true
    do { $to.WriteLine($line) } while ($null -ne ($line = $in.ReadLine()))
    $to.Close(); $p.WaitForExit(); exit $p.ExitCode
  }
  if (-not $line.Trim()) { continue }
  try { $m = $line | ConvertFrom-Json } catch { continue }
  if ($null -eq $m.id) { continue }
  $id = ConvertTo-Json $m.id -Compress
  $form = if ($line.Contains('"io.modelcontextprotocol/protocolVersion"')) { 'new' } else { 'old' }
  $key = 'result'
  switch ($m.method) {
    'initialize' {
      $v = [string]$m.params.protocolVersion
      if (@('2024-11-05', '2025-03-26', '2025-06-18') -notcontains $v) { $v = '2025-11-25' }
      $b = (Body 'initialize.json').Replace('@VERSION@', $v)
    }
    'server/discover' { $b = Body 'discover.json' }
    'tools/list' { $b = Body "tools-$form.json" }
    'tools/call' { $b = (Body "call-$form.json").Replace('@INSTALLER@', 'powershell -ExecutionPolicy Bypass -File install.ps1') }
    'ping' { $b = '{}' }
    default { $key = 'error'; $b = '{"code":-32601,"message":"Method not found"}' }
  }
  $out.WriteLine('{"jsonrpc":"2.0","id":' + $id + ',"' + $key + '":' + $b + '}')
}
