<#
Callback installer for Windows (PowerShell 5.1 or newer).

  In this folder:   powershell -ExecutionPolicy Bypass -File install.ps1
  From nothing:     irm https://raw.githubusercontent.com/mdialden/callback/main/install.ps1 | iex

It needs no administrator password, no git, no Python and no Node. Everything goes into one folder:
  <callback folder>\.engine        a private Python, the job scraper, and a browser if you have none
  <callback folder>\.engine\bin    the "callback" command, added to your own PATH (not the whole computer's)
Safe to run twice: finished parts are kept, and a stopped install carries on. "callback uninstall" takes it out.

Settings for testing: CALLBACK_HOME, CALLBACK_ARCHIVE_URL. This file is plain ASCII on purpose (PowerShell 5.1).
#>
param([switch]$NoGuide, [string]$Dir = "")

function Install-Callback {
  param([bool]$Guide, [string]$Want, [string]$ScriptDir)
  $ErrorActionPreference = "Stop"
  $ProgressPreference = "SilentlyContinue"   # the progress bar makes downloads many times slower in 5.1
  [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

  $UvVersion = "0.13.1"
  $UvSha = "3b2661a463a5baea7f5076ea2b25ab71d77f36a6c0d809e5350651792f80a672"
  # Windows on ARM runs the Intel build too, and the job scraper's parts are all published for it.
  $UvName = "uv-x86_64-pc-windows-msvc"
  $PyVersion = "cpython-3.12-windows-x86_64-none"
  $Repo = "mdialden/callback"
  $script:Log = $null

  function Note([string]$t) { if ($script:Log) { Add-Content -LiteralPath $script:Log -Value ("{0} {1}" -f (Get-Date -Format s), $t) -Encoding UTF8 } }
  function Say([string]$t) { Write-Host $t; Note $t }
  function Stop-Install([string]$what, [string]$todo = "Run the same line again.") {
    throw ("CALLBACK|{0}|{1}" -f $what, $todo)
  }
  function Get-Reason([string]$what) {
    $last = ""
    if ($script:Log -and (Test-Path -LiteralPath $script:Log)) { $last = (Get-Content -LiteralPath $script:Log -Tail 40) -join "`n" }
    if ($last -match "no space left|not enough space|disk is full") { Stop-Install "$what The disk is full." "Free about 2 GB, then run the same line again." }
    if ($last -match "dns error|timed? ?out|could not be resolved|unable to connect|connection (was )?(refused|reset|closed)|failed to (connect|download|fetch)") {
      Stop-Install "$what The internet connection did not hold." "Check your connection (work and school networks sometimes block downloads), then run the same line again." }
    if ($last -match "certificate") { Stop-Install "$what This network checks secure downloads in its own way." "Try from home internet or a phone hotspot, then run the same line again." }
    if ($last -match "access (is|to the path .* is) denied|os error 5|blocked by your administrator|virus") {
      Stop-Install "$what Windows or an antivirus program blocked a file." "Close other programs using the Callback folder, then run the same line again." }
    Stop-Install $what "Run the same line again. If it stops at the same place, open an issue with the log file below."
  }
  # Run a program quietly, into the log, up to three times. Returns $true when it worked.
  function Invoke-Quiet([string]$exe, [string[]]$list) {
    for ($n = 1; $n -le 3; $n++) {
      Note ("run ({0}): {1} {2}" -f $n, $exe, ($list -join " "))
      $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"   # 5.1 turns stderr lines into errors
      & $exe @list 2>&1 | ForEach-Object { Note ([string]$_) }
      $code = $LASTEXITCODE
      $ErrorActionPreference = $old
      if ($code -eq 0) { return $true }
      $env:UV_SYSTEM_CERTS = "1"
      Start-Sleep -Seconds 2
    }
    return $false
  }
  function Get-File([string]$url, [string]$to) {
    for ($n = 1; $n -le 3; $n++) {
      try { Note "download $url"; Invoke-WebRequest -Uri $url -OutFile $to -UseBasicParsing; return $true }
      catch { Note ("download failed: " + $_.Exception.Message); Start-Sleep -Seconds 2 }
    }
    return $false
  }

  # Not Expand-Archive: Windows PowerShell started from PowerShell 7 inherits its module path and loads a version that fails here.
  function Expand-Zip([string]$zip, [string]$to) {
    if (Test-Path -LiteralPath $to) { Remove-Item -LiteralPath $to -Recurse -Force }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $to)
  }

  if (-not [Environment]::Is64BitOperatingSystem) { Stop-Install "this is a 32-bit Windows, which is not supported." "Use a 64-bit computer." }

  # ---- where
  $fetch = $true; $mode = "download"
  if ($ScriptDir -and (Test-Path -LiteralPath (Join-Path $ScriptDir "callback\__init__.py"))) {
    $root = $ScriptDir; $fetch = $false; $mode = "checkout"
    if (Test-Path -LiteralPath (Join-Path $root ".engine\source-files.txt")) { $mode = "download" }
  } else {
    $root = $Want
    if (-not $root) { $root = $env:CALLBACK_HOME }
    if (-not $root) { $root = Join-Path $env:USERPROFILE "callback" }
    if (-not (Test-Path -LiteralPath $root)) { New-Item -ItemType Directory -Path $root -Force | Out-Null }
    $root = (Resolve-Path -LiteralPath $root).ProviderPath
    $isGit = (Test-Path -LiteralPath (Join-Path $root ".git")) -and (Test-Path -LiteralPath (Join-Path $root "callback\__init__.py"))
    $known = (Test-Path -LiteralPath (Join-Path $root ".engine")) -or (Test-Path -LiteralPath (Join-Path $root "me"))
    if ($isGit) { $mode = "checkout"; $fetch = $false }   # the person's own copy: use it, never write over it
    elseif (-not $known -and (Get-ChildItem -LiteralPath $root -Force | Select-Object -First 1)) {
      Stop-Install "the folder $root already has other files in it." "Pick another place: set `$env:CALLBACK_HOME to a new folder, then run it again." }
  }
  $engine = Join-Path $root ".engine"; $tmp = Join-Path $engine "tmp"
  New-Item -ItemType Directory -Path $tmp -Force | Out-Null
  $script:Log = Join-Path $engine "install.log"
  Note ("==== install, {0}, Windows {1}, {2}" -f $mode, [Environment]::OSVersion.Version, $env:PROCESSOR_ARCHITECTURE)

  # ---- one install at a time (Windows drops the lock by itself if this window is closed)
  $lock = $null
  try { $lock = [IO.File]::Open((Join-Path $tmp "lock"), "OpenOrCreate", "ReadWrite", "None") }
  catch { Stop-Install "another Callback install is already running here." "Give it a minute, then run: callback next" }

  try {
    $venvPy = Join-Path $engine "venv\Scripts\python.exe"
    $drive = Get-PSDrive -Name $root.Substring(0, 1) -ErrorAction SilentlyContinue
    if ($drive -and $drive.Free -and $drive.Free -lt 1.5GB -and -not (Test-Path -LiteralPath $venvPy)) {
      Stop-Install "there is not enough free space on this disk." "Free about 2 GB, then run it again." }

    $env:UV_PYTHON_INSTALL_DIR = Join-Path $engine "python"; $env:UV_CACHE_DIR = Join-Path $engine "cache"
    $env:UV_PYTHON_PREFERENCE = "only-managed"; $env:UV_NO_CONFIG = "1"; $env:UV_PYTHON_INSTALL_BIN = "0"
    $env:UV_PYTHON_INSTALL_REGISTRY = "0"; $env:UV_HTTP_TIMEOUT = "120"; $env:UV_LINK_MODE = "copy"
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $engine "browsers"; $env:PYTHONUTF8 = "1"
    foreach ($v in "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "CONDA_PREFIX") { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }

    Say "Installing Callback in $root"
    Say "This takes one to three minutes. No administrator password is needed."
    Say ""

    # ---- 1 Callback itself; me\ is never touched
    if ($fetch) {
      Say "1 of 5  Getting Callback"
      $url = $env:CALLBACK_ARCHIVE_URL
      if (-not $url) { $url = "https://github.com/$Repo/archive/refs/heads/main.zip" }
      $zip = Join-Path $tmp "src.zip"; $src = Join-Path $tmp "src"
      if (-not (Get-File $url $zip)) { Get-Reason "Callback could not be downloaded." }
      if (Test-Path -LiteralPath $src) { Remove-Item -LiteralPath $src -Recurse -Force }
      try { Expand-Zip $zip $src } catch { Note $_.Exception.Message; Get-Reason "The download was damaged." }
      $top = Get-ChildItem -LiteralPath $src -Directory | Select-Object -First 1
      if (-not $top -or -not (Test-Path -LiteralPath (Join-Path $top.FullName "scripts\cb.cmd"))) { Stop-Install "the download does not look like Callback." }
      if (Test-Path -LiteralPath (Join-Path $top.FullName "me")) { Stop-Install "the download holds a me folder, which it never should." }
      $files = @(Get-ChildItem -LiteralPath $top.FullName -Recurse -File -Force | ForEach-Object { $_.FullName.Substring($top.FullName.Length + 1).Replace("\", "/") })
      $listFile = Join-Path $engine "source-files.txt"
      if (Test-Path -LiteralPath $listFile) {   # drop files that a newer version no longer has
        foreach ($f in Get-Content -LiteralPath $listFile) {
          if (-not $f -or $f -match "^(/|me/|\.engine/)" -or $f.Contains("..") -or $files -contains $f) { continue }
          $gone = Join-Path $root $f
          if (Test-Path -LiteralPath $gone -PathType Leaf) { Remove-Item -LiteralPath $gone -Force }
        }
      }
      Copy-Item -Path (Join-Path $top.FullName "*") -Destination $root -Recurse -Force
      [IO.File]::WriteAllLines($listFile, [string[]]$files)
      Remove-Item -LiteralPath $src -Recurse -Force; Remove-Item -LiteralPath $zip -Force
    } else { Say "1 of 5  Callback is already here" }
    Set-Location -LiteralPath $root

    # ---- 2 a private Python
    Say "2 of 5  Getting a private copy of Python"
    $uv = Join-Path $engine "uv\uv.exe"
    $have = ""
    if (Test-Path -LiteralPath $uv) { try { $have = [string](& $uv --version) } catch { $have = "" } }
    if (-not $have.StartsWith("uv $UvVersion")) {
      $zip = Join-Path $tmp "uv.zip"
      if (-not (Get-File "https://github.com/astral-sh/uv/releases/download/$UvVersion/$UvName.zip" $zip)) { Get-Reason "The setup tool (uv) could not be downloaded." }
      $sha = [Security.Cryptography.SHA256]::Create(); $stream = [IO.File]::OpenRead($zip)
      try { $got = -join ($sha.ComputeHash($stream) | ForEach-Object { $_.ToString("x2") }) } finally { $stream.Close() }
      if ($got -ne $UvSha) {
        Remove-Item -LiteralPath $zip -Force
        Stop-Install "a download did not match its checksum, so it was thrown away." "Run the same line again, from another network if it repeats." }
      Expand-Zip $zip (Join-Path $engine "uv")
      Remove-Item -LiteralPath $zip -Force
    }
    if (-not (Invoke-Quiet $uv @("python", "install", "--no-progress", $PyVersion))) { Get-Reason "The private Python could not be installed." }
    $madeInFile = Join-Path $engine "venv\.made-in"; $madeIn = ""
    if (Test-Path -LiteralPath $madeInFile) { $madeIn = [IO.File]::ReadAllText($madeInFile) }
    $works = $false
    if (Test-Path -LiteralPath $venvPy) { try { & $venvPy -c "import sys" 2>$null; $works = ($LASTEXITCODE -eq 0) } catch { $works = $false } }
    if ($madeIn -ne $root -or -not $works) {
      if (-not (Invoke-Quiet $uv @("venv", "--clear", "--python", $PyVersion, (Join-Path $engine "venv")))) { Get-Reason "The private environment could not be made." }
      [IO.File]::WriteAllText($madeInFile, $root)
    }

    # ---- 3 the job scraper
    Say "3 of 5  Getting the job scraper"
    if (-not (Invoke-Quiet $uv @("pip", "sync", "--no-progress", "--python", $venvPy, "--require-hashes", "--only-binary", ":all:", (Join-Path $root "scripts\requirements.lock")))) {
      Get-Reason "The job scraper could not be installed." }

    # ---- 4 a browser (every normal Windows has Edge already)
    Say "4 of 5  Checking for a browser"
    $found = [string](& $venvPy -m callback.install browser)
    if (-not $found) {
      Say "        No Chrome or Edge here, so a private copy of Chromium is added."
      if (-not (Invoke-Quiet $venvPy @("-m", "playwright", "install", "--no-shell", "chromium"))) {
        Say "        Note: the browser could not be added. Job search works without it. `"callback repair`" tries again." }
    }

    # ---- 5 the command: callback.cmd for Windows, and a plain "callback" for Git Bash, which AI tools often use
    Say "5 of 5  Adding the callback command and your private folder"
    $bin = Join-Path $engine "bin"; New-Item -ItemType Directory -Path $bin -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $bin "callback.cmd"), "@echo off`r`nrem Callback launcher (made by install.ps1)`r`ncall `"%~dp0..\..\scripts\cb.cmd`" %*`r`nexit /b %ERRORLEVEL%`r`n")
    [IO.File]::WriteAllText((Join-Path $bin "callback"), "#!/bin/sh`n# Callback launcher (made by install.ps1)`nexec sh `"`$(dirname -- `"`$0`")/../../scripts/cb`" `"`$@`"`n")
    $newWindow = $false
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment", $true)
    try {
      $raw = [string]$key.GetValue("Path", "", [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
      $oldBin = ""; if ($madeIn -and $madeIn -ne $root) { $oldBin = Join-Path $madeIn ".engine\bin" }
      $parts = @($raw.Split(";") | Where-Object { $_ -and $_.TrimEnd("\") -ne $bin -and $_.TrimEnd("\") -ne $oldBin })
      $want = (@($bin) + $parts) -join ";"
      if ($raw -ne $want -and -not ($raw.Split(";") -contains $bin -and -not $oldBin)) {
        $key.SetValue("Path", $want, [Microsoft.Win32.RegistryValueKind]::ExpandString)
        [Environment]::SetEnvironmentVariable("CALLBACK_PATH_PING", "1", "User")   # tells open programs that PATH changed
        [Environment]::SetEnvironmentVariable("CALLBACK_PATH_PING", $null, "User")
        $newWindow = $true
      }
    } finally { $key.Close() }
    $env:Path = "$bin;$env:Path"

    if (-not (Invoke-Quiet $venvPy @("-m", "callback.install", "record", "--mode", $mode, "--shim", (Join-Path $bin "callback.cmd"), "--profile", "user-path"))) {
      Get-Reason "The install could not be finished." }
    Say ""
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & $venvPy -m callback.install verify | ForEach-Object { Write-Host $_; Note $_ }
    $verified = ($LASTEXITCODE -eq 0); $ErrorActionPreference = $old
    if (-not $verified) { Stop-Install "one part did not pass its check (see above)." "Run: scripts\cb repair" }
    Remove-Item -LiteralPath $env:UV_CACHE_DIR -Recurse -Force -ErrorAction SilentlyContinue   # downloads that are no longer needed
    Note "install finished"
  } finally { if ($lock) { $lock.Close() } }

  if ($newWindow) { Say "In a new window you can type: callback" }
  $canAsk = $Guide -and -not $env:CI -and [Environment]::UserInteractive -and -not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected
  Say ""
  if ($canAsk) { & $venvPy -m callback next --guide }
  else { Say "Next: callback next   (in this window, or: scripts\cb next)" }
}

$cbFailed = $false
try { Install-Callback -Guide (-not $NoGuide) -Want $Dir -ScriptDir $PSScriptRoot }
catch {
  $cbFailed = $true
  $m = [string]$_.Exception.Message
  Write-Host ""
  if ($m.StartsWith("CALLBACK|")) {
    $p = $m.Split("|")
    Write-Host "The install stopped: $($p[1])"
    Write-Host "What to do: $($p[2])"
  } else {
    Write-Host "The install stopped: $m"
    Write-Host "What to do: Run the same line again."
  }
  Write-Host "Nothing is broken. Running it again carries on from here."
  if ($script:Log) { Write-Host "Details are in: $script:Log" }
}
if ($cbFailed -and $PSCommandPath) { exit 1 }   # never close the window of someone who pasted the one-line form
