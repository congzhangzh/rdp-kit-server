# rdp-kit-server on a Windows CI runner (thrown away afterwards; never on a machine of yours):
#
#   test/windows.ps1 -Wheels <folder with this platform's wheel> -ClientDir <the kit's client> -Out <folder>
#                    [-OldWheels <the released rdp-kit-server's wheel, for the safe update's rollback checks>]
#
# The wheel into a venv, as uvx would take it; then install -> doctor all green -> logins and a
# session of the kit's own client (a local Windows user made for the test, as the kit's
# test/windows-host.ps1 does) -> install again (the update) -> uninstall -> doctor says "not
# installed" -> nothing left behind: services, folders, the Ctrl+Alt+Del policy, firewall rules,
# listening ports, processes. The runner's shell is already elevated, so install runs without
# the UAC prompt here. It fails when a check fails.
param([string]$Wheels, [string]$ClientDir, [string]$Out, [string]$OldWheels = "")
$ErrorActionPreference = "Continue"
$env:PYTHONUTF8 = "1"
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path
$fails = 0
function Check([string]$Name, [bool]$Ok, [string]$Detail = "") {
    $line = "$(if ($Ok) { 'PASS' } else { 'FAIL' })  $Name$(if ($Detail) { "  ($Detail)" })"
    $line | Tee-Object -FilePath "$Out\checks.txt" -Append
    if (-not $Ok) { $script:fails++ }
}
function Listening([int]$Port) {
    [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}
function Snapshot {
    $sys = "$env:WINDIR\System32\config\systemprofile"
    & {
        Get-Service | ForEach-Object { "service $($_.Name)" }
        foreach ($d in "$env:ProgramFiles\rdp-kit-server", "$env:ProgramData\rdp-kit-server", "$sys\AppData\Roaming\FreeRDP",
                       "$sys\AppData\Local\FreeRDP", "$sys\.config\freerdp") {
            if (Test-Path $d) { "path $d"; Get-ChildItem -Recurse -Force $d | ForEach-Object { "path $($_.FullName)" } }
        }
        $sas = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System" -Name SoftwareSASGeneration -ErrorAction SilentlyContinue
        "SoftwareSASGeneration $(if ($sas) { $sas.SoftwareSASGeneration } else { 'unset' })"
        Get-NetFirewallRule -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -match 'rdp|freerdp|shadow' } |
            ForEach-Object { "firewall $($_.DisplayName)" }
        Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -in 3388, 3389, 13388 } |
            ForEach-Object { "listen $($_.LocalAddress):$($_.LocalPort)" }
        Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'freerdp' } | ForEach-Object { "process $($_.Name)" }
        Get-LocalUser | ForEach-Object { "user $($_.Name)" }
    } | Sort-Object -Unique
}

# the wheel, as uvx takes it: a venv of its own, this platform's wheel, no index
uv venv "$Out\venv" 2>&1 | Out-File "$Out\pip.log"
uv pip install --python "$Out\venv" --no-index --find-links $Wheels rdp-kit-server 2>&1 | Out-File -Append "$Out\pip.log"
$tool = "$Out\venv\Scripts\rdp-kit-server.exe"
$bundled = Get-ChildItem "$Out\venv\Lib\site-packages\rdp_kit_server\server\freerdp-shadow-service.exe" -ErrorAction SilentlyContinue
Check "the wheel installs, with the server inside" ([bool]$bundled) (Get-Content "$Out\pip.log" -Tail 1)

