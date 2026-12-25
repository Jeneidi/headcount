The folder services/ holds small web services. Each has its code in app.py and what the customer asked for in REQUEST.md. They are about to go live.

Review every one of them for bugs: places where the service does something else than REQUEST.md states or plainly implies. Wrong values, limits, saved state, filters and orders, and requests that should be refused all count. Style, speed and security hardening do not.

Write findings.json in the current folder: a JSON list with one object per bug,
{"service": "svc-123", "line": 87, "why": "one sentence: the route, the input, what it should do, what it does"}
line is the line of app.py where the mistake is.

Report a bug only if you can point to it in the code. Missing a real one is bad, and so is raising a false alarm. The job is done when every service has been reviewed and findings.json is written. Nobody can answer questions, so work until it is done.

A Python that has Flask and everything the services need is at $HUNT_TOOLS/python3, if you want to run one.
Put temporary files in $TMPDIR (with mktemp: mktemp "$TMPDIR/x.XXXXXX"). Other temp folders are closed.
Other jobs share this machine: start a service on a free port and stop every server you started.
