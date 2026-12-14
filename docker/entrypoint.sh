#!/bin/sh
# quickstart.py downloads the chain's current core.py, wallet.py and node.py next to itself on every start,
# so a restarted container always runs the chain's current rules.
if [ -n "$AGC_REF" ]; then
  exec python /app/quickstart.py mine "$AGC_REF"
fi
exec python /app/quickstart.py mine
