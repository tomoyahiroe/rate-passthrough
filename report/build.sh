#!/usr/bin/env bash
# Build report/report.pdf: stats -> Sphinx HTML -> PDF (headless Chromium).
#   bash report/build.sh        (from the project root)
# Needs: .pyenv (../env.nix), report/.env (report/env.nix), report/.font (ipaexfont).
set -euo pipefail
cd "$(dirname "$0")/.."
.pyenv/bin/python3 report/build_stats.py > /dev/null
rm -rf report/_build
report/.env/bin/sphinx-build -q -b html report report/_build/html
nix-shell -p chromium --run "chromium --headless=new --no-sandbox --disable-gpu --no-pdf-header-footer \
  --virtual-time-budget=15000 --print-to-pdf=report/report.pdf file://$PWD/report/_build/html/index.html" 2>/dev/null
echo "report/report.pdf"
