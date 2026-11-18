#!/usr/bin/env bash
# Run Inkling-2-Small jobs in WSL:  wsl -d Ubuntu -- bash scripts/run_inkling.sh <set> [jobs...]
cd "$(dirname "$0")/.." || exit 1
set_name=$1; shift
jobs=${*:-ink_ev ink_noev audit_ink}
mkdir -p logs data/label_v2/resp
for j in $jobs; do
  "$HOME/ttsql_venv/bin/python" -u scripts/wsl_sampler.py "data/label_v2/req/${j}_${set_name}.jsonl" \
    "data/label_v2/resp/${j}.jsonl" --model thinkingmachines/Inkling-2-Small > "logs/label_v2_${j}_${set_name}.log" 2>&1 &
done
wait
for j in $jobs; do echo "$j: $(grep -E 'sampled|Error' "logs/label_v2_${j}_${set_name}.log" | tail -n 1)"; done
