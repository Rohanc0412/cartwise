import json
import socket
import sys
import time
from pathlib import Path

import dev
import pytest

POLITE = """
import time
print("ready", flush=True)
try:
    time.sleep(60)
except KeyboardInterrupt:
    print("cleaned up", flush=True)
"""
STUBBORN = """
import signal, time
signal.signal(signal.SIGINT, signal.SIG_IGN)
print("ready", flush=True)
time.sleep(60)
"""


def python_service(name: str, code: str) -> dev.Service:
    return dev.Service(name, [sys.executable, "-c", code], Path.cwd())


def wait_for_output(capsys: pytest.CaptureFixture[str], text: str, count: int = 1) -> None:
    output = ""
    deadline = time.monotonic() + 20
    while output.count(text) < count:
        assert time.monotonic() < deadline, f"{text!r} not in {output!r}"
        time.sleep(0.05)
        output += capsys.readouterr().out


def test_output_lines_carry_the_service_name(capsys: pytest.CaptureFixture[str]) -> None:
    running = dev.start(python_service("api", "print('one'); print('two')"))
    running.process.wait(timeout=20)
    running.reader.join(timeout=20)

    assert capsys.readouterr().out == "api         | one\napi         | two\n"


def test_stop_lets_services_clean_up(capsys: pytest.CaptureFixture[str]) -> None:
    running = [dev.start(python_service(name, POLITE)) for name in ("first", "second")]
    wait_for_output(capsys, "ready", count=2)

    dev.stop(running)

    assert capsys.readouterr().out.count("cleaned up") == 2
    assert [service.process.returncode for service in running] == [0, 0]


def test_stop_kills_a_service_that_ignores_ctrl_c(capsys: pytest.CaptureFixture[str]) -> None:
    running = dev.start(python_service("stubborn", STUBBORN))
    wait_for_output(capsys, "ready")

    dev.stop([running], grace_seconds=1)

    assert running.process.poll() is not None


def test_run_stops_everything_when_one_service_exits(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = dev.run([python_service("long", POLITE), python_service("crash", "exit(3)")])

    assert exit_code == 1
    assert "crash exited with code 3" in capsys.readouterr().out


def test_stack_uses_the_documented_ports() -> None:
    commerce, search, storefront = dev.stack("npm")

    assert commerce.command[commerce.command.index("--port") + 1] == "8101"
    assert search.command[search.command.index("--port") + 1] == "8102"
    assert storefront.command == ["npm", "run", "dev"]


def test_storefront_scripts_use_port_3100() -> None:
    package = json.loads((dev.ROOT / "storefront" / "package.json").read_text(encoding="utf-8"))

    assert package["scripts"]["dev"] == "next dev -p 3100"
    assert package["scripts"]["start"] == "next start -p 3100"


def test_apis_listen_on_ipv4_only() -> None:
    for service in dev.stack("npm")[:2]:
        position = service.command.index("--host")
        assert service.command[position + 1] == "127.0.0.1"


def test_api_reloads_after_a_change_and_still_stops_cleanly(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = tmp_path / "reload_sample.py"
    module.write_text("from fastapi import FastAPI as create_app\n")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
    running = dev.start(dev.api("api", "reload_sample:create_app", port, tmp_path))
    try:
        wait_for_output(capsys, "startup complete")
        time.sleep(1)  # Let the reloader record the first modification time.
        module.touch()
        wait_for_output(capsys, "startup complete")
    finally:
        dev.stop([running])

    output = capsys.readouterr().out
    assert "shutdown complete" in output
    assert "did not stop in time" not in output
