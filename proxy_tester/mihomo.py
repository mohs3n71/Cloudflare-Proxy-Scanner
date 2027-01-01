import base64
import json
from urllib.parse import unquote, urlsplit
import queue
import tempfile
import threading
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import ttk, messagebox

import yaml

from .mihomo_ping import TEST_URL, launch, measure
from .xray import free_port


PREFERENCES = Path.home() / ".cloudflare-proxy-scanner" / "mihomo.json"
INTERVALS = ("Off", "1", "3", "6", "12", "23")


def load_preferences(path):
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items() if isinstance(value, str)}


def save_preferences(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as stream:
        staging = Path(stream.name)
        try:
            json.dump(data, stream)
            stream.close()
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def shadowsocks_nodes(lines):
    nodes = {}
    for line in lines:
        endpoint = urlsplit(line)
        if endpoint.scheme != "ss" or not endpoint.username or not endpoint.hostname or not endpoint.port or endpoint.query:
            raise ValueError("Expected a plain Shadowsocks SIP002 link.")
        encoded = unquote(endpoint.username)
        credentials = base64.urlsafe_b64decode(encoded + "===").decode("utf8")
        cipher, _, password = credentials.partition(":")
        if not cipher or not password:
            raise ValueError("Missing Shadowsocks credentials.")
        label = unquote(endpoint.fragment).strip() or f"{endpoint.hostname}:{endpoint.port}"
        name = label
        index = 1
        while name in nodes:
            index += 1
            name = f"{label} ({index})"
        nodes[name] = dict(name=name, type="ss", server=endpoint.hostname,
                           port=endpoint.port, cipher=cipher, password=password)
    return nodes


def subscription(url):
    if not url.startswith(("https://", "http://")):
        raise ValueError("Enter an HTTP or HTTPS subscription URL.")
    request = urllib.request.Request(url, headers={"User-Agent": "mihomo"})
    with urllib.request.urlopen(request, timeout=25) as response:
        body = response.read(8_000_001)
    if len(body) > 8_000_000:
        raise ValueError("Subscription too large.")
    content = body.decode("utf-8-sig").strip()
    if content.startswith("ss://"):
        return shadowsocks_nodes(line.strip() for line in content.splitlines() if line.strip())
    data = yaml.safe_load(content)
    nodes = {}
    for node in data.get("proxies", []) if isinstance(data, dict) else []:
        name = node["name"]
        if not isinstance(name, str) or not name or name in nodes or not node.get("server"):
            raise ValueError("Expected unique named proxy servers.")
        nodes[name] = node
    if not nodes:
        raise ValueError("Expected Clash YAML or Shadowsocks links.")
    return nodes


def configuration(nodes, selection, port, upstream=None):
    names = [selection] if selection else list(nodes)
    proxies = []
    for name in names:
        entry = nodes[name].copy()
        entry.pop("dialer-proxy", None)
        if upstream:
            entry["dialer-proxy"] = "ScannerEntry"
        proxies.append(entry)
    if upstream:
        proxies.append(dict(name="ScannerEntry", type="socks5", server="127.0.0.1", port=upstream, udp=True))
    config = {"mixed-port": port, "allow-lan": False, "proxies": proxies,
              "rules": ["MATCH," + (selection or "ScannerFastest")]}
    if not selection:
        config["proxy-groups"] = [{"name": "ScannerFastest", "type": "url-test",
                                   "proxies": names, "interval": 300, "lazy": False,
                                   "url": "https://www.gstatic.com/generate_204", "tolerance": 0}]
    return config


class Mihomo:
    def __init__(self, app):
        self.app = app
        self.nodes = {}
        self.running = {}
        self.tun_active = False
        self.timer = None
        tab = ttk.Frame(app.notebook, padding=18)
        app.notebook.insert(app.about_tab, tab, text="Mihomo")
        tab.columnconfigure(1, weight=1)
        self.url = tk.StringVar()
        self.interval = tk.StringVar(value="Off")
        self.port = tk.StringVar(value="7890")
        self.status = tk.StringVar()
        self.auto = tk.BooleanVar()
        self.chain_enabled = tk.BooleanVar(value=False)
        self.exit = tk.StringVar(value="Lowest ping")
        self.active = tk.StringVar()
        for row, label in enumerate(["Subscription URL", "Refresh (hours)", "Connection", "Local mixed port"]):
            ttk.Label(tab, text=label).grid(row=row, column=0, sticky="w", pady=10, padx=6)
        ttk.Entry(tab, textvariable=self.url).grid(row=0, column=1, sticky="ew")
        self.fetch = ttk.Button(tab, text="Update now", command=self.update)
        self.fetch.grid(row=0, column=2)
        interval = ttk.Combobox(tab, textvariable=self.interval, state="readonly", values=INTERVALS)
        interval.grid(row=1, column=1, sticky="w")
        interval.bind("<<ComboboxSelected>>", self.schedule)
        self.choice = ttk.Combobox(tab, state="readonly")
        self.choice.grid(row=2, column=1, sticky="ew")
        ttk.Checkbutton(tab, text="Lowest ping", variable=self.auto,
                        command=self.toggle).grid(row=2, column=2)
        ttk.Entry(tab, textvariable=self.port, width=10).grid(row=3, column=1, sticky="w")
        ttk.Button(tab, style="Accent.TButton", text="Connect standalone", command=self.connect).grid(row=4,column=1,sticky="w")
        ttk.Button(tab, text="Stop standalone", command=lambda: self.stop("Standalone")).grid(row=4,column=2)
        ttk.Label(tab, textvariable=self.status).grid(row=5,columnspan=3,pady=15)
        ttk.Label(tab, textvariable=self.active).grid(row=6,columnspan=3)
        self.build_results(tab)
        self.drain()
        self.watch()
        self.app.after_idle(self.restore)

    def build_results(self, tab):
        self.events = queue.SimpleQueue()
        self.cancel = threading.Event()
        self.testing = False
        self.delays = {}
        self.rows = {}
        self.sort_key = None
        self.reverse = False
        self.progress = tk.StringVar()
        bar = ttk.Frame(tab)
        bar.grid(row=7, columnspan=3, sticky="ew", pady=6)
        self.test_button = ttk.Button(bar, style="Accent.TButton", text="Ping all", command=self.ping_all, state="disabled")
        self.test_button.pack(side="left")
        ttk.Button(bar, text="Use standalone", command=self.pick).pack(side="left", padx=(8, 0))
        self.use_exit = ttk.Button(bar, text="Use as Xray exit", command=self.select_exit)
        self.use_exit.pack(side="left", padx=8)
        ttk.Label(bar, textvariable=self.progress).pack(side="left")
        ttk.Button(bar, text="Clear log", command=self.clear_log).pack(side="right")
        tab.rowconfigure(8, weight=3)
        tab.rowconfigure(9, weight=2)
        frame = ttk.Frame(tab)
        frame.grid(row=8, columnspan=3, sticky="nsew")
        self.table = ttk.Treeview(frame, columns=("name", "ping"), show="headings", selectmode="browse", height=6)
        self.table.column("name", width=220)
        self.table.column("ping", width=145, stretch=False, anchor="center")
        self.table.heading("name", text="Connection", command=lambda: self.sort_by("name"))
        self.table.heading("ping", text="Ping (ms)", command=lambda: self.sort_by("ping"))
        scroll = ttk.Scrollbar(frame, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", self.pick)
        console = ttk.LabelFrame(tab, text="Mihomo log")
        console.grid(row=9, columnspan=3, sticky="nsew", pady=(8, 0))
        self.console = tk.Text(console, height=5, state="disabled", wrap="word")
        scroll = ttk.Scrollbar(console, command=self.console.yview)
        self.console.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.console.pack(fill="both", expand=True)
        self.status.trace_add("write", lambda *_: self.log(self.status.get()))

    def clear_log(self):
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")

    def log(self, message):
        self.console.configure(state="normal")
        self.console.insert("end", message + "\n")
        self.console.delete("1.0", "end-1002lines")
        self.console.see("end")
        self.console.configure(state="disabled")

    def pick(self, event=None):
        selected = self.table.selection()
        if selected:
            self.choice.set(self.table.item(selected[0], "values")[0])
            self.auto.set(False)
            self.toggle()

    def select_exit(self):
        if not self.table.selection():
            self.status.set("Select a connection in the table first.")
            return
        name = self.table.item(self.table.selection()[0], "values")[0]
        self.exit.set("Exit · " + name)
        self.chain_enabled.set(True)
        self.app.notebook.select(self.app.runner_tab)

    def sort_by(self, key):
        self.reverse = not self.reverse if self.sort_key == key else False
        self.sort_key = key
        self.order()

    def order(self):
        names = list(self.nodes)
        if self.sort_key in (None, "ping"):
            good = [name for name in names if self.delays.get(name) is not None]
            names = sorted(good, key=self.delays.get, reverse=self.reverse) + [
                name for name in names if self.delays.get(name) is None]
        else:
            names.sort(key=str.casefold, reverse=self.reverse)
        for i, name in enumerate(names):
            self.table.move(self.rows[name], "", i)
        for key, label in (("name", "Connection"), ("ping", "Ping (ms)")):
            arrow = (" ▼" if self.reverse else " ▲") if key == self.sort_key else ""
            self.table.heading(key, text=label + arrow)
        self.combo.configure(values=["Lowest ping"] + ["Exit · " + name for name in names])
        self.choice.configure(values=names)

    def ping_all(self):
        if self.testing:
            self.cancel.set()
            self.test_button.configure(state="disabled")
            return
        upstream = self.running["Chain"][4] if "Chain" in self.running else None
        config = configuration(self.nodes, None, 0, upstream)
        del config["proxy-groups"]
        config["rules"] = ["MATCH,REJECT"]
        self.testing = True
        self.cancel.clear()
        self.delays.clear()
        self.test_button.configure(text="Cancel")
        self.fetch.configure(state="disabled")
        self.route = "Via Xray" if upstream else "Direct"
        self.progress.set(f"{self.route} · 0/{len(self.nodes)}")
        self.log(f"{self.route} · Testing {len(self.nodes)} connections against {TEST_URL}")
        self.sort_key = "ping"
        self.reverse = False
        for row in self.rows.values():
            self.table.set(row, "ping", "…")
        threading.Thread(target=measure, args=(config, list(self.nodes), self.events, self.cancel), daemon=True).start()

    def drain(self):
        for _ in range(200):
            if self.events.empty():
                break
            kind, *values = self.events.get()
            if kind == "log":
                self.log(values[0])
            elif kind == "result":
                name, delay = values
                self.delays[name] = delay
                self.table.set(self.rows[name], "ping", delay if delay is not None else "Failed")
                self.progress.set(f"{self.route} · {len(self.delays)}/{len(self.nodes)}")
            elif kind == "done":
                self.testing = False
                self.fetch.configure(state="normal")
                self.test_button.configure(text="Ping all", state="normal")
                for name in self.nodes.keys() - self.delays.keys():
                    self.table.set(self.rows[name], "ping", "—")
                self.order()
                count = sum(value is not None for value in self.delays.values())
                summary = f"{self.route} · {count} of {len(self.nodes)} connections responded."
                if self.cancel.is_set():
                    summary = "Cancelled · " + summary
                self.progress.set(summary)
                self.log(summary)
        self.app.after(100, self.drain)


    def restore(self):
        saved = load_preferences(PREFERENCES)
        self.url.set(saved.get("url", ""))
        if saved.get("interval") in INTERVALS:
            self.interval.set(saved["interval"])
        self.choice.set(saved.get("connection", ""))
        self.auto.set(saved.get("auto") == "on")
        self.toggle()
        previous = saved.get("exit", "Off")
        self.chain_enabled.set(saved.get("chain_enabled", "off" if previous == "Off" else "on") == "on")
        self.exit.set("Lowest ping" if previous == "Off" else previous)
        if self.url.get():
            self.update()

    def save(self):
        save_preferences(PREFERENCES, {
            "url": self.url.get().strip(),
            "interval": self.interval.get(),
            "connection": self.choice.get(),
            "auto": "on" if self.auto.get() else "off",
            "exit": self.exit.get(),
            "chain_enabled": "on" if self.chain_enabled.get() else "off",
        })

    def toggle(self):
        self.choice.configure(state="disabled" if self.auto.get() else "readonly")

    def schedule(self, event=None):
        if self.timer:
            self.app.after_cancel(self.timer)
        self.timer = None
        if self.interval.get() != "Off":
            self.timer = self.app.after(int(self.interval.get()) * 3600000, self.update)

    def update(self):
        self.schedule()
        if self.testing:
            self.app.after(1000, self.update)
            return
        if self.fetch.instate(["disabled"]):
            return
        self.test_button.configure(state="disabled")
        self.fetch.configure(state="disabled")
        self.status.set("Loading…")
        url = self.url.get().strip()

        def worker():
            try:
                result = subscription(url)
            except Exception as error:
                result = type(error).__name__
            self.app.after(0, self.loaded, result, url)

        threading.Thread(target=worker, daemon=True).start()

    def loaded(self, result, url):
        self.fetch.configure(state="normal")
        if self.nodes:
            self.test_button.configure(state="normal")
        if url != self.url.get().strip() or isinstance(result, str):
            self.status.set(f"Update failed ({result if isinstance(result, str) else 'URL changed'}). Check the subscription link.")
            return
        self.nodes = result
        self.delays.clear()
        self.progress.set("")
        self.table.delete(*self.table.get_children())
        self.rows = {name: self.table.insert("", "end", values=(name, "—")) for name in result}
        self.test_button.configure(state="normal")
        self.choice.configure(values=list(result))
        if self.choice.get() not in result:
            self.choice.current(0)
        exits = ["Lowest ping"] + ["Exit · " + name for name in result]
        self.combo.configure(values=exits)
        if self.exit.get() not in exits:
            self.chain_enabled.set(False)
            self.exit.set("Lowest ping")
        self.status.set(f"{len(result)} connections loaded")
        for role, (_, _, selection, port, upstream, listen) in list(self.running.items()):
            if role == "Chain" and self.tun_active:
                continue
            if selection and selection not in result:
                self.status.set("Active connection removed from subscription. Reconnect to change it.")
                continue
            try:
                self.start(role, selection, port, upstream, listen)
            except Exception as error:
                self.status.set(str(error))

    def connect(self):
        try:
            self.start("Standalone", None if self.auto.get() else self.choice.get(), int(self.port.get()))
        except Exception as error:
            messagebox.showerror("Mihomo", str(error))

    def start_tun(self, config, ip):
        import ctypes
        import ipaddress
        import sys

        if sys.platform != "win32" or not ctypes.windll.shell32.IsUserAnAdmin():
            raise ValueError("Run the app as administrator on Windows for TUN mode.")
        endpoint = ipaddress.ip_address(ip)
        if self.chain_enabled.get():
            self.chain(config, endpoint)
            return
        port = config["inbounds"][0]["port"]
        tunnel = {
            "mode": "rule",
            "rules": ["MATCH,Xray"],
            "proxies": [{"name": "Xray", "type": "socks5", "server": "127.0.0.1",
                         "port": port, "udp": True}],
        }
        self.enable_tun(tunnel, endpoint, "Xray")
        self.launch_core("Chain", "TUN", port, None, None, tunnel)

    @staticmethod
    def enable_tun(config, endpoint, target):
        config.update({
            "ipv6": True,
            "tun": {
                "enable": True,
                "stack": "mixed",
                "auto-route": True,
                "auto-detect-interface": True,
                "strict-route": True,
                "route-exclude-address": [f"{endpoint}/{endpoint.max_prefixlen}"],
                "dns-hijack": ["any:53", "tcp://any:53"],
            },
            "dns": {"enable": True, "ipv6": True, "enhanced-mode": "fake-ip",
                    "nameserver": [f"1.1.1.1#{target}"]},
        })

    def chain(self, config, endpoint=None):
        if not self.chain_enabled.get():
            return
        inbound = config["inbounds"][0]
        port = inbound["port"]
        internal = free_port()
        if internal == port:
            raise ValueError("Retry with another port")
        listen = inbound['listen']
        inbound.update(port=internal, listen="127.0.0.1")
        self.start("Chain", self.exit.get().removeprefix("Exit · ") if self.exit.get() != "Lowest ping" else None,
                   port, internal, listen, endpoint)

    def start(self, role, selection, port, upstream=None, listen=None, endpoint=None):
        if not self.nodes or not 1 <= port <= 65535:
            raise ValueError("Load a subscription and choose a valid port.")
        config = configuration(self.nodes, selection, port, upstream)
        if endpoint is not None:
            self.enable_tun(config, endpoint, selection or "ScannerFastest")
        if listen == "0.0.0.0":
            config["allow-lan"] = True
        self.launch_core(role, selection, port, upstream, listen, config)

    def launch_core(self, role, selection, port, upstream, listen, config):
        directory = tempfile.TemporaryDirectory()
        try:
            proc = launch(directory.name, config, role, self.events, before_start=lambda: self.stop(role))
            self.log(f"{role} started on port {port} · {selection or 'Lowest ping'}")
            if role == "Chain":
                self.tun_active = "tun" in config
            self.running[role] = proc, directory, selection, port, upstream, listen
        except Exception:
            directory.cleanup()
            raise

    def stop(self, role):
        if role == "Chain" and self.testing and role in self.running:
            self.cancel.set()
        if role in self.running:
            if role == "Chain":
                self.tun_active = False
            proc, directory, *_ = self.running.pop(role)
            self.log(f"{role} stopped")
            proc.kill()
            proc.wait()
            directory.cleanup()

    def watch(self):
        self.use_exit.configure(state="disabled" if self.app.runner_process is not None else "normal")
        for role, item in list(self.running.items()):
            if item[0].poll() is not None:
                self.stop(role)
                self.status.set(f"{role} Mihomo exited. Check the port and subscription.")
                if role == "Chain":
                    self.app.stop_xray_runner()
        self.active.set("   |   ".join(f"{role} · {name or 'Lowest ping'} · 127.0.0.1:{port}"
                                    for role, (_, _, name, port, _, _) in self.running.items()) or "Disconnected")
        self.app.after(500, self.watch)
