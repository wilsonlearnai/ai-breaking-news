"""Record how long a tick took (runner start to save) so speed changes can be measured. usage: timing.py <secs> <status>"""
import sys, json, pathlib, datetime as dt
f = pathlib.Path(__file__).resolve().parent.parent / "state" / "timing.json"
d = json.loads(f.read_text()) if f.exists() else []
d.append({"at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"), "secs": int(sys.argv[1]), "status": sys.argv[2] or "none"})
f.write_text(json.dumps(d[-200:]))
