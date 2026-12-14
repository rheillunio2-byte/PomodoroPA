"""FocusFlow test-suite.

Safety net: before anything imports ``config``, aim the whole test process at a
throwaway database.  A test that forgets to isolate itself can then never read,
migrate or modify the project's real ``database/focusflow.db``.
"""
import os
import tempfile

os.environ.setdefault("FOCUSFLOW_DB", os.path.join(tempfile.mkdtemp(prefix="focusflow-tests-"), "stray.db"))
