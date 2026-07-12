"""
Wi-Fi + collector logger for the canary.
Robust to homelab IP changes (DHCP) via:
  1. cached last-known address (saved across reboots)
  2. mDNS hostname (homelab.local) — primary discovery
  3. fallback IPs from config — last resort
"""
import time
import socket
import network

import wifi_config as W
import config as C

try:
    import urequests as requests
except ImportError:
    import requests

CACHE_FILE = "last_collector.txt"

_wlan = None
_cached_host = None  # in-memory cache to avoid disk hits every post


def _log(*args):
    print("[logger]", *args)


# ---------------- Wi-Fi ----------------
def connect_wifi(timeout_s=20):
    global _wlan
    if _wlan is None:
        _wlan = network.WLAN(network.STA_IF)
    _wlan.active(True)
    if _wlan.isconnected():
        return _wlan.ifconfig()[0]
    _log("connecting to", W.SSID)
    _wlan.connect(W.SSID, W.PASSWORD)
    deadline = time.ticks_add(time.ticks_ms(), timeout_s * 1000)
    while not _wlan.isconnected():
        if time.ticks_diff(deadline, time.ticks_ms()) <= 0:
            raise OSError("wifi connect timeout")
        time.sleep_ms(250)
    ip = _wlan.ifconfig()[0]
    _log("wifi ok ip=", ip)
    return ip


def wifi_ok():
    return _wlan is not None and _wlan.isconnected()


# ---------------- Collector resolution ----------------
def _save_cache(host):
    global _cached_host
    _cached_host = host
    try:
        with open(CACHE_FILE, "w") as f:
            f.write(host)
    except OSError:
        pass


def _load_cache():
    global _cached_host
    if _cached_host:
        return _cached_host
    try:
        with open(CACHE_FILE) as f:
            _cached_host = f.read().strip() or None
    except OSError:
        _cached_host = None
    return _cached_host


def _tcp_probe(host, port, timeout=2):
    """Quick TCP-connect check to verify host:port is reachable."""
    try:
        addr = socket.getaddrinfo(host, port)[0][-1]
        s = socket.socket()
        s.settimeout(timeout)
        s.connect(addr)
        s.close()
        return True
    except Exception:
        return False


def resolve_collector(force_refresh=False):
    """Return (host_string, port) of the collector or (None, port).

    The cached last-known host is trusted without probing — the POST itself
    validates it, and a POST failure invalidates the cache so the next
    attempt re-resolves with force_refresh. Probing happens only when there
    is no cache or on force_refresh.
    """
    port = C.COLLECTOR_PORT
    if not force_refresh:
        c = _load_cache()
        if c:
            return c, port

    candidates = []
    for h in C.COLLECTOR_HOSTNAMES:
        candidates.append(h)
    for ip in C.COLLECTOR_FALLBACK_IPS:
        if ip not in candidates:
            candidates.append(ip)

    for h in candidates:
        if _tcp_probe(h, port):
            _log("collector at", h)
            _save_cache(h)
            return h, port
    return None, port


# ---------------- POST ----------------
def post(reading, retries=1):
    """Send a reading dict to the collector. Returns True on 200."""
    try:
        if not wifi_ok():
            connect_wifi()
    except Exception as e:
        _log("wifi failed:", e)
        return False

    for attempt in range(retries + 1):
        host, port = resolve_collector(force_refresh=(attempt > 0))
        if not host:
            _log("no collector reachable")
            return False
        url = "http://{}:{}/co2".format(host, port)
        try:
            r = requests.post(url, json=reading)
            ok = r.status_code == 200
            r.close()
            if ok:
                return True
            _log("post HTTP", r.status_code)
        except Exception as e:
            _log("post error to", host, ":", e)
            # invalidate cache so next attempt re-resolves
            global _cached_host
            _cached_host = None
            try:
                import uos
                uos.remove(CACHE_FILE)
            except OSError:
                pass
    return False
