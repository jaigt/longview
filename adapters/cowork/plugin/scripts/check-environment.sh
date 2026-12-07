#!/bin/sh
# Prints one line per thing longview needs, OK or BLOCKED/MISSING, and changes nothing. Each network
# check is one small HTTPS request (the SEC request carries a generic contact string, not yours).
ok() { printf 'OK       %s\n' "$1"; }
bad() { printf '%-8s %s\n' "$1" "$2"; }

if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  ok "python3 $(python3 -c 'import platform; print(platform.python_version())')"
else
  bad MISSING "python3 3.11 or newer"
fi
if command -v uv >/dev/null 2>&1; then ok "uv $(uv --version 2>/dev/null | cut -d' ' -f2)"; else bad MISSING "uv (optional; pip works too)"; fi
if command -v longview >/dev/null 2>&1; then ok "longview on PATH"; else bad MISSING "longview (install it with the longview-cli skill)"; fi

probe() {  # name url [user-agent]
  if ! command -v curl >/dev/null 2>&1; then bad UNKNOWN "$1 (no curl to test with)"; return; fi
  code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' -A "${3:-Mozilla/5.0}" "$2" 2>/dev/null)
  case "$code" in
    000) bad BLOCKED "$1 (no connection: blocked or offline)" ;;
    403) bad BLOCKED? "$1 (HTTP 403: a sandbox proxy refusing, or the site refusing this client)" ;;
    429) ok "$1 reachable, but rate-limited right now (HTTP 429)" ;;
    *) ok "$1 reachable (HTTP $code)" ;;
  esac
}
probe "pypi.org (installing the CLI)" "https://pypi.org/simple/pyyaml/"
probe "query1.finance.yahoo.com (prices)" "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=5d&interval=1d"
probe "fc.yahoo.com (yfinance session cookie)" "https://fc.yahoo.com"
probe "data.sec.gov (fundamentals, filings)" "https://data.sec.gov/submissions/CIK0000320193.json" "longview-environment-check admin@example.com"
probe "www.sec.gov (ticker map, filing documents)" "https://www.sec.gov/files/company_tickers.json" "longview-environment-check admin@example.com"
