"""Run both APIs and the storefront with live reload until Ctrl+C.

On Windows every service gets its own hidden console. Uvicorn restarts its worker by sending
Ctrl+C to the console, which in a shared one would also reach this script and the other services.
"""

import ctypes
import io
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parent.parent

# Run in a helper process, because a process can be attached to only one console.
SEND_CTRL_C = """
import ctypes, sys
kernel32 = ctypes.windll.kernel32
kernel32.FreeConsole()
if not kernel32.AttachConsole(int(sys.argv[1])):
    sys.exit(1)
kernel32.SetConsoleCtrlHandler(None, True)
kernel32.GenerateConsoleCtrlEvent(0, 0)
"""


@dataclass(frozen=True)
class Service:
    """A command to run and the name shown in front of its output."""

    name: str
    command: Sequence[str]
    cwd: Path
    stops_children: bool = False  # On Ctrl+C the main process ends its child processes itself.


@dataclass(frozen=True)
class Running:
    """A started service and the thread that prints its output."""

    service: Service
    process: subprocess.Popen[str]
    reader: threading.Thread


def log(name: str, text: str) -> None:
    """Print one line in a single write, so lines of different services never mix."""
    sys.stdout.write(f"{name:<12}| {text}\n")
    sys.stdout.flush()


def start(service: Service) -> Running:
    """Start a service and print its output line by line."""
    creation_flags = 0
    if sys.platform == "win32":
        creation_flags = subprocess.CREATE_NO_WINDOW
        # Children inherit "ignore Ctrl+C" from this process, which some shells and tools set.
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
    process = subprocess.Popen(
        service.command,
        cwd=service.cwd,
        env=os.environ | {"PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creation_flags,
        start_new_session=sys.platform != "win32",
    )

    def forward_output() -> None:
        for line in process.stdout or ():
            log(service.name, line.rstrip())

    reader = threading.Thread(target=forward_output, daemon=True)
    reader.start()
    return Running(service, process, reader)


def send_ctrl_c(running: Running) -> None:
    """Send Ctrl+C to a service and all of its child processes."""
    process = running.process
    if sys.platform == "win32":
        subprocess.run(
            [sys.executable, "-c", SEND_CTRL_C, str(process.pid)],
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )
    elif running.service.stops_children:
        # A uvicorn worker that gets a second signal may skip the shutdown of the application.
        process.send_signal(signal.SIGINT)
    else:
        os.killpg(process.pid, signal.SIGINT)


def kill_tree(process: subprocess.Popen[str]) -> None:
    """Kill a service and all of its child processes."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False
        )
    else:
        os.killpg(process.pid, signal.SIGKILL)


def stop(running: Iterable[Running], grace_seconds: float = 8) -> None:
    """Ask every service to stop, then kill those still running after the grace period."""
    active = [item for item in running if item.process.poll() is None]
    for item in active:
        send_ctrl_c(item)
    deadline = time.monotonic() + grace_seconds
    for item in active:
        try:
            item.process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            log("dev", f"{item.service.name} did not stop in time, killing it")
            kill_tree(item.process)
            item.process.wait()
        item.reader.join(timeout=2)


def run(services: Iterable[Service]) -> int:
    """Run the services until Ctrl+C (returns 0) or until one of them exits (returns 1)."""
    running: list[Running] = []
    try:
        for service in services:
            running.append(start(service))
        while True:
            for item in running:
                code = item.process.poll()
                if code is not None:
                    log("dev", f"{item.service.name} exited with code {code}")
                    return 1
            time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    finally:
        # A second Ctrl+C must not interrupt the shutdown and leave services behind.
        previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
        log("dev", "stopping")
        stop(running)
        log("dev", "all services stopped")
        signal.signal(signal.SIGINT, previous)


def close_services_with_this_process() -> None:
    """Make Windows end the services even if this script is killed or its window is closed."""
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; LimitFlags (byte 16) is set to KILL_ON_JOB_CLOSE.
        limits = ctypes.create_string_buffer(144)
        ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000
        job = ctypes.c_void_p(kernel32.CreateJobObjectW(None, None))
        process = ctypes.c_void_p(kernel32.GetCurrentProcess())
        # Child processes join the job of their parent. The handle stays open until this one ends.
        if not (
            kernel32.SetInformationJobObject(job, 9, limits, len(limits))
            and kernel32.AssignProcessToJobObject(job, process)
        ):
            raise ctypes.WinError(ctypes.get_last_error())


def api(name: str, app_factory: str, port: int, source: Path) -> Service:
    """Describe a FastAPI service that reloads when its own source changes."""
    command = [sys.executable, str(ROOT / "scripts" / "reload_server.py"), app_factory, "--factory"]
    options = ["--host", "127.0.0.1", "--port", str(port)]
    reload = ["--reload", "--reload-dir", str(source)]
    return Service(name, command + options + reload, ROOT, stops_children=True)


def stack(npm: str) -> list[Service]:
    """Describe every service; the storefront port is set in storefront/package.json."""
    commerce_src = ROOT / "commerce-api" / "src"
    search_src = ROOT / "search-api" / "src"
    return [
        api("commerce-api", "commerce_api.main:create_app", 8101, commerce_src),
        api("search-api", "search_api.main:create_app", 8102, search_src),
        Service("storefront", [npm, "run", "dev"], ROOT / "storefront"),
    ]


def main() -> int:
    """Run the whole stack."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    npm = shutil.which("npm")
    if npm is None:
        raise SystemExit("npm is not on PATH")
    close_services_with_this_process()
    return run(stack(npm))


if __name__ == "__main__":
    sys.exit(main())
