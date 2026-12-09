from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterator

import httpx
import pytest


@pytest.fixture(scope="session")
def live_http_server() -> Iterator[str]:
    """Run the actual ASGI app with isolated temporary server storage."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    test_data_dir = tempfile.mkdtemp(prefix="docuflow-test-data-")
    env = os.environ.copy()
    env["DOCUFLOW_DATA_DIR"] = os.path.join(test_data_dir, "data")
    env.setdefault("APP_ENV", "development")

    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "error",
        ],
        cwd=os.getcwd(),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail(f"Uvicorn exited before readiness (code {process.returncode}).")
            try:
                with urllib.request.urlopen(f"{base_url}/api/health", timeout=1) as response:
                    if response.status == 200:
                        json.loads(response.read())
                        break
            except (OSError, urllib.error.URLError):
                time.sleep(0.1)
        else:
            pytest.fail("Local Uvicorn server did not become healthy within 30 seconds.")
        yield base_url
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        shutil.rmtree(test_data_dir, ignore_errors=True)


@pytest.fixture
def browser_session_client_factory(live_http_server):
    clients: list[httpx.Client] = []

    def create_client():
        client = httpx.Client(base_url=live_http_server, timeout=60)
        response = client.get("/api/session")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload.get("session_ready") is True
        clients.append(client)
        return client, {"X-DocuFlow-CSRF": payload["csrf_token"]}

    yield create_client
    for client in clients:
        client.close()


_LOCAL_SAMPLE_SKIP = ("not present", "not included", "is not installed")


def pytest_terminal_summary(terminalreporter, exitstatus, config):  # noqa: ARG001
    """Say loudly when tests that need local PDFs/models did not run.

    A green run without them only covers synthetic fixtures; regressions on
    real documents can only show up where the PDFs exist.
    """
    skipped = terminalreporter.stats.get("skipped", [])
    local = []
    for report in skipped:
        reason = str(report.longrepr[-1] if isinstance(report.longrepr, tuple) else report.longrepr or "")
        if any(marker in reason for marker in _LOCAL_SAMPLE_SKIP):
            local.append(report.nodeid.split("::")[-1])
    if not local:
        return
    terminalreporter.write_sep("=", "PERHATIAN: tes dokumen lokal TIDAK dijalankan", yellow=True, bold=True)
    terminalreporter.write_line(
        f"{len(local)} tes dilewati karena PDF/model lokal tidak ada di mesin ini. "
        "Hasil lulus di atas belum mencakup dokumen tersebut."
    )
    for name in local[:8]:
        terminalreporter.write_line(f"  - {name}")
    if len(local) > 8:
        terminalreporter.write_line(f"  ... dan {len(local) - 8} lainnya")
