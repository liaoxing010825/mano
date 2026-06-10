<#
  run_local_windows.ps1  —  quantization benchmark, LOCAL (edge) endpoint.

  Runs tau3 (tau2-bench) with the AGENT served by the Houmo M50 w4a8-quantized
  Qwen3.6-35B-A3B, via the OpenAI adapter (adapter/server_oai.py on :8001).
  Everything else is held identical to the cloud baseline (run_cloud_linux.sh)
  so the ONLY variable is the agent backend (quantized edge vs full-precision
  cloud). This is the Windows half of the comparison.

  SINGLE-VARIABLE CHECKLIST (must match run_cloud_linux.sh):
    agent sampling   temp=0.6, top_p=0.95     (--agent-llm-args)
    user model+args  openai/gpt-5.2, temp=0.0 (litellm.drop_params drops temp
                                               for gpt-5 -> model default)
    user reasoning   low                      (in --user-llm-args, NOT the
                                               --reasoning-effort flag, which is
                                               a NO-OP in text mode)
    NL / Env judges  openai/gpt-5.2           (edit src/tau2/config.py, see README)
    seed             300                       (tau2 default)
    banking          --retrieval-config bm25
    Δ max-concurrency  1 (single M50 card, serialized) vs cloud 10 — affects
                       wall-clock only, NOT per-task scoring.

  The M50 holds ONE model copy: the adapter (:8001) and the production daemon
  (:8000) cannot run together (2nd load -> OOM). Stop :8000 first.

  Usage:
    powershell -ExecutionPolicy Bypass -File run_local_windows.ps1 -Domain airline
    # -NumTasks N  cap tasks (omit/0 = full domain); -NumTrials K for Pass^k
    # results land in <TauDir>\data\simulations\local_m50_<domain>[_<tag>]\results.json
#>
param(
  [string]$Domain    = "airline",
  [int]   $NumTasks  = 0,
  [int]   $NumTrials = 1,
  [string]$Tag       = "",
  [int]   $Timeout   = 720,
  # Paths — adjust to your machine if different.
  [string]$Service   = "C:\Users\mlamp\houmo-m50\service-35b",   # live adapter dir
  [string]$TauDir    = "C:\Users\mlamp\tau2-bench",              # tau2-bench checkout
  [string]$Uv        = "C:\Users\mlamp\.local\bin\uv.exe",
  [string]$Py        = "C:\Users\mlamp\AppData\Local\Programs\Python\Python312\python.exe"
)

$ErrorActionPreference = "Stop"

# System proxy (e.g. 127.0.0.1:7897) is honored by httpx/LiteLLM and would route
# local-adapter calls through the proxy -> 502. Exclude loopback; the cloud
# gateway (public domain) still uses the proxy.
$env:NO_PROXY = "localhost,127.0.0.1"
$env:no_proxy = "localhost,127.0.0.1"
# Force UTF-8 so the Windows GBK console doesn't crash on tau2's unicode panel.
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$AgentBase = "http://localhost:8001/v1"        # local M50 agent (adapter)
$UserBase  = "https://llm-gateway.mlamp.cn/v1" # cloud gpt-5.2 user simulator
$UserKey   = $env:ANTHROPIC_AUTH_TOKEN         # gateway token

function Test-Port($p) {
  try { (New-Object Net.Sockets.TcpClient).Connect("127.0.0.1",$p); $true }
  catch { $false }
}

# 1. Guard: production daemon must be down (single model on the M50).
if (Test-Port 8000) {
  Write-Host "[!] :8000 production daemon is running — would OOM the M50." -ForegroundColor Red
  Write-Host "    Stop it first (Get-Process python | Stop-Process)."
  exit 1
}

# 2. Start the adapter on :8001 if not up, then wait for /health.
if (-not (Test-Port 8001)) {
  Write-Host "[*] Starting OpenAI adapter (server_oai.py) on :8001 ..." -ForegroundColor Cyan
  Start-Process -FilePath $Py -ArgumentList "server_oai.py" -WorkingDirectory $Service -WindowStyle Minimized
} else {
  Write-Host "[*] Adapter already serving on :8001 — reusing it." -ForegroundColor Cyan
}
Write-Host "[*] Waiting for model load (first start ~1 min) ..." -NoNewline
$ready = $false
foreach ($i in 1..120) {
  try { $h = Invoke-RestMethod "http://127.0.0.1:8001/health" -TimeoutSec 3
        if ($h.status -eq "ok") { $ready = $true; break } } catch {}
  Start-Sleep -Seconds 2; Write-Host "." -NoNewline
}
Write-Host ""
if (-not $ready) { Write-Host "[!] Adapter not healthy in time." -ForegroundColor Red; exit 1 }
Write-Host "[+] Adapter healthy on :8001." -ForegroundColor Green

# 3. Build LLM args. PowerShell strips inner quotes when forwarding to a native
#    exe (uv.exe), so backslash-escape every double-quote ( \" ).
$AgentArgs = "{\`"api_base\`": \`"$AgentBase\`", \`"api_key\`": \`"sk-local\`", \`"temperature\`": 0.6, \`"top_p\`": 0.95}"
$UserArgs  = "{\`"api_base\`": \`"$UserBase\`", \`"api_key\`": \`"$UserKey\`", \`"temperature\`": 0.0, \`"reasoning_effort\`": \`"low\`"}"

$SaveTo = "local_m50_$Domain"
if ($Tag -ne "") { $SaveTo = "${SaveTo}_$Tag" }

$Retrieval = @()
if ($Domain -eq "banking_knowledge") { $Retrieval = @("--retrieval-config","bm25") }
$TaskCap = @()
if ($NumTasks -gt 0) { $TaskCap = @("--num-tasks","$NumTasks") }

Write-Host "[*] tau2 run: domain=$Domain trials=$NumTrials tasks=$(if($NumTasks){$NumTasks}else{'ALL'}) save=$SaveTo" -ForegroundColor Cyan
Push-Location $TauDir
& $Uv run tau2 run `
  --domain $Domain `
  --agent-llm "openai/qwen3.6-35b-a3b" `
  --agent-llm-args $AgentArgs `
  --user-llm "openai/gpt-5.2" `
  --user-llm-args $UserArgs `
  --num-trials $NumTrials `
  @TaskCap `
  @Retrieval `
  --save-to $SaveTo `
  --auto-resume `
  --timeout $Timeout `
  --max-concurrency 1
$code = $LASTEXITCODE
Pop-Location

Write-Host ""
if ($code -eq 0) {
  Write-Host "[+] Done. Results: $TauDir\data\simulations\$SaveTo\results.json" -ForegroundColor Green
} else {
  Write-Host "[!] tau2 exited code $code." -ForegroundColor Red
}
Write-Host "    (Adapter still on :8001. Stop with: Get-Process python | Stop-Process)"