# a local user for the logins (net user asks Y/N for a password over 14 characters)
$user = "kit"
$pass = "Shadow-7" + -join ((1..12) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
New-LocalUser -Name $user -Password (ConvertTo-SecureString $pass -AsPlainText -Force) -PasswordNeverExpires | Out-Null

$before = Snapshot
$before | Out-File "$Out\before.txt"

& $tool install 2>&1 | Tee-Object "$Out\install.log"
$code = $LASTEXITCODE
Check "install: exit 0" ($code -eq 0) "exit $code"
$svc = Get-Service FreeRDPShadow -ErrorAction SilentlyContinue
Check "install: the service FreeRDPShadow runs" ($svc -and $svc.Status -eq "Running") "$($svc.Status)"
$l = Get-NetTCPConnection -State Listen -LocalPort 3388 -ErrorAction SilentlyContinue
Check "install: it listens on 127.0.0.1:3388 only" ($l -and -not ($l | Where-Object { $_.LocalAddress -ne "127.0.0.1" })) "$($l.LocalAddress)"
$cli = Get-CimInstance Win32_Process -Filter "Name='freerdp-shadow-cli.exe'" | Select-Object -First 1
Check "install: the server runs from Program Files, not the user's venv" ($cli -and $cli.ExecutablePath -like "$env:ProgramFiles\rdp-kit-server\*") "$($cli.ExecutablePath)"

& $tool doctor 2>&1 | Tee-Object "$Out\doctor.txt"
$dcode = $LASTEXITCODE
$doctor = (& $tool doctor --json) -join "`n" | ConvertFrom-Json
function Status([string]$Id) { ($doctor.checks | Where-Object { $_.id -eq $Id } | Select-Object -First 1).status }
Check "doctor: installed, running, port, version all ok, nothing to fix" `
    ((Status installed) -eq "ok" -and (Status running) -eq "ok" -and (Status port) -eq "ok" -and (Status version) -eq "ok" -and $dcode -eq 0) `
    "exit $dcode; $((Status installed)) $((Status running)) $((Status port)) $((Status version))"

# the kit's own client: the right password logs in, a wrong one does not, then a session
$env:WLOG_LEVEL = "DEBUG"
$env:WLOG_APPENDER = "FILE"
$env:WLOG_FILEAPPENDER_OUTPUT_FILE_PATH = $Out
function Client([string[]]$More, [string]$Log, [int]$Seconds) {
    $env:WLOG_FILEAPPENDER_OUTPUT_FILE_NAME = "$Log.wlog"
    $p = Start-Process -FilePath "$ClientDir\sdl-freerdp.exe" -PassThru -NoNewWindow `
        -ArgumentList (@("/v:127.0.0.1:3388", "/u:$user", "/cert:ignore") + $More)
    $null = $p.Handle  # without the handle read while it runs, ExitCode stays $null after it ends
    if ($Seconds) { $p.WaitForExit($Seconds * 1000) | Out-Null }
    return $p
}
# the client's own word, never its exit code (/auth-only has ended with 1 after SUCCESS too), and only with NLA
# (PROTOCOL_HYBRID): there the password is checked while connecting. Over TLS alone /auth-only ends before the
# server has checked any, and a wrong password "logs in" as well
function AuthWord([string]$Log) {
    $word = Select-String -Path "$Out\$Log.wlog" -Pattern "Authentication only, exit status ([A-Z_]+)" -ErrorAction SilentlyContinue | Select-Object -Last 1
    $nla = Select-String -Path "$Out\$Log.wlog" -Pattern "nego_security_connect with PROTOCOL_HYBRID" -Quiet -ErrorAction SilentlyContinue
    "$(if ($word) { $word.Matches[0].Groups[1].Value } else { 'no word' })$(if (-not $nla) { ', without NLA' })"
}
Client @("/p:$pass", "/auth-only") "auth-good" 30 | Out-Null
$said = AuthWord "auth-good"
Check "session: the right password logs in" ($said -eq "SUCCESS") "client: $said"
Client @("/p:wrong-$pass", "/auth-only") "auth-bad" 30 | Out-Null
$said = AuthWord "auth-bad"
Check "session: a wrong password does not" ($said -eq "LOGON_FAILURE") "client: $said"
$s = Client @("/p:$pass", "/gfx:AV1:on", "/size:1280x720") "session" 0
Start-Sleep -Seconds 4
1..3 | ForEach-Object { Start-Process notepad; Start-Sleep -Seconds 2; Get-Process notepad -ErrorAction SilentlyContinue | Stop-Process -Force }
Start-Sleep -Seconds 6
$frames = (Select-String -Path "$Out\session.wlog" -Pattern "Got GFX RDPGFX_CODECID_AV1" -ErrorAction SilentlyContinue).Count
Check "session: the client holds and gets AV1 frames" (-not $s.HasExited -and $frames -ge 1) "$frames frames"
if (-not $s.HasExited) { Stop-Process -Id $s.Id -Force }
Start-Sleep -Seconds 2

# install again, nothing to change: said so, the service left running (no restart; the product owner's
# live check of 20261202.1)
$pidBefore = (Get-CimInstance Win32_Service -Filter "Name='FreeRDPShadow'").ProcessId
& $tool install 2>&1 | Tee-Object "$Out\install-again.log"
$code = $LASTEXITCODE
$pidAfter = (Get-CimInstance Win32_Service -Filter "Name='FreeRDPShadow'").ProcessId
Check "install again, nothing to change: exit 0, said so, the same service process, listening" `
    ($code -eq 0 -and (Listening 3388) -and $pidBefore -and $pidBefore -eq $pidAfter -and
     (Select-String -Quiet -Path "$Out\install-again.log" -SimpleMatch -Pattern "Nothing to change: this server is already FreeRDP") -and
     -not (Select-String -Quiet -Path "$Out\install-again.log" -Pattern "updating")) "exit $code; service process $pidBefore -> $pidAfter"

# the camera (the release manager, 2026-12-02): on by default here, so --enable-camera is honoured with
# nothing to install; --disable-camera puts FREERDP_SHADOW_CAMERA_SINK=off in the service's environment
# (its key's Environment value, which the service passes on to the server) and restarts it
function ServiceEnv { @((Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\FreeRDPShadow" -Name Environment -ErrorAction SilentlyContinue).Environment) }
& $tool install --enable-camera 2>&1 | Tee-Object "$Out\install-camera-on.log"
$code = $LASTEXITCODE
Check "camera: --enable-camera is honoured (exit 0, said what it means, nothing in the service's environment)" `
    ($code -eq 0 -and (Select-String -Quiet -Path "$Out\install-camera-on.log" -SimpleMatch -Pattern "--enable-camera: ") -and
     -not ((ServiceEnv) -contains "FREERDP_SHADOW_CAMERA_SINK=off")) "exit $code"
& $tool install --disable-camera 2>&1 | Tee-Object "$Out\install-camera-off.log"
$code = $LASTEXITCODE
$svc = Get-Service FreeRDPShadow -ErrorAction SilentlyContinue
Check "camera: --disable-camera puts it in the service's environment, recorded; the service runs and listens" `
    ($code -eq 0 -and ((ServiceEnv) -contains "FREERDP_SHADOW_CAMERA_SINK=off") -and $svc.Status -eq "Running" -and (Listening 3388) -and
     (Get-Content "$env:ProgramData\rdp-kit-server\install.json" -Raw | ConvertFrom-Json).camera_off) "exit $code; env: $(ServiceEnv)"
& $tool install --enable-camera 2>&1 | Out-File "$Out\install-camera-back.log"
$code = $LASTEXITCODE
Check "camera: --enable-camera takes it out again; the service runs" `
    ($code -eq 0 -and -not ((ServiceEnv) -contains "FREERDP_SHADOW_CAMERA_SINK=off") -and (Get-Service FreeRDPShadow).Status -eq "Running" -and
     (Listening 3388)) "exit $code; env: $(ServiceEnv)"

# item 9: doctor says the service's command line in words; --raw gives it as Services shows it
& $tool doctor --raw 2>&1 | Out-File "$Out\doctor-raw.log"
& $tool doctor 2>&1 | Out-File "$Out\doctor-words.log"
$raw = (Get-Content "$Out\doctor-raw.log" -Raw)
Check "doctor: the start line in words, --raw the service's own command line" `
    ($raw -match "freerdp-shadow-service\.exe.* run .* -- /bind-address:127\.0\.0\.1 /port:3388" -and
     (Select-String -Quiet -Path "$Out\doctor-words.log" -SimpleMatch -Pattern "settings: listens on this computer only (127.0.0.1), port 3388; video: ") -and
     (Select-String -Quiet -Path "$Out\doctor-words.log" -SimpleMatch -Pattern "the server is running as a Windows service, and starts with Windows")) `
    "$($raw.Trim())"

# status and restart (Boss Cong, 2026-12-02): status exit 0 while it runs; restart gives the service a new
# process, listening again
& $tool status 2>&1 | Tee-Object "$Out\status.log"
$code = $LASTEXITCODE
Check "status: exit 0, running" ($code -eq 0 -and (Select-String -Quiet -Path "$Out\status.log" -SimpleMatch -Pattern "a Windows service: running")) "exit $code"
$pidBefore = (Get-CimInstance Win32_Service -Filter "Name='FreeRDPShadow'").ProcessId
& $tool restart 2>&1 | Tee-Object "$Out\restart.log"
$code = $LASTEXITCODE
$pidAfter = (Get-CimInstance Win32_Service -Filter "Name='FreeRDPShadow'").ProcessId
Check "restart: exit 0, a new service process, listening again" `
    ($code -eq 0 -and $pidAfter -and $pidBefore -ne $pidAfter -and (Listening 3388)) "exit $code; service process $pidBefore -> $pidAfter"

# the switches (the product owner's v2): HEVC offered by default; --bind, --enable-udp and
# --open-firewall; then back to 127.0.0.1, which takes its firewall rules away again
function CliLine { (Get-CimInstance Win32_Process -Filter "Name='freerdp-shadow-cli.exe'" | Select-Object -First 1).CommandLine }
$line = CliLine
Check "switches: HEVC offered by default, plain (the server's choice), H.264 kept at 4:2:0" ($line -match '/gfx-hevc:on' -and $line -match '-gfx-avc444') "$line"
$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
       Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1).IPAddress
& $tool install --bind "127.0.0.1,$ip" --enable-udp --open-firewall 2>&1 | Tee-Object "$Out\install-bind.log"
$code = $LASTEXITCODE
Start-Sleep -Seconds 3
$line = CliLine
$l = Get-NetTCPConnection -State Listen -LocalPort 3388 -ErrorAction SilentlyContinue
Check "switches: --bind 127.0.0.1,$ip --enable-udp: the server's arguments, listening on both" `
    ($code -eq 0 -and $line -match "/bind-address:127\.0\.0\.1,$([regex]::Escape($ip)) " -and $line -match '/multitransport' -and
     ($l | Where-Object { $_.LocalAddress -eq $ip }) -and ($l | Where-Object { $_.LocalAddress -eq '127.0.0.1' })) `
    "exit $code; $($l.LocalAddress); $line"
$rules = @(Get-NetFirewallRule -DisplayName "rdp-kit-server FreeRDPShadow" -ErrorAction SilentlyContinue)
$ports = $rules | Get-NetFirewallPortFilter
$addrs = $rules | Get-NetFirewallAddressFilter
Check "switches: --open-firewall: TCP and UDP rules for $ip (not 127.0.0.1) on Private and Domain only" `
    ($rules.Count -eq 2 -and -not ($rules | Where-Object { $_.Profile -match 'Public' -or $_.Profile -eq 'Any' }) -and
     (@($ports.Protocol | Sort-Object) -join ',') -eq 'TCP,UDP' -and -not ($addrs | Where-Object { $_.LocalAddress -ne $ip })) `
    "$($rules.Count) rules; $(@($rules.Profile) -join ','); $(@($ports.Protocol) -join ','); $(@($addrs.LocalAddress) -join ',')"
& $tool doctor --json > "$Out\doctor-bind.json"
$dcode = $LASTEXITCODE
$d = (Get-Content "$Out\doctor-bind.json") -join "`n" | ConvertFrom-Json
$udp = ($d.checks | Where-Object { $_.id -eq 'udp' }).status
Check "switches: doctor says UDP offered, nothing to fix" ($udp -eq 'ok' -and $dcode -eq 0) "udp $udp, exit $dcode"
& $tool install --bind 127.0.0.1 --disable-udp 2>&1 | Tee-Object "$Out\install-back.log"
$code = $LASTEXITCODE
Start-Sleep -Seconds 3
$rules = @(Get-NetFirewallRule -DisplayName "rdp-kit-server FreeRDPShadow" -ErrorAction SilentlyContinue)
$l = Get-NetTCPConnection -State Listen -LocalPort 3388 -ErrorAction SilentlyContinue
Check "switches: back on 127.0.0.1 without UDP: no rule left, listening there only" `
    ($code -eq 0 -and $rules.Count -eq 0 -and $l -and -not ($l | Where-Object { $_.LocalAddress -ne "127.0.0.1" }) -and
     -not ((CliLine) -match '/multitransport')) "exit $code; $($rules.Count) rules; $($l.LocalAddress)"
# QUIC and WebTransport, for browsers with no gateway: one port with TCP, the pages, the address, the firewall
# rule only when asked, the ready link at the end; an update keeps it; off takes the rule and the port back.
# The runner's shell has the rights, so `link` prints the link here
$cliExe = "$env:ProgramFiles\rdp-kit-server\server\freerdp-shadow-cli.exe"
if (((& $cliExe /help 2>&1) -join "`n") -match '/quic-web') {
    & $tool install --bind $ip --enable-quic --open-firewall 2>&1 | Tee-Object "$Out\install-quic.log"
    $code = $LASTEXITCODE
    $said = Get-Content "$Out\install-quic.log" -Raw
    $line = CliLine
    $server = (Get-Process freerdp-shadow-cli -ErrorAction SilentlyContinue | Select-Object -First 1).Id
    $udp = @(Get-NetUDPEndpoint -LocalPort 3388 -ErrorAction SilentlyContinue | Where-Object { $_.OwningProcess -eq $server })
    Check "quic: --enable-quic: the server's arguments, its UDP socket on ${ip}:3388 only" `
        ($code -eq 0 -and $line -match " /quic /quic-web:https://\S+ /quic-web-host:$([regex]::Escape($ip))" -and $udp.Count -ge 1 -and
         -not ($udp | Where-Object { $_.LocalAddress -ne $ip })) "exit $code; $(@($udp.LocalAddress) -join ','); $line"
    Check "quic: install prints the ready link, and its last line points to it" `
        ($said -match "#wt=$([regex]::Escape($ip)):3388&hashes=[0-9a-f]{64}" -and
         ($said.Trim() -split "`r?`n")[-1] -eq "Next: open the ready link above in a browser.") (($said.Trim() -split "`r?`n")[-1])
    $rules = @(Get-NetFirewallRule -DisplayName "rdp-kit-server FreeRDPShadow" -ErrorAction SilentlyContinue)
    $ports = @($rules | Get-NetFirewallPortFilter)
    Check "quic: --open-firewall lets TCP and UDP 3388 in, on Private and Domain only" `
        ($rules.Count -eq 2 -and (@($ports.Protocol | Sort-Object) -join ',') -eq 'TCP,UDP' -and -not ($ports | Where-Object { $_.LocalPort -ne 3388 }) -and
         -not ($rules | Where-Object { $_.Profile -match 'Public' -or $_.Profile -eq 'Any' })) "$($rules.Count) rules; $(@($rules.Profile) -join ',')"
    & $tool link 2>&1 | Out-File "$Out\link.log"
    $code = $LASTEXITCODE
    Check "quic: link prints it again" ($code -eq 0 -and (Select-String -Quiet -Path "$Out\link.log" -Pattern "#wt=$([regex]::Escape($ip)):3388&hashes=")) "exit $code"
    $d = (& $tool doctor --json) -join "`n" | ConvertFrom-Json
    $dcode = $LASTEXITCODE
    $q = @("quic", "webtransport", "webtransport-certs" | ForEach-Object { $id = $_; "$id $(($d.checks | Where-Object { $_.id -eq $id } | Select-Object -First 1).status)" })
    Check "quic: doctor: QUIC, WebTransport and its certificates ok" (($q -join ', ') -eq 'quic ok, webtransport ok, webtransport-certs ok' -and $dcode -eq 0) "$($q -join ', '); exit $dcode"
    & $tool doctor 2>&1 | Out-File "$Out\doctor-quic.txt"
    # doctor's words about this network beside Windows' own; then the same question for a server on every address
    foreach ($p in @(Get-NetIPAddress -AddressState Preferred | Sort-Object InterfaceIndex)) {
        $of = (Get-NetConnectionProfile -InterfaceIndex $p.InterfaceIndex -ErrorAction SilentlyContinue).NetworkCategory
        Write-Host "INFO  Windows lists: $($p.InterfaceAlias), $($p.AddressFamily): $(if ($of) { $of } else { 'none' })"
    }
    $kind = "$((Get-NetConnectionProfile -InterfaceIndex (Get-NetIPAddress -IPAddress $ip).InterfaceIndex -ErrorAction SilentlyContinue).NetworkCategory)"
    $about = @(Get-Content "$Out\doctor-quic.txt" | Where-Object { $_ -match "firewall|this network|network of" })
    foreach ($l in $about) { Write-Host "INFO  doctor: $($l.Trim())" }
    $words = switch ($kind) { "Public" { "Windows treats this network as public" } "" { "no category, and the firewall rule covers" } default { "" } }
    $right = if ($words) { [bool]($about -match $words) } else { -not ($about -match "as public|no category") }
    Check "quic: doctor says what Windows makes of this network" $right "Windows: $(if ($kind) { $kind } else { 'none' })"
    [IO.File]::WriteAllText("$Out\every.py", "from rdp_kit_server import listen, windows`nfor a in ('0.0.0.0', '::'):`n for c in windows.network_checks(listen.Listen(a)):`n  print(a, c.status, c.text, c.fix)")
    foreach ($l in @(& (Join-Path (Split-Path $tool) "python.exe") "$Out\every.py" 2>&1)) { Write-Host "INFO  on every address: $l" }
    & $tool install --disable-hevc 2>&1 | Out-File "$Out\install-quic-kept.log"
    $code = $LASTEXITCODE
    Check "quic: an update without the switch keeps it, and says first that it can't count these clients" `
        ($code -eq 0 -and (CliLine) -match ' /quic /quic-web:https://' -and
         (Select-String -Quiet -Path "$Out\install-quic-kept.log" -SimpleMatch -Pattern "Clients connected over QUIC can't be counted here.")) "exit $code; $(CliLine)"
    & $tool install --bind 127.0.0.1 --enable-quic=off --enable-hevc 2>&1 | Out-File "$Out\install-quic-off.log"
    $code = $LASTEXITCODE
    $rules = @(Get-NetFirewallRule -DisplayName "rdp-kit-server FreeRDPShadow" -ErrorAction SilentlyContinue)
    $server = (Get-Process freerdp-shadow-cli -ErrorAction SilentlyContinue | Select-Object -First 1).Id
    $udp = @(Get-NetUDPEndpoint -LocalPort 3388 -ErrorAction SilentlyContinue | Where-Object { $_.OwningProcess -eq $server })
    Check "quic: off: out of the arguments, no rule and no UDP socket left" `
        ($code -eq 0 -and -not ((CliLine) -match '/quic') -and $rules.Count -eq 0 -and $udp.Count -eq 0) "exit $code; $($rules.Count) rules, $($udp.Count) sockets"
} else {
    "INFO  quic: the bundled server has no WebTransport, not checked" | Tee-Object -FilePath "$Out\checks.txt" -Append
}
& $tool install --udp 2>&1 | Out-File "$Out\install-old-udp.log"
$code = $LASTEXITCODE
Check "switches: the old --udp is refused (renamed --enable-udp)" `
    ($code -eq 2 -and (Select-String -Quiet -Path "$Out\install-old-udp.log" -Pattern "unrecognized arguments: --udp")) "exit $code"

& $tool uninstall 2>&1 | Tee-Object "$Out\uninstall.log"
$code = $LASTEXITCODE
Check "uninstall: exit 0" ($code -eq 0) "exit $code"
Start-Sleep -Seconds 3
$json = (& $tool doctor --json) -join "`n"
$code = $LASTEXITCODE
Check "doctor after uninstall: not installed (exit 2)" ($code -eq 2 -and ($json | ConvertFrom-Json).installed -eq $false) "exit $code"
# a FreeRDPShadow rdp-kit-server didn't install (a hand install from the kit): refused once, with
# the exact command, and nothing changed
sc.exe create FreeRDPShadow binPath= "`"$env:WINDIR\System32\notepad.exe`" run" | Out-File "$Out\foreign.log"
& $tool install 2>&1 | Tee-Object "$Out\install-foreign.log"
$code = $LASTEXITCODE
$said = @(Select-String -Path "$Out\install-foreign.log" -SimpleMatch -Pattern "already installed, but not by rdp-kit-server")
Check "foreign service: refused once, with the exact command, nothing installed" `
    ($code -eq 2 -and $said.Count -eq 1 -and
     (Select-String -Quiet -SimpleMatch -Path "$Out\install-foreign.log" -Pattern "& `"$env:WINDIR\System32\notepad.exe`" uninstall") -and
     -not (Test-Path "$env:ProgramData\rdp-kit-server\install.json")) "exit $code; said $($said.Count) times"
sc.exe delete FreeRDPShadow | Out-File -Append "$Out\foreign.log"
Start-Sleep -Seconds 2

# the kit's own FreeRDPShadow installed by hand (as the kit's README does it, from the wheel's own copy):
# install replaces it with its own uninstall (C1); its folder is left; then uninstall leaves nothing
New-Item -ItemType Directory -Force "$Out\hand-logs" | Out-Null
& $bundled.FullName install --log "$Out\hand-logs" -- /bind-address:127.0.0.1 /port:3388 /gfx-av1 2>&1 | Out-File "$Out\hand-install.log"
Start-Sleep -Seconds 5
& $tool install 2>&1 | Tee-Object "$Out\install-takeover.log"
$code = $LASTEXITCODE
$cli = Get-CimInstance Win32_Process -Filter "Name='freerdp-shadow-cli.exe'" | Select-Object -First 1
Check "takeover: the kit's hand-installed FreeRDPShadow is replaced by ours (C1)" `
    ($code -eq 0 -and (Select-String -Quiet -Path "$Out\install-takeover.log" -SimpleMatch -Pattern "replaced the kit's own FreeRDPShadow") -and
     $cli -and $cli.ExecutablePath -like "$env:ProgramFiles\rdp-kit-server\*") "exit $code; $($cli.ExecutablePath)"
& $tool uninstall 2>&1 | Out-File "$Out\uninstall-takeover.log"
Start-Sleep -Seconds 3
# the hand install's own leftover: its server made a certificate in SYSTEM's profile before ours came,
# so ours didn't record it (not its to remove); its administrator removes it by hand
Remove-Item -Recurse -Force "$env:WINDIR\System32\config\systemprofile\AppData\Roaming\FreeRDP" -ErrorAction SilentlyContinue

# ---- the safe update (the release manager, 2026-12-02): the released rdp-kit-server (PyPI, -OldWheels)
# installs; this one's install --dry-run changes nothing (files, the service's command line and process,
# the firewall); the update keeps the old version; rollback --dry-run changes nothing; rollback brings the
# old one back (its record byte for byte, the service's command line as it was), running and listening;
# rollback again goes forward; a firewall rule the update closed is opened again; with nothing kept,
# rollback refuses and changes nothing; uninstall leaves nothing, the kept version included
function Fingerprint {
    $root = "$env:ProgramFiles\rdp-kit-server", "$env:ProgramData\rdp-kit-server"
    & {
        foreach ($d in $root) {
            if (Test-Path $d) {
                Get-ChildItem -Recurse -Force -File $d | Where-Object { $_.FullName -notlike "$env:ProgramData\rdp-kit-server\logs\*" } |
                    ForEach-Object { "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.Substring(0, 16)) $($_.FullName)" }
            }
        }
        $s = Get-CimInstance Win32_Service -Filter "Name='FreeRDPShadow'" -ErrorAction SilentlyContinue
        if ($s) { "service $($s.State) $($s.ProcessId) $($s.PathName)" }
        Get-NetFirewallRule -DisplayName "rdp-kit-server FreeRDPShadow" -ErrorAction SilentlyContinue |
            Get-NetFirewallAddressFilter | ForEach-Object { "firewall $($_.LocalAddress)" }
    } | Sort-Object
}
function ServiceLine { (Get-CimInstance Win32_Service -Filter "Name='FreeRDPShadow'").PathName }
function Manifest([string]$Dir) { ((Get-Content "$Dir\MANIFEST" -TotalCount 1) | Select-String -Pattern '\d{8}\.\d+').Matches[0].Value }
function Sha([string]$File) { (Get-FileHash $File -Algorithm SHA256).Hash }
function WaitListen { foreach ($i in 1..20) { if (Listening 3388) { break }; Start-Sleep -Seconds 1 } }
$srv = "$env:ProgramFiles\rdp-kit-server\server"
$rd = "$env:ProgramData\rdp-kit-server"
if ($OldWheels -and (Get-ChildItem "$OldWheels\*.whl" -ErrorAction SilentlyContinue)) {
    uv venv "$Out\venv-old" 2>&1 | Out-File "$Out\pip-old.log"
    uv pip install --python "$Out\venv-old" --no-index --find-links $OldWheels rdp-kit-server 2>&1 | Out-File -Append "$Out\pip-old.log"
    $old = "$Out\venv-old\Scripts\rdp-kit-server.exe"
    $oldv = (& $old --version) -replace 'rdp-kit-server ', ''
    & $old install --disable-av2 2>&1 | Out-File "$Out\safe-install-old.log"
    $code = $LASTEXITCODE
    WaitListen
    $oldFreerdp = Manifest $srv
    Copy-Item "$rd\install.json" "$Out\safe-record-old.json"
    $oldLine = ServiceLine
    Check "safe update: the released rdp-kit-server $oldv (PyPI) installs FreeRDP $oldFreerdp" ($code -eq 0 -and (Listening 3388)) "exit $code"

    $fp1 = Fingerprint
    & $tool install --disable-hevc --enable-av2 --dry-run 2>&1 | Tee-Object "$Out\safe-dry-run.log"
    $code = $LASTEXITCODE
    $fp2 = Fingerprint
    $dry = Get-Content "$Out\safe-dry-run.log" -Raw
    Check "safe update: install --dry-run changes nothing at all, the service not even restarted" `
        ($code -eq 0 -and -not (Compare-Object $fp1 $fp2)) "exit $code; $((Compare-Object $fp1 $fp2 | Select-Object -First 2 | ForEach-Object { $_.InputObject }) -join '; ')"
    Check "safe update: the dry run says the server, the new command line and the kept version" `
        ($dry -match "1\. Server: FreeRDP $([regex]::Escape($oldFreerdp)) " -and $dry -match '\+ .*/gfx-hevc:off' -and
         $dry -match 'The version you have now is kept') ""

    & $tool install --disable-hevc --enable-av2 2>&1 | Tee-Object "$Out\safe-update.log"
    $code = $LASTEXITCODE
    WaitListen
    $newFreerdp = Manifest $srv
    Copy-Item "$rd\install.json" "$Out\safe-record-new.json"
    $newLine = ServiceLine
    Check "safe update: the update keeps $oldFreerdp beside it, its record byte for byte, and says so" `
        ($code -eq 0 -and (Manifest "$srv.previous") -eq $oldFreerdp -and (Sha "$rd\previous\install.json") -eq (Sha "$Out\safe-record-old.json") -and
         (Select-String -Quiet -Path "$Out\safe-update.log" -Pattern "The previous version \(FreeRDP $([regex]::Escape($oldFreerdp))\) is kept")) "exit $code, now $newFreerdp"

    $fp3 = Fingerprint
    & $tool rollback --dry-run 2>&1 | Out-File "$Out\safe-rollback-dry.log"
    $code = $LASTEXITCODE
    $fp4 = Fingerprint
    Check "safe update: rollback --dry-run changes nothing" ($code -eq 0 -and -not (Compare-Object $fp3 $fp4)) "exit $code"

    & $tool rollback 2>&1 | Tee-Object "$Out\safe-rollback.log"
    $code = $LASTEXITCODE
    WaitListen
    Check "safe update: rollback brings $oldFreerdp back, running and listening, its record and service line as they were" `
        ($code -eq 0 -and (Manifest $srv) -eq $oldFreerdp -and (Sha "$rd\install.json") -eq (Sha "$Out\safe-record-old.json") -and
         (ServiceLine) -eq $oldLine -and (Listening 3388)) "exit $code; $(ServiceLine)"
    & $tool rollback 2>&1 | Out-File "$Out\safe-forward.log"
    $code = $LASTEXITCODE
    WaitListen
    Check "safe update: rollback again goes forward to $newFreerdp, exactly as the update left it" `
        ($code -eq 0 -and (Manifest $srv) -eq $newFreerdp -and (Sha "$rd\install.json") -eq (Sha "$Out\safe-record-new.json") -and
         (ServiceLine) -eq $newLine -and (Listening 3388)) "exit $code"
    & $tool uninstall 2>&1 | Out-File "$Out\safe-uninstall-1.log"

    # a firewall rule the update closed (it moved to 127.0.0.1) is opened again for the old address
    & $old install --bind $ip --open-firewall 2>&1 | Out-File "$Out\safe-install-old-fw.log"
    & $tool install --bind 127.0.0.1 2>&1 | Out-File "$Out\safe-update-fw.log"
    $closed = @(Get-NetFirewallRule -DisplayName "rdp-kit-server FreeRDPShadow" -ErrorAction SilentlyContinue).Count
    # more computers reach the old address: without a terminal to ask at, rollback stops and names --wider
    & $tool rollback 2>&1 | Tee-Object "$Out\safe-rollback-asks.log"
    $code = $LASTEXITCODE
    $still = @(Get-NetFirewallRule -DisplayName "rdp-kit-server FreeRDPShadow" -ErrorAction SilentlyContinue).Count
    Check "safe update: rollback to an address more computers reach stops without a yes (exit 5), and changes nothing" `
        ($code -eq 5 -and $still -eq $closed -and (Select-String -Quiet -Path "$Out\safe-rollback-asks.log" -Pattern "--wider")) "exit $code; $still rules"
    & $tool rollback --wider 2>&1 | Tee-Object "$Out\safe-rollback-fw.log"
    $code = $LASTEXITCODE
    $addrs = @(Get-NetFirewallRule -DisplayName "rdp-kit-server FreeRDPShadow" -ErrorAction SilentlyContinue | Get-NetFirewallAddressFilter)
    Check "safe update: the firewall rule the update closed is open again after rollback ($ip)" `
        ($code -eq 0 -and $closed -eq 0 -and $addrs.Count -ge 1 -and -not ($addrs | Where-Object { $_.LocalAddress -ne $ip })) "exit $code; $closed then $($addrs.Count)"
    & $tool uninstall 2>&1 | Out-File "$Out\safe-uninstall-2.log"

    # nothing kept: rollback refuses and changes nothing
    & $tool install 2>&1 | Out-File "$Out\safe-install-fresh.log"
    WaitListen
    $fp5 = Fingerprint
    & $tool rollback 2>&1 | Tee-Object "$Out\safe-rollback-none.log"
    $code = $LASTEXITCODE
    $fp6 = Fingerprint
    Check "safe update: with nothing kept, rollback refuses (exit 2) and changes nothing" `
        ($code -eq 2 -and (Select-String -Quiet -Path "$Out\safe-rollback-none.log" -Pattern "no previous version to go back to") -and
         -not (Compare-Object $fp5 $fp6)) "exit $code"
    & $tool install 2>&1 | Out-File "$Out\safe-update-again.log"
    & $tool uninstall 2>&1 | Out-File "$Out\safe-uninstall-3.log"
    $code = $LASTEXITCODE
    Check "safe update: uninstall takes the kept version too, and the Program Files folder it was in" `
        ($code -eq 0 -and -not (Test-Path "$srv.previous") -and -not (Test-Path (Split-Path $srv)) -and -not (Test-Path $rd)) "exit $code"
    Remove-Item -Recurse -Force "$env:WINDIR\System32\config\systemprofile\AppData\Roaming\FreeRDP" -ErrorAction SilentlyContinue
} else {
    "INFO  safe update: no -OldWheels (the released rdp-kit-server), the rollback checks are skipped" | Tee-Object -FilePath "$Out\checks.txt" -Append
}

$after = Snapshot
$after | Out-File "$Out\after.txt"
$left = Compare-Object $before $after | ForEach-Object { "$($_.SideIndicator) $($_.InputObject)" }
$left | Out-File "$Out\left.diff"
Check "nothing left behind: services, folders, policy, firewall, ports, processes" (-not $left) "$($left -join '; ')"

Remove-LocalUser -Name $user -ErrorAction SilentlyContinue
Get-Content "$Out\checks.txt"
if ($fails) { exit 1 }
exit 0
