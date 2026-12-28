#!/usr/bin/env python3
"""Small, ingress-only RustDesk status and remote-access controller."""

from __future__ import annotations

import json
import logging
import os
import signal
import socket
import stat
import sqlite3
import subprocess
import sys
import tempfile
import threading
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

DATA_DIR = "/data"
DATABASE = os.path.join(DATA_DIR, "db_v2.sqlite3")
PUBLIC_KEY = os.path.join(DATA_DIR, "id_ed25519.pub")
ACCESS_STATE = os.path.join(DATA_DIR, "remote_access")
LOG_DIR = os.path.join(DATA_DIR, "logs")
INGRESS_PORT = 8099
INGRESS_PROXY = "172.30.32.2"
MAX_CLIENTS = 500
ONLINE_BATCH_SIZE = 100
ONLINE_PORT = 21115
LOG_MAX_BYTES = 1_048_576
LOG_BACKUPS = 4
MAX_LOG_LINES = 200
MAX_LOG_LINE_CHARS = 4096


def log_path(source: str) -> str:
    if source == "panel":
        return os.path.join(LOG_DIR, "panel-audit.jsonl")
    if source in ("hbbs", "hbbr"):
        return os.path.join(LOG_DIR, f"{source}.log")
    raise ValueError("Unknown log source")


def ensure_log_directory() -> None:
    try:
        os.mkdir(LOG_DIR, 0o700)
    except FileExistsError:
        pass
    metadata = os.lstat(LOG_DIR)
    if not stat.S_ISDIR(metadata.st_mode):
        raise OSError("Log directory is not a directory")
    if stat.S_IMODE(metadata.st_mode) != 0o700:
        os.chmod(LOG_DIR, 0o700)


HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title>RustDesk Server</title>
  <style>
    :root { color-scheme: light dark; font: 16px/1.5 system-ui, sans-serif; }
    body { margin: 0; background: #10151d; color: #edf2f7; }
    main { width: min(100% - 2rem, 58rem); margin: 1rem auto 3rem; }
    h1 { font-size: 1.6rem; margin: .3rem 0 1rem; }
    h2 { font-size: 1.1rem; margin: 0 0 .7rem; }
    .card { margin: 1rem 0; padding: 1rem; border: 1px solid #344154;
      border-radius: .8rem; background: #19212c; }
    .row { display: flex; align-items: center; justify-content: space-between;
      gap: 1rem; flex-wrap: wrap; }
    .muted { color: #aab7c8; font-size: .92rem; }
    .state { font-weight: 700; }
    button { min-height: 2.75rem; padding: .55rem .9rem; border: 0;
      border-radius: .55rem; color: #10151d; background: #9dd7ff;
      font: inherit; font-weight: 700; cursor: pointer; }
    button:disabled { opacity: .55; cursor: wait; }
    select { min-height: 2.75rem; padding: .45rem .65rem; border: 1px solid #536277;
      border-radius: .55rem; color: inherit; background: #0e141c; font: inherit; }
    #toggle.closed { background: #ffb4a9; }
    #public-key { display: block; overflow-wrap: anywhere; white-space: pre-wrap;
      padding: .8rem; margin: .6rem 0; border-radius: .5rem;
      background: #0e141c; user-select: all; }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; text-align: left; }
    th, td { padding: .6rem .4rem; border-bottom: 1px solid #344154; }
    th:last-child, td:last-child { text-align: right; }
    .online { color: #72e3a0; font-weight: 700; }
    .offline { color: #aab7c8; }
    .unknown { color: #ffd27d; }
    #log-output { max-height: 24rem; overflow: auto; padding: .8rem;
      border-radius: .5rem; background: #0e141c; white-space: pre-wrap;
      overflow-wrap: anywhere; font: .82rem/1.45 ui-monospace, monospace; }
    #notice { min-height: 1.5em; }
    @media (min-width: 42rem) {
      main { margin-top: 2rem; }
      .card { padding: 1.25rem; }
    }
  </style>
</head>
<body>
  <main>
    <h1>RustDesk Server</h1>
    <section class="card" aria-labelledby="remote-heading">
      <div class="row">
        <div>
          <h2 id="remote-heading">Remote access</h2>
          <div id="remote-state" class="state">Loading…</div>
          <div id="service-state" class="muted"></div>
        </div>
        <button id="toggle" type="button" disabled>Loading…</button>
      </div>
      <p class="muted">Closing access stops the RustDesk ID and relay services.
        Home Assistant’s port mappings stay configured, but these services no
        longer listen. Existing remote sessions are interrupted.</p>
    </section>

    <section class="card" aria-labelledby="key-heading">
      <div class="row">
        <h2 id="key-heading">Public server key</h2>
        <button id="copy-key" type="button" disabled>Copy key</button>
      </div>
      <code id="public-key">Waiting for RustDesk to create the public key…</code>
      <div class="muted">Only the public key is shown here. Never share the
        private key from the app data directory.</div>
    </section>

    <section class="card" aria-labelledby="clients-heading">
      <div class="row">
        <h2 id="clients-heading">Registered clients</h2>
        <button id="refresh" type="button">Refresh</button>
      </div>
      <p id="client-summary" class="muted">Loading client status…</p>
      <div class="table-wrap">
        <table>
          <thead><tr><th scope="col">RustDesk ID</th><th scope="col">Status</th></tr></thead>
          <tbody id="clients"></tbody>
        </table>
      </div>
      <p id="online-note" class="muted"></p>
    </section>
    <section class="card" aria-labelledby="logs-heading">
      <div class="row">
        <h2 id="logs-heading">Audit and server logs</h2>
        <button id="refresh-logs" type="button">Refresh logs</button>
      </div>
      <div class="row">
        <label for="log-source">Log source</label>
        <select id="log-source">
          <option value="panel">Panel access actions</option>
          <option value="hbbs">RustDesk ID service (hbbs)</option>
          <option value="hbbr">RustDesk relay service (hbbr)</option>
        </select>
      </div>
      <p id="log-summary" class="muted">Loading recent events…</p>
      <pre id="log-output" aria-live="polite"></pre>
      <p class="muted">Server logs record only events RustDesk observes; direct
        peer-to-peer sessions may not appear. Client IDs and IP addresses may be
        included.</p>
    </section>
    <p id="notice" class="muted" role="status" aria-live="polite"></p>
  </main>
  <script>
    const remoteState = document.querySelector("#remote-state");
    const serviceState = document.querySelector("#service-state");
    const toggle = document.querySelector("#toggle");
    const publicKey = document.querySelector("#public-key");
    const copyKey = document.querySelector("#copy-key");
    const clients = document.querySelector("#clients");
    const summary = document.querySelector("#client-summary");
    const onlineNote = document.querySelector("#online-note");
    const logSource = document.querySelector("#log-source");
    const logSummary = document.querySelector("#log-summary");
    const logOutput = document.querySelector("#log-output");
    const notice = document.querySelector("#notice");
    let currentEnabled = true;

    async function loadStatus() {
      try {
        const response = await fetch("api/status", { cache: "no-store" });
        if (!response.ok) throw new Error("Status request failed.");
        const data = await response.json();
        currentEnabled = data.remote_access;
        remoteState.textContent = currentEnabled ? "Open" : "Closed";
        serviceState.textContent =
          `ID service: ${data.services.hbbs ? "running" : "stopped"} · ` +
          `Relay service: ${data.services.hbbr ? "running" : "stopped"}`;
        toggle.textContent = currentEnabled ? "Close remote access" : "Open remote access";
        toggle.classList.toggle("closed", currentEnabled);
        toggle.disabled = false;

        if (data.public_key) {
          publicKey.textContent = data.public_key;
          copyKey.disabled = false;
        } else {
          publicKey.textContent = "The public key is not available yet.";
          copyKey.disabled = true;
        }

        clients.replaceChildren();
        for (const client of data.clients) {
          const row = document.createElement("tr");
          const id = document.createElement("td");
          const presence = document.createElement("td");
          id.textContent = client.id;
          if (client.online === true) {
            presence.textContent = "Online";
            presence.className = "online";
          } else if (client.online === false) {
            presence.textContent = "Offline";
            presence.className = "offline";
          } else {
            presence.textContent = "Unknown";
            presence.className = "unknown";
          }
          row.append(id, presence);
          clients.append(row);
        }
        summary.textContent = data.clients.length
          ? `${data.clients.length} registered client${data.clients.length === 1 ? "" : "s"}` +
            (data.clients_truncated ? " (showing the first 500)" : "")
          : (data.clients_error || "No clients have registered yet.");
        onlineNote.textContent = data.online_error
          ? data.online_error
          : (data.checked_at ? `Online status checked ${data.checked_at}.` : "");
        notice.textContent = "";
      } catch (error) {
        notice.textContent = "Could not load RustDesk status. Try refreshing.";
      }
    }

    async function loadLogs() {
      logSummary.textContent = "Loading recent events…";
      try {
        const response = await fetch(
          `api/logs?source=${encodeURIComponent(logSource.value)}&limit=200`,
          { cache: "no-store" }
        );
        if (!response.ok) throw new Error("Log request failed.");
        const data = await response.json();
        logOutput.textContent = data.entries.length
          ? data.entries.join("\n")
          : "No retained events.";
        logSummary.textContent =
          `Showing ${data.entries.length} newest line${data.entries.length === 1 ? "" : "s"}.`;
      } catch (error) {
        logOutput.textContent = "";
        logSummary.textContent = "Could not load logs. Try refreshing.";
      }
    }

    toggle.addEventListener("click", async () => {
      const enabled = !currentEnabled;
      const message = enabled
        ? "Open the RustDesk services? They will listen on the configured ports."
        : "Close the RustDesk services? Current remote sessions will be interrupted.";
      if (!window.confirm(message)) return;
      toggle.disabled = true;
      notice.textContent = enabled ? "Opening services…" : "Closing services…";
      try {
        const response = await fetch("api/remote-access", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled })
        });
        if (!response.ok) throw new Error("Toggle request failed.");
        const result = await response.json();
        await loadStatus();
        notice.textContent = result.audit_saved === false
          ? "Remote access changed, but the action audit record was not saved."
          : (enabled ? "Remote access is open." : "Remote access is closed.");
      } catch (error) {
        toggle.disabled = false;
        notice.textContent = "Could not change remote access.";
      }
    });

    copyKey.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(publicKey.textContent);
        notice.textContent = "Public key copied.";
      } catch (error) {
        notice.textContent = "Copy failed. Select the public key text to copy it.";
      }
    });

    document.querySelector("#refresh").addEventListener("click", loadStatus);
    document.querySelector("#refresh-logs").addEventListener("click", loadLogs);
    logSource.addEventListener("change", loadLogs);
    loadStatus();
    loadLogs();
    window.setInterval(loadStatus, 15000);
  </script>
</body>
</html>
"""


def encode_varint(value: int) -> bytes:
    encoded = bytearray()
    while value > 0x7F:
        encoded.append((value & 0x7F) | 0x80)
        value >>= 7
    encoded.append(value)
    return bytes(encoded)


def encode_bytes_field(number: int, value: bytes) -> bytes:
    return encode_varint((number << 3) | 2) + encode_varint(len(value)) + value


def frame_message(message: bytes) -> bytes:
    length = len(message)
    if length <= 0x3F:
        header = bytes((length << 2,))
    elif length <= 0x3FFF:
        header = ((length << 2) | 1).to_bytes(2, "little")
    elif length <= 0x3FFFFF:
        header = ((length << 2) | 2).to_bytes(3, "little")
    else:
        raise ValueError("RustDesk message is too large")
    return header + message


def read_exact(connection: socket.socket, length: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < length:
        chunk = connection.recv(length - len(chunks))
        if not chunk:
            raise ConnectionError("RustDesk closed the status connection")
        chunks.extend(chunk)
    return bytes(chunks)


def read_frame(connection: socket.socket) -> bytes:
    first = read_exact(connection, 1)
    header_length = (first[0] & 0x03) + 1
    header = first + read_exact(connection, header_length - 1)
    length = int.from_bytes(header, "little") >> 2
    if length > 65536:
        raise ValueError("RustDesk response exceeded the status limit")
    return read_exact(connection, length)


def read_varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while offset < len(data) and shift < 70:
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, offset
        shift += 7
    raise ValueError("Invalid protobuf value")


def protobuf_fields(data: bytes):
    offset = 0
    while offset < len(data):
        tag, offset = read_varint(data, offset)
        field_number, wire_type = tag >> 3, tag & 0x07
        if field_number == 0:
            raise ValueError("Invalid protobuf field")
        if wire_type == 0:
            value, offset = read_varint(data, offset)
        elif wire_type == 1:
            end = offset + 8
            if end > len(data):
                raise ValueError("Invalid protobuf field")
            value, offset = data[offset:end], end
        elif wire_type == 2:
            length, offset = read_varint(data, offset)
            end = offset + length
            if end > len(data):
                raise ValueError("Invalid protobuf field")
            value, offset = data[offset:end], end
        elif wire_type == 5:
            end = offset + 4
            if end > len(data):
                raise ValueError("Invalid protobuf field")
            value, offset = data[offset:end], end
        else:
            raise ValueError("Unsupported protobuf field")
        yield field_number, wire_type, value


def decode_online_response(message: bytes) -> bytes:
    for field_number, wire_type, body in protobuf_fields(message):
        if field_number != 24 or wire_type != 2:
            continue
        for nested_number, nested_wire, value in protobuf_fields(body):
            if nested_number == 1 and nested_wire == 2:
                return value
    raise ValueError("RustDesk returned no online status")


def own_container_ip() -> str:
    try:
        for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = result[4][0]
            if not address.startswith("127.") and not address.startswith("169.254."):
                return address
    except OSError:
        pass

    # A UDP connect selects the local route without sending a datagram.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        address = probe.getsockname()[0]
    if address.startswith("127.") or address.startswith("169.254."):
        raise OSError("No non-loopback IPv4 address is available")
    return address


def query_online(client_ids: list[str]) -> dict[str, bool]:
    address = own_container_ip()
    statuses: dict[str, bool] = {}
    for start in range(0, len(client_ids), ONLINE_BATCH_SIZE):
        batch = client_ids[start : start + ONLINE_BATCH_SIZE]
        request = encode_bytes_field(1, b"ha-rustdesk-panel")
        for client_id in batch:
            request += encode_bytes_field(2, client_id.encode("utf-8"))
        message = encode_bytes_field(23, request)
        with socket.create_connection((address, ONLINE_PORT), timeout=2) as connection:
            connection.settimeout(2)
            connection.sendall(frame_message(message))
            states = decode_online_response(read_frame(connection))
        required_length = (len(batch) + 7) // 8
        if len(states) < required_length:
            raise ValueError("RustDesk returned an incomplete online status")
        for index, client_id in enumerate(batch):
            statuses[client_id] = bool(states[index // 8] & (0x80 >> (index % 8)))
    return statuses


def registered_client_ids() -> tuple[list[str], bool, str | None]:
    if not os.path.isfile(DATABASE) or os.path.islink(DATABASE):
        return [], False, None
    try:
        connection = sqlite3.connect(
            f"file:{DATABASE}?mode=ro",
            uri=True,
            timeout=1,
        )
        try:
            rows = connection.execute(
                "SELECT id FROM peer ORDER BY id LIMIT ?",
                (MAX_CLIENTS + 1,),
            ).fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return [], False, "Client database is not available yet."
    ids = [row[0] for row in rows[:MAX_CLIENTS] if isinstance(row[0], str)]
    return ids, len(rows) > MAX_CLIENTS, None


def read_public_key() -> str | None:
    if not os.path.isfile(PUBLIC_KEY) or os.path.islink(PUBLIC_KEY):
        return None
    try:
        with open(PUBLIC_KEY, encoding="utf-8") as key_file:
            key = key_file.read(513).strip()
    except OSError:
        return None
    if not key or len(key) > 512:
        return None
    return key


class RotatingLog:
    def __init__(self, path: str, *, sync: bool = False) -> None:
        self.path = path
        self.sync = sync
        self._lock = threading.Lock()

    def _rotate_if_needed(self, incoming_size: int) -> None:
        try:
            current_size = os.stat(self.path, follow_symlinks=False).st_size
        except FileNotFoundError:
            current_size = 0
        if current_size == 0 or current_size + incoming_size <= LOG_MAX_BYTES:
            return

        for index in range(LOG_BACKUPS, 0, -1):
            source = self.path if index == 1 else f"{self.path}.{index - 1}"
            destination = f"{self.path}.{index}"
            if not os.path.lexists(source):
                continue
            if index == LOG_BACKUPS and os.path.lexists(destination):
                os.unlink(destination)
            os.replace(source, destination)

    def append(self, data: bytes) -> None:
        if not data:
            return
        with self._lock:
            ensure_log_directory()
            self._rotate_if_needed(len(data))
            flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
            flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(self.path, flags, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                    raise OSError("Log path is not a regular file")
                offset = 0
                while offset < len(data):
                    offset += os.write(descriptor, data[offset:])
                if self.sync:
                    os.fsync(descriptor)
            finally:
                os.close(descriptor)


def read_log_tail(source: str, limit: int) -> list[str]:
    path = log_path(source)
    if os.path.islink(LOG_DIR) or not os.path.isdir(LOG_DIR):
        return []

    lines: deque[str] = deque(maxlen=limit)
    paths = [f"{path}.{index}" for index in range(LOG_BACKUPS, 0, -1)]
    paths.append(path)
    for candidate in paths:
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(candidate, flags)
        except (FileNotFoundError, OSError):
            continue
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                continue
            with os.fdopen(descriptor, "rb", closefd=False) as log_file:
                for raw_line in log_file:
                    line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    if len(line) > MAX_LOG_LINE_CHARS:
                        line = line[:MAX_LOG_LINE_CHARS] + " … [line truncated]"
                    lines.append(line)
        finally:
            os.close(descriptor)
    return list(lines)


class RustDeskController:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._shutdown = threading.Event()
        self._children: dict[str, subprocess.Popen | None] = {}
        self._log_writers = {
            name: RotatingLog(log_path(name))
            for name in ("hbbs", "hbbr")
        }
        self._audit_log = RotatingLog(log_path("panel"), sync=True)
        self._log_threads: dict[str, threading.Thread] = {}
        if not os.path.lexists(ACCESS_STATE):
            self._write_enabled(True)
        self._enabled = self._read_enabled()

    @staticmethod
    def _read_enabled() -> bool:
        try:
            if os.path.islink(ACCESS_STATE):
                return False
            with open(ACCESS_STATE, encoding="ascii") as state_file:
                state = state_file.read(16).strip()
        except OSError:
            return False
        if state == "open":
            return True
        if state == "closed":
            return False
        return False

    @staticmethod
    def _write_enabled(enabled: bool) -> None:
        descriptor, temporary = tempfile.mkstemp(prefix=".remote_access.", dir=DATA_DIR)
        try:
            with os.fdopen(descriptor, "w", encoding="ascii") as state_file:
                state_file.write("open\n" if enabled else "closed\n")
                state_file.flush()
                os.fsync(state_file.fileno())
            os.replace(temporary, ACCESS_STATE)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    @staticmethod
    def _relay_args() -> list[str]:
        try:
            with open(os.path.join(DATA_DIR, "options.json"), encoding="utf-8") as options_file:
                options = json.load(options_file)
        except (OSError, ValueError):
            return []
        relay = options.get("relay") if isinstance(options, dict) else None
        if isinstance(relay, str) and relay.strip():
            return ["-r", relay.strip()]
        return []

    def _start(self, name: str) -> None:
        if name == "hbbs":
            command = ["/opt/rustdesk-server/hbbs", "-k", "_", *self._relay_args()]
        else:
            command = ["/opt/rustdesk-server/hbbr", "-k", "_"]
        logging.info("Starting RustDesk %s", name)
        process = subprocess.Popen(
            command,
            cwd=DATA_DIR,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": DATA_DIR},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            close_fds=True,
            start_new_session=True,
        )
        self._children[name] = process
        reader = threading.Thread(
            target=self._capture_output,
            args=(name, process),
            name=f"rustdesk-{name}-log",
            daemon=True,
        )
        self._log_threads[name] = reader
        reader.start()

    def _capture_output(self, name: str, process: subprocess.Popen) -> None:
        stream = process.stdout
        if stream is None:
            return
        writer = self._log_writers[name]
        logging_failed = False
        try:
            while True:
                chunk = stream.read1(65536)
                if not chunk:
                    break
                if logging_failed:
                    pass
                else:
                    try:
                        writer.append(chunk)
                    except OSError:
                        logging.exception("Could not persist RustDesk %s logs", name)
                        logging_failed = True
                console = getattr(sys.stdout, "buffer", None)
                if console is not None:
                    try:
                        console.write(chunk)
                        console.flush()
                    except OSError:
                        pass
        except OSError:
            logging.exception("Could not read RustDesk %s output", name)
        finally:
            stream.close()

    def _stop(self, process: subprocess.Popen | None, name: str) -> None:
        if process is None:
            return
        if process.poll() is None:
            logging.info("Stopping RustDesk %s", name)
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        reader = self._log_threads.get(name)
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=2)
            if not reader.is_alive():
                self._log_threads.pop(name, None)

    def _reconcile(self) -> None:
        with self._lock:
            for name in ("hbbs", "hbbr"):
                process = self._children.get(name)
                running = process is not None and process.poll() is None
                if self._enabled and not running:
                    if process is not None:
                        logging.warning("RustDesk %s exited; restarting it", name)
                    self._start(name)
                elif not self._enabled and running:
                    self._stop(process, name)
                    self._children[name] = None

    def monitor(self) -> None:
        while not self._shutdown.wait(1):
            try:
                self._reconcile()
            except OSError:
                logging.exception("Could not reconcile RustDesk services")

    def set_enabled(self, enabled: bool) -> bool:
        with self._lock:
            if enabled == self._enabled:
                return False
            self._write_enabled(enabled)
            self._enabled = enabled
        self._reconcile()
        return True

    def record_access_event(self, actor_id: str, enabled: bool, result: str) -> bool:
        safe_actor_id = "".join(
            character if character.isprintable() else "_"
            for character in actor_id.strip()[:128]
        )
        event = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": "remote_access",
            "actor_id": safe_actor_id,
            "requested_state": "open" if enabled else "closed",
            "result": result,
        }
        try:
            payload = (json.dumps(event, separators=(",", ":")) + "\n").encode("utf-8")
            self._audit_log.append(payload)
            return True
        except OSError:
            logging.exception("Could not persist remote-access audit event")
            return False

    @staticmethod
    def logs(source: str, limit: int) -> list[str]:
        return read_log_tail(source, limit)

    def status(self) -> dict:
        with self._lock:
            enabled = self._enabled
            services = {
                name: process is not None and process.poll() is None
                for name, process in self._children.items()
            }
        for name in ("hbbs", "hbbr"):
            services.setdefault(name, False)

        ids, truncated, clients_error = registered_client_ids()
        online_error = None
        online: dict[str, bool] = {}
        checked_at = None
        if ids and not enabled:
            online_error = "Online status is unavailable while remote access is closed."
        elif ids:
            try:
                online = query_online(ids)
                checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            except (OSError, ValueError, ConnectionError):
                online_error = "Could not query live status from hbbs."

        return {
            "remote_access": enabled,
            "services": services,
            "public_key": read_public_key(),
            "clients": [{"id": client_id, "online": online.get(client_id)} for client_id in ids],
            "clients_truncated": truncated,
            "clients_error": clients_error,
            "online_error": online_error,
            "checked_at": checked_at,
        }

    def shutdown(self) -> None:
        self._shutdown.set()
        with self._lock:
            for name, process in self._children.items():
                if process is not None:
                    self._stop(process, name)
            self._children.clear()


class PanelHandler(BaseHTTPRequestHandler):
    controller: RustDeskController

    def log_message(self, format_string: str, *args) -> None:
        logging.info("Ingress request: %s", format_string % args)

    def _authorized_ingress(self) -> bool:
        return (
            self.client_address[0] == INGRESS_PROXY
            and bool(self.headers.get("X-Remote-User-Id"))
        )

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'; connect-src 'self'; "
            "base-uri 'none'; frame-ancestors 'self'",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if not self._authorized_ingress():
            self._send(403, b"Forbidden", "text/plain; charset=utf-8")
            return
        request = urlsplit(self.path)
        path = request.path.rstrip("/") or "/"
        if path == "/":
            self._send(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/status":
            body = json.dumps(self.controller.status(), separators=(",", ":")).encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8")
        elif path == "/api/logs":
            query = parse_qs(request.query, keep_blank_values=True)
            source = query.get("source", ["panel"])[0]
            limit_text = query.get("limit", ["100"])[0]
            if source not in ("panel", "hbbs", "hbbr"):
                self._send(400, b"Invalid log source", "text/plain; charset=utf-8")
                return
            try:
                limit = int(limit_text)
            except ValueError:
                self._send(400, b"Invalid log limit", "text/plain; charset=utf-8")
                return
            if not 1 <= limit <= MAX_LOG_LINES:
                self._send(400, b"Invalid log limit", "text/plain; charset=utf-8")
                return
            body = json.dumps(
                {"source": source, "entries": self.controller.logs(source, limit)},
                separators=(",", ":"),
            ).encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8")
        else:
            self._send(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:
        if not self._authorized_ingress():
            self._send(403, b"Forbidden", "text/plain; charset=utf-8")
            return
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin", "")
        if not host or not origin or urlsplit(origin).netloc.lower() != host:
            self._send(403, b"Forbidden", "text/plain; charset=utf-8")
            return
        if (urlsplit(self.path).path.rstrip("/") or "/") != "/api/remote-access":
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 1024:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(length))
        except (ValueError, json.JSONDecodeError):
            self._send(400, b"Invalid request", "text/plain; charset=utf-8")
            return
        enabled = payload.get("enabled") if isinstance(payload, dict) else None
        if not isinstance(enabled, bool):
            self._send(400, b"Invalid request", "text/plain; charset=utf-8")
            return
        try:
            changed = self.controller.set_enabled(enabled)
        except OSError:
            audit_saved = self.controller.record_access_event(
                self.headers.get("X-Remote-User-Id", ""),
                enabled,
                "error",
            )
            logging.exception("Could not update remote-access state")
            body = json.dumps(
                {"saved": False, "audit_saved": audit_saved},
                separators=(",", ":"),
            ).encode("utf-8")
            self._send(500, body, "application/json; charset=utf-8")
            return
        audit_saved = self.controller.record_access_event(
            self.headers.get("X-Remote-User-Id", ""),
            enabled,
            "changed" if changed else "unchanged",
        )
        body = json.dumps(
            {"saved": True, "audit_saved": audit_saved},
            separators=(",", ":"),
        ).encode("utf-8")
        self._send(200, body, "application/json; charset=utf-8")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    controller = RustDeskController()
    handler = type("BoundPanelHandler", (PanelHandler,), {"controller": controller})
    server = ThreadingHTTPServer(("0.0.0.0", INGRESS_PORT), handler)
    server.daemon_threads = True
    monitor = threading.Thread(target=controller.monitor, name="rustdesk-monitor", daemon=True)
    monitor.start()

    def stop_server(_signum, _frame) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop_server)
    signal.signal(signal.SIGINT, stop_server)
    logging.info("RustDesk management panel listening on ingress port %s", INGRESS_PORT)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        controller.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
