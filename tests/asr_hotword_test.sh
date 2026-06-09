#!/usr/bin/env bash
# ASR financial hotword test — does injecting stock names / finance jargon as
# hotwords improve recognition of hard domain terms?
#
# Pipeline: synthesize Chinese audio containing tricky stock names + jargon (via
# macOS `say`), then transcribe each clip twice — WITHOUT hotwords (baseline) and
# WITH hotwords drawn from data/wind/securities.csv + a jargon list — and score
# how many target terms each variant got right.
#
# Run from repo root:
#   bash tests/asr_hotword_test.sh
#
# Requires: macOS `say` + ffmpeg (to make 16k wav), and the torch venv with funasr.
set -euo pipefail
cd "$(dirname "$0")/.."

VENV="${ASR_PYTHON:-/Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python}"
WORK=/tmp/asr_hotword
mkdir -p "$WORK"

echo "== 1. synthesize test clips =="
# Each line: id|reference text. Target terms are the hard stock names / jargon
# embedded in natural sentences. Deliberately uses obscure names from
# data/wind/securities.csv (涪陵榨菜 / 中炬高新 / 莎普爱思 / 惠城环保 ...).
synth() {  # $1=id  $2=text
  say -v Tingting -o "$WORK/$1.aiff" "$2" 2>/dev/null
  ffmpeg -y -i "$WORK/$1.aiff" -ar 16000 -ac 1 "$WORK/$1.wav" 2>/dev/null
}
synth c1 "今天重点看涪陵榨菜和中炬高新，海天味业估值偏高，调味品板块整体承压。"
synth c2 "莎普爱思和海正药业都上了龙虎榜，惠城环保融资融券余额大增。"
synth c3 "古井贡酒和山西汾酒走势分化，泸州老窖跟跌，北向资金净流入但一致预期下修。"
synth c4 "康冠科技业绩超预期，市盈率分位回到历史低位，机构上调目标价。"
echo "  synthesized 4 clips in $WORK"

echo "== 2. transcribe with / without hotwords and score =="
"$VENV" tests/asr_hotword_score.py \
  --workdir "$WORK" \
  --securities data/wind/securities.csv
