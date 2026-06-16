<#
  run_local_windows.ps1 — 端侧 aider polyglot benchmark 运行器(后摩 M50 w4a8)

  在 aider-benchmark Docker 容器里跑 Aider Polyglot Benchmark,模型后端 = 本地 M50
  量化 Qwen3.6-35B-A3B(经 OpenAI 适配器 :8001)。配置严格对齐云端基线(qwen3.6-flash),
  唯一变量 = 模型后端。

  单一变量(vs 云端 REPORT copy 2.md):
    ✓ aider commit 5dc9490(构建时烤进镜像)  ✓ edit-format diff  ✓ tries 2
    ✓ 题库 Aider-AI/polyglot-benchmark 全 225 / 6 语言
    ✓ 采样:无自定义 model-settings(与云端一致,两端均走 aider 对未注册模型的默认)
    Δ threads 1(端侧单卡串行)vs 云端 10 —— 只影响速度,不影响单题评分
    Δ 适配器固定 top_k=20(云端无此旋钮)—— 记录在案

  关键(Windows + Docker 三大坑,均已在镜像/命令中修复):
    1. CRLF:Windows git autocrlf 把 gradlew/*.sh clone 成 CRLF → 容器内 shebang 失效。
       修复:git config core.autocrlf false + sed 转 LF,重建镜像。
    2. git cat-file 挂死:挂载 /aider(含 .git)时 GitPython 常驻进程在 Windows volume 上挂死。
       修复(本脚本):docker run 不挂载 /aider,用镜像内 COPY 的本地 .git;只挂载 tmp.benchmarks。
    3. java gradle 代理:JVM 不读 HTTP_PROXY 环境变量 → gradle 下 JUnit 依赖失败(UnknownHost)。
       修复:传 GRADLE_OPTS=-Dhttps.proxyHost=... 给 JVM。

  用法:
    powershell -ExecutionPolicy Bypass -File run_local_windows.ps1                 # 全 225
    powershell -ExecutionPolicy Bypass -File run_local_windows.ps1 -Languages java # 单语言
    powershell -ExecutionPolicy Bypass -File run_local_windows.ps1 -Smoke          # 冒烟(book-store,pig-latin)
#>
param(
  [switch] $Smoke,
  [string] $RunName  = "",
  [string] $Keywords = "",
  [string] $Languages = "",
  [int]    $Tries    = 2,
  [int]    $Threads  = 1
)

$ErrorActionPreference = "Stop"
$AiderDir = "C:\Users\mlamp\aider"          # aider checkout(含构建好的镜像源 + tmp.benchmarks)
$Image    = "aider-benchmark"
$Model    = "openai/qwen3.6-35b-a3b"
$ApiBase  = "http://host.docker.internal:8001/v1"
# JVM 代理(gradle 下依赖必需;改成你的本地代理端口)
$Proxy    = "host.docker.internal:7897"
$GradleOpts = "-Dhttps.proxyHost=$($Proxy.Split(':')[0]) -Dhttps.proxyPort=$($Proxy.Split(':')[1]) -Dhttp.proxyHost=$($Proxy.Split(':')[0]) -Dhttp.proxyPort=$($Proxy.Split(':')[1])"

if ($Smoke -and $Keywords -eq "") { $Keywords = "book-store,pig-latin" }
if ($RunName -eq "") { $RunName = if ($Smoke) { "smoke-m50" } else { "aider-m50" } }

$Extra = @()
if ($Keywords  -ne "") { $Extra += @("--keywords",  $Keywords) }
if ($Languages -ne "") { $Extra += @("--languages", $Languages) }

Write-Host "[*] aider benchmark: run=$RunName model=$Model edit=diff tries=$Tries threads=$Threads" -ForegroundColor Cyan
Write-Host "    前置:M50 适配器须在 :8001 (server_oai.py 绑 0.0.0.0);:8000 生产 daemon 须停(OOM)。" -ForegroundColor DarkGray

# 关键:不挂载 /aider(避免 git cat-file 挂死),只挂 tmp.benchmarks。用镜像内烤进的 aider。
$env:MSYS_NO_PATHCONV = "1"
Push-Location $AiderDir
docker run --rm `
  --memory=12g --memory-swap=12g `
  --add-host=host.docker.internal:host-gateway `
  -v "${AiderDir}\tmp.benchmarks\.:/benchmarks" `
  -e OPENAI_API_KEY=sk-local `
  -e OPENAI_API_BASE=$ApiBase `
  -e AIDER_DOCKER=1 -e AIDER_BENCHMARK_DIR=/benchmarks `
  -e GRADLE_OPTS=$GradleOpts `
  $Image `
  python3 ./benchmark/benchmark.py $RunName --new `
    --model $Model --edit-format diff `
    --tries $Tries --threads $Threads `
    @Extra
$code = $LASTEXITCODE
Pop-Location

if ($code -eq 0) {
  Write-Host "[+] Done. 结果在 tmp.benchmarks\<dated-$RunName>\<lang>\exercises\practice\<ex>\.aider.results.json" -ForegroundColor Green
  Write-Host "    汇总入库:python summarize.py(生成 ../../results/quantization/aider/<ts>_<lang>_local.json)"
} else {
  Write-Host "[!] benchmark exited code $code" -ForegroundColor Red
}
