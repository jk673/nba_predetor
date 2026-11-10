#!/usr/bin/env bash
# Install (or remove) a systemd user timer that refreshes NBA games from ESPN
# once a day into the local database. See docs/data_sources/espn.md.
#
# Usage:
#   scripts/install_daily_timer.sh            # install and start the timer
#   scripts/install_daily_timer.sh --remove   # stop and remove it
#
# Environment:
#   NBA_UPDATE_TIME   time of day in local time, HH:MM (default 17:00)
set -euo pipefail

NAME="nba-espn-update"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
RUN_TIME="${NBA_UPDATE_TIME:-17:00}"

if [[ "${1:-}" == "--remove" ]]; then
    systemctl --user disable --now "$NAME.timer" 2>/dev/null || true
    rm -f "$UNIT_DIR/$NAME.service" "$UNIT_DIR/$NAME.timer"
    systemctl --user daemon-reload
    echo "Removed $NAME timer."
    exit 0
fi

if [[ ! -x "$REPO_DIR/.venv/bin/python" ]]; then
    echo "Missing $REPO_DIR/.venv/bin/python; create the virtualenv first." >&2
    exit 1
fi

mkdir -p "$UNIT_DIR"

cat > "$UNIT_DIR/$NAME.service" <<UNIT
[Unit]
Description=Refresh NBA games from ESPN into the local database

[Service]
Type=oneshot
WorkingDirectory=$REPO_DIR
ExecStart=$REPO_DIR/.venv/bin/python -m scripts.backfill_espn --days 7 --days-ahead 7
UNIT

cat > "$UNIT_DIR/$NAME.timer" <<UNIT
[Unit]
Description=Daily NBA games refresh from ESPN

[Timer]
OnCalendar=*-*-* $RUN_TIME:00
Persistent=true

[Install]
WantedBy=timers.target
UNIT

systemctl --user daemon-reload
systemctl --user enable --now "$NAME.timer"

echo "Installed $NAME timer (daily at $RUN_TIME local time)."
echo "  Next run:  systemctl --user list-timers $NAME.timer"
echo "  Run now:   systemctl --user start $NAME.service"
echo "  Logs:      journalctl --user -u $NAME.service"
