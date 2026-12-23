"""Run uvicorn with a --reload that works on Windows; takes the same arguments as uvicorn.

Uvicorn restarts its worker by sending Ctrl+C to the worker's process id. That id is not a process
group, and Windows may then deliver nothing, which leaves the reload hanging. Sending Ctrl+C to the
whole console always works, and uvicorn's reloader already ignores its own copy during a restart.
scripts/dev.py gives each service a private console, so no other program receives it.
"""

import os
import signal
import sys

import uvicorn


def use_console_wide_ctrl_c() -> None:
    """Make os.kill send Ctrl+C to the whole console instead of one process id."""
    if sys.platform == "win32":
        original_kill = os.kill

        def kill(pid: int, sig: int) -> None:
            original_kill(0 if sig == signal.CTRL_C_EVENT else pid, sig)

        os.kill = kill


if __name__ == "__main__":
    use_console_wide_ctrl_c()
    uvicorn.main()
