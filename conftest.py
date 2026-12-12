"""Root pytest configuration.

``backend/test_full_system.py`` is a manual, live-ish smoke script (it starts a
BotManager at import time), not a test module. Collecting it aborts the whole
run with ``SystemExit`` before any test executes, so it is excluded here.
"""

collect_ignore = ["backend/test_full_system.py"]
