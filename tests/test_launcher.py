import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SHELL = shutil.which("powershell.exe") or shutil.which("pwsh")
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(SHELL, "PowerShell required")
class LauncherTests(unittest.TestCase):
    def test_reuse_and_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scripts = root / "scripts"
            scripts.mkdir()
            source = (ROOT / "scripts/Start-VideoClipFactory.ps1").read_text()
            log_line = next(line for line in source.splitlines() if line.startswith("$logDirectory ="))
            source = source.replace(log_line, '$logDirectory = Join-Path $PSScriptRoot "logs"')
            source = source.replace("Local\\VideoClipFactoryLauncher", "TestLauncher$PID")
            (scripts / "launcher.ps1").write_text(source)
            harness = root / "test.ps1"
            harness.write_text(r"""
$ErrorActionPreference = "Stop"
$global:starts = 0
$global:missing = $false
$global:offline = $false
function docker {
    $global:LASTEXITCODE = 0
    if ($args -contains "up") { $global:starts++; "started" }
    if ($args -contains "ps") {
        "api", "web", "redis", "postgres"
        if (-not $global:missing) { "worker" }
    }
}
function Invoke-WebRequest {
    param($Uri, [switch]$UseBasicParsing, $TimeoutSec)
    if ($Uri -notlike 'http://127.0.0.1:*') { throw "Unexpected probe" }
    if ($global:offline) { $global:offline = $false; throw "unavailable" }
    [pscustomobject]@{StatusCode = 200}
}
function Check-Launch($Expected, [switch]$Refresh) {
    & ./scripts/launcher.ps1 -NoBrowser -ForceRefresh:$Refresh
    if ($global:starts -ne $Expected) { throw "Expected $Expected starts, got $global:starts" }
}
Check-Launch 1
Check-Launch 1
$global:missing = $true
Check-Launch 2
$global:missing = $false
$global:offline = $true
Check-Launch 3
Set-Content ./docker-compose.yml "services: {}"
Check-Launch 4
Check-Launch 4
Check-Launch 5 -Refresh
"passed"
""")
            result = subprocess.run(
                [SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness)],
                cwd=root, capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("passed", result.stdout)
