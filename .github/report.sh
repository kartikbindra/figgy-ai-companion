#!/bin/bash
# Run one step of a workflow, and show the end of its output on the run's page, where nobody has to sign in to read it.
log=$(mktemp)
bash -eo pipefail "$1" 2>&1 | tee "$log"
code=${PIPESTATUS[0]}
python3 - "$log" "$code" <<'PYTHON'
import re, sys
text = re.sub(r'\x1b\[[0-9;]*m', '', open(sys.argv[1], encoding='utf-8', errors='replace').read()).strip()
failed = sys.argv[2] != '0'
text = text[-9000 if failed else -1500:].replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
print(f"::{'error' if failed else 'notice'}::{text or 'No output.'}")
PYTHON
exit "$code"
