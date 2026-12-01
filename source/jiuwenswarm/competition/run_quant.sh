#!/usr/bin/env sh
set -eu
if [ "$#" -lt 2 ]; then echo "Usage: $0 <stock_daily.csv> <factor-data-dir> [live|backtest] [output-dir]" >&2; exit 2; fi
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec python3 "$ROOT/competition/skills/quant-investment-workflow/scripts/run_workflow.py" --input "$1" --factor-data-dir "$2" --mode "${3:-live}" --output "${4:-$ROOT/quant-workflow-output}"
