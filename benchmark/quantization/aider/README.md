# aider — 端侧量化 vs 云端全精度(Aider Polyglot Benchmark)

在 **Aider Polyglot Benchmark**(225 题 / 6 语言:cpp、go、java、javascript、python、rust)上对比
同一个 Qwen3.6-35B-A3B 的两种部署。aider 让模型改完代码后**真实编译 + 跑单测**判分(all-or-nothing),
是社区公认的代码编辑基准。

| 端 | agent 模型 | 运行环境 |
|----|-----------|---------|
| **云端基线** | `openai/qwen3.6-flash`(全精度,网关) | mac / Linux Docker |
| **端侧** | `openai/qwen3.6-35b-a3b`(后摩 M50 **w4a8** 量化) | Windows + M50,Docker |

> **结论与逐语言分析见** `research/2026-06-16-quantization-aider-polyglot.md`。
> 本 README 只讲**怎么跑**和**踩过的坑**。结果汇总 JSON 落 `../../results/quantization/aider/`。

## 结果速览(pass_rate_2,含 1 次重试)

| 套件总计 | 云端 | 端侧 | Δ |
|---------|-----:|-----:|----:|
| 225 题 | 66.2% (149/225) | **54.7% (123/225)** | **−11.6 pp(保留 83%)** |

逐语言:java −4 / python −6 / cpp −12 / rust −13 / javascript −16 / go −18(pp)。

## 核心设计:同一实验,只换模型后端

两次运行共用同一套 aider benchmark 框架、同一题库、同一打分逻辑,**唯一变量 = `--model` 后端**:

| 必须一致 | 取值 |
|---------|------|
| aider 版本 | commit `5dc9490`(构建时烤进 Docker 镜像,两端同版本) |
| edit-format | `diff`(SEARCH/REPLACE) |
| --tries | `2`(主指标 pass_rate_2) |
| 题库 | Aider-AI/polyglot-benchmark,全 225 / 6 语言 |
| 采样 | **无自定义 model-settings**(云端复现命令也没有 temperature/--read-model-settings;两端都走 aider 对未注册模型的默认)|
| 执行环境 | Docker `aider-benchmark` 镜像(同 Dockerfile / 同工具链)|
| --threads | 云端 10 / 端侧 1 —— **唯一允许差异**,只影响速度不影响单题打分 |
| 适配器 top_k | 端侧固定 20(云端无此旋钮)—— 可接受 Δ |

## 怎么跑

### 云端基线(mac / Linux)
官方流程,数据已在 `REPORT copy 2.md`(run `2026-06-05-06-53-25--qwen3.6-flash-polyglot`):
```bash
git clone https://github.com/Aider-AI/aider && cd aider   # commit 5dc9490
git clone https://github.com/Aider-AI/polyglot-benchmark tmp.benchmarks/polyglot-benchmark
docker build --file benchmark/Dockerfile -t aider-benchmark .
docker run --rm --add-host=host.docker.internal:host-gateway \
  -v "$(pwd)":/aider -v "$(pwd)/tmp.benchmarks/.":/benchmarks \
  -e OPENAI_API_KEY=<key> -e OPENAI_API_BASE=https://llm-gateway.mlamp.cn/v1 \
  -e AIDER_DOCKER=1 -e AIDER_BENCHMARK_DIR=/benchmarks \
  aider-benchmark ./benchmark/benchmark.py <run> \
    --model openai/qwen3.6-flash --edit-format diff --threads 10 --exercises-dir polyglot-benchmark
```

### 端侧(Windows + M50)
前置:M50 适配器在 `:8001`(`service-35b/server_oai.py` 绑 `0.0.0.0`);`:8000` 生产 daemon 须停(M50 只能装一份模型,否则 OOM)。
```powershell
powershell -ExecutionPolicy Bypass -File run_local_windows.ps1                 # 全 225
powershell -ExecutionPolicy Bypass -File run_local_windows.ps1 -Languages java # 单语言
```
脚本关键:**不挂载 /aider**(用镜像内烤进的代码,见坑 2)、传 `GRADLE_OPTS` JVM 代理(见坑 3)、`--threads 1`。

### 汇总入库
```bash
# raw .aider.results.json(每题一个,几十 MB)不入库;summarize 抽成小汇总 JSON
python summarize.py <run_dir> --lang cpp --backend local --out ../../results/quantization/aider/<ts>_cpp_local.json
```

## 工程坑(Windows + Docker,踩过并已修)

1. **CRLF 行尾(cpp/java/javascript 全 0 分杀手)**:Windows git `core.autocrlf=true`(默认)把
   `gradlew`(java)/ `cpp-test.sh` / `npm-test.sh`(js) clone 成 CRLF → 容器内 shebang `#!/bin/sh\r`
   让 Linux 找不到解释器 → `FileNotFoundError`,results.json 只剩 `{"exception":...}`。
   py/go/rust 直接用 pytest/go test/cargo test 不受影响。
   **修复**:`git config core.autocrlf false` + `sed -i 's/\r$//'` 转所有脚本(含题库 47 个 gradlew),**重建镜像**。

2. **git cat-file 挂死(java 整体死锁)**:挂载 `/aider`(含 142MB .git)时,GitPython 常驻
   `git cat-file --batch-check` 进程在 **Windows volume 挂载**上挂死(Mac 原生 FS 不会,故云端无此坑)。
   **修复**:docker run **不挂载 /aider**,用镜像内 `COPY . /aider` 烤进的本地 .git;只挂 `tmp.benchmarks`。

3. **java gradle JVM 代理**:JVM **不读 `HTTP_PROXY` 环境变量**(只有 curl 读),gradle 下 JUnit/AssertJ
   依赖时连不上 → `UnknownHostException`,java 题全因下载失败而非代码失败。
   **修复**:传 `GRADLE_OPTS=-Dhttps.proxyHost=... -Dhttps.proxyPort=...`(JVM 系统属性)。

4. **容器内无 `python` 命令**:Dockerfile 只设 python3.11→`python3` 别名,benchmark.py 须用 `python3` 调。

5. **Git Bash 污染 `-e AIDER_BENCHMARK_DIR=/benchmarks`**:MSYS 把 `/benchmarks` 转成
   `C:/Program Files/Git/benchmarks` → AssertionError。用 PowerShell 跑,或 `MSYS_NO_PATHCONV=1`。

6. **题库各语言题集不同,无 6 语言共有题**:冒烟子集用 `book-store,pig-latin`(各覆盖 5 语言,合起来 6 语言);
   不要用 `--num-tests`(无 seed 随机,不可复现)。

## 文件
- `run_local_windows.ps1` — 端侧 M50 运行器(Windows + Docker,内含坑 2/3 的修复)
- `summarize.py` — raw `.aider.results.json` → 入库汇总 JSON(逐语言)
