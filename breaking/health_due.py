"""Exit 0 when the hourly watchdog is due: state/status.json missing or 55+ minutes old. Code only."""
import datetime as dt, json, pathlib, sys

p = pathlib.Path(__file__).resolve().parent.parent / "state" / "status.json"
try:
    at = dt.datetime.fromisoformat(json.loads(p.read_text("utf-8"))["generated_myt"])
    due = dt.datetime.now(dt.timezone.utc) - at >= dt.timedelta(minutes=55)
except Exception:
    due = True
sys.exit(0 if due else 1)
