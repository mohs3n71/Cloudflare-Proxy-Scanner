import json
import os
import queue
import secrets
import subprocess
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import yaml

from .paths import BIN_DIR
from .xray import free_port


CORE = Path(BIN_DIR) / "mihomo" / ("mihomo.exe" if os.name == "nt" else "mihomo")
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TEST_URL = "https://www.gstatic.com/generate_204"


def read_logs(process, role, events):
    with process.stdout as stream:
        for line in stream:
            if line.strip():
                events.put(("log", f"[{role}] {line.strip()}"))


def launch(directory, config, role, events, before_start=None):
    Path(directory, "config.yaml").write_text(yaml.safe_dump(config), encoding="utf8")
    command = [str(CORE), "-d", directory]
    options = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                   encoding="utf8", errors="replace", creationflags=FLAGS)
    check = subprocess.run(command + ["-t"], timeout=10, **options)
    if check.returncode:
        events.put(("log", f"[{role}] {check.stdout.strip()}"))
        raise ValueError("Mihomo rejected the configuration. See the Mihomo log.")
    if before_start:
        before_start()
    process = subprocess.Popen(command, **options)
    threading.Thread(target=read_logs, args=(process, role, events), daemon=True).start()
    return process


def measure(config, names, events, cancel):
    controller = f"127.0.0.1:{free_port()}"
    secret = secrets.token_hex(24)
    config.pop("mixed-port")
    config.update({"external-controller": controller, "secret": secret})
    base = "http://" + controller
    headers = {"Authorization": "Bearer " + secret}

    def request(path, timeout):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(urllib.request.Request(base + path, headers=headers), timeout=timeout) as response:
            return json.load(response)

    def probe(name):
        if cancel.is_set():
            return
        path = "/proxies/" + quote(name, safe="") + "/delay?timeout=5000&url=" + quote(TEST_URL, safe="")
        try:
            delay = request(path, 7)["delay"]
        except (OSError, ValueError, KeyError):
            delay = None
        events.put(("result", name, delay))

    try:
        with tempfile.TemporaryDirectory() as folder:
            proc = launch(folder, config, "Ping", events)
            try:
                for _ in range(60):
                    if cancel.is_set():
                        return
                    if proc.poll() is not None:
                        raise RuntimeError("Test core exited")
                    try:
                        request("/version", 1)
                        break
                    except OSError:
                        cancel.wait(0.1)
                else:
                    raise TimeoutError("Test core did not start")
                with ThreadPoolExecutor(max_workers=8) as pool:
                    list(pool.map(probe, names))
            finally:
                proc.kill()
                proc.wait()
    except Exception as exc:
        events.put(("log", f"Ping test failed ({type(exc).__name__}). Check the Mihomo core and subscription."))
    finally:
        events.put(("done",))
