# Usage: stop.ps1 -what server|edge -work <WORK folder>   (ASCII only: Windows PowerShell 5.1 reads BOM-less files as ANSI)
#   server: stop the PID on the first line of <work>\logs\server.txt, only if that process runs serve.py with this --work
#   edge:   stop msedge.exe processes whose command line contains <work>\edge_profile (our headless Edge only)
param([string]$what, [string]$work)
if (-not $work) { "need -work"; exit 2 }
$work = (Resolve-Path -LiteralPath $work).Path.TrimEnd('\')
if ($what -eq 'server') {
  $line = (Get-Content -Encoding UTF8 -LiteralPath (Join-Path $work 'logs\server.txt') -TotalCount 1)
  if ($line -match '^PID (\d+)') {
    $p = [int]$Matches[1]
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$p"
    if ($proc) {
      $cl = [string]$proc.CommandLine
      if ($cl -like '*serve.py*' -and $cl.Replace('/', '\').ToLower().Contains($work.ToLower())) { Stop-Process -Id $p -Force; "stopped server $p" } else { "NOT MINE: $cl" }
    } else { "server not running ($p)" }
  } else { "no PID line in logs\server.txt" }
}
if ($what -eq 'edge') {
  $prof = (Join-Path $work 'edge_profile').ToLower()
  $mine = @(Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.Replace('/', '\').ToLower().Contains($prof) })
  foreach ($m in $mine) { try { Stop-Process -Id $m.ProcessId -Force -ErrorAction Stop; "stopped msedge $($m.ProcessId)" } catch { "gone $($m.ProcessId)" } }
  if ($mine.Count -eq 0) { "no msedge with my profile" }
}
