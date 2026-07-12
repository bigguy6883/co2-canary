# Canary Firmware Review Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the four firmware issues from the 2026-07-12 code review: SCD41 CRC bytes ignored, no backoff on failed collector posts, servo re-easing on sensor noise, and a redundant TCP probe on every post.

**Architecture:** All changes are small edits to `canary.py`, `config.py`, and `wifi_logger.py` (MicroPython on the XIAO ESP32-C3). This code imports `machine` so it cannot be imported on the host; pure logic (CRC-8) is verified with a host-side scratch script that duplicates the function against the Sensirion datasheet test vector, and everything else is bench-verified on the device in the final task. Tasks 1–4 are edit+commit; Task 5 is a single deploy + bench verification.

**Tech Stack:** MicroPython 1.28 (ESP32_GENERIC_C3), `mpremote` for deploy, Sensirion SCD41 over I²C, SG90 servo via PWM.

## Global Constraints

- Repo: `/home/pi/co2-canary`, branch `main`, working tree clean at start.
- **Hardware prerequisite for Task 5:** the XIAO ESP32-C3 must be plugged into the homelab via USB-C (appears as `/dev/ttyACM0`). It is NOT currently attached — as of plan time `ls /dev/ttyACM*` returns nothing. Tasks 1–4 can be done without it; STOP before Task 5 and ask the user to plug the canary in.
- `wifi_config.py` (credentials) is gitignored and lives only on the device — never copy it off, never commit it, and do not overwrite it on the device.
- Surgical changes only: match existing style (`.format()` strings, module-level driver code), no reformatting of untouched lines.
- Out of scope (documented decisions): de-initializing servo PWM after settling (review called it optional; the deadband gate fixes the cited wear/hum issue); CRC-checking `scd_data_ready()` (a corrupted ready-flag read is self-correcting — the subsequent `scd_read()` CRC check catches any garbage); review issue #10 (retention) is a collector concern, covered as a no-op in the collector plan.

---

### Task 1: SCD41 CRC-8 validation in `scd_read()`

Fixes review issue #2: bytes 2, 5, 8 of the 9-byte measurement are Sensirion CRC-8 checksums (poly 0x31, init 0xFF) over the preceding word, currently ignored. A corrupted I²C read becomes a bogus CO₂ value that gets displayed, drooped-to, and logged. On mismatch we raise `OSError`, which the main loop's existing `except Exception` handler catches (prints "loop error", sleeps 5 s, retries) — the bad reading is simply skipped.

**Files:**
- Modify: `canary.py:37-44` (`scd_read`), plus new `_crc8` helper in the SCD41 driver section
- Test: host-side scratch script (not committed)

**Interfaces:**
- Produces: `_crc8(data: bytes) -> int` (0–255); `scd_read()` unchanged signature `-> (co2, t, h)` but now raises `OSError("SCD41 CRC mismatch")` on corrupt data.

- [ ] **Step 1: Add the CRC helper and checks**

In `canary.py`, insert directly above `def scd_read():`:

```python
def _crc8(data):
    """Sensirion CRC-8: poly 0x31, init 0xFF (datasheet section 3.12)."""
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x31) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc
```

Then in `scd_read()`, insert the check between the `readfrom` and the `co2 =` line:

```python
def scd_read():
    _scd_cmd(CMD_READ_MEAS)
    time.sleep_ms(2)
    d = i2c.readfrom(SCD_ADDR, 9)
    for i in (0, 3, 6):
        if _crc8(d[i:i + 2]) != d[i + 2]:
            raise OSError("SCD41 CRC mismatch")
    co2 = (d[0] << 8) | d[1]
    t = -45 + 175 * ((d[3] << 8) | d[4]) / 65535
    h = 100 * ((d[6] << 8) | d[7]) / 65535
    return co2, t, h
```

- [ ] **Step 2: Verify the CRC function on the host against the datasheet vector**

The Sensirion datasheet's reference vector is CRC({0xBE, 0xEF}) = 0x92. Write `/tmp/claude-1000/-home-pi/e5d7b627-da86-4e47-9148-db53e081e4f1/scratchpad/check_crc8.py` containing a copy of the exact `_crc8` function from Step 1 plus:

```python
assert _crc8(b"\xbe\xef") == 0x92, hex(_crc8(b"\xbe\xef"))
assert _crc8(b"\x00\x00") != 0x92
print("crc8 ok")
```

Run: `python3 /tmp/claude-1000/-home-pi/e5d7b627-da86-4e47-9148-db53e081e4f1/scratchpad/check_crc8.py`
Expected: `crc8 ok`. If the assert fires, the implementation is wrong — fix `canary.py` and re-run; do not proceed.

- [ ] **Step 3: Commit**

```bash
cd /home/pi/co2-canary
git add canary.py
git commit -m "fix: validate SCD41 CRC-8 on measurement reads"
```

---

### Task 2: Rate-limit post attempts (backoff on failure)

Fixes review issue #1: `last_post` only updates on success, so while the collector or Wi-Fi is down, every ~7 s loop pass re-attempts the full resolve dance (up to ~6 s of TCP-probe timeouts plus a possible 20 s Wi-Fi connect timeout), making the bird sluggish. Fix: record the **attempt** time before posting, so failures also wait `LOG_INTERVAL_S` (60 s) before the next try.

**Files:**
- Modify: `canary.py:101-125` (post scheduling inside `run()`)

**Interfaces:**
- Consumes: `wifi_logger.post(reading) -> bool` (unchanged).
- Produces: nothing new — behavior change only. Tradeoff accepted: a transient post failure now waits 60 s to retry instead of ~7 s.

- [ ] **Step 1: Rename the sentinel and move the timestamp update before the post**

In `canary.py` `run()`, replace:

```python
    last_post = None  # post on first reading
```

with:

```python
    last_attempt = None  # post on first reading
```

and replace the post block:

```python
                due = (last_post is None or
                       time.ticks_diff(time.ticks_ms(), last_post) >= C.LOG_INTERVAL_S * 1000)
                if _LOGGER_OK and due:
                    print("[canary] posting to collector...")
                    ok = wifi_logger.post({
                        "device": C.DEVICE_NAME,
                        "co2_ppm": co2,
                        "temp_c": round(t, 2),
                        "humidity": round(h, 2),
                        "servo_angle": round(target, 1),
                    })
                    print("[canary] post:", "ok" if ok else "FAILED")
                    if ok:
                        last_post = time.ticks_ms()
```

with:

```python
                due = (last_attempt is None or
                       time.ticks_diff(time.ticks_ms(), last_attempt) >= C.LOG_INTERVAL_S * 1000)
                if _LOGGER_OK and due:
                    last_attempt = time.ticks_ms()
                    print("[canary] posting to collector...")
                    ok = wifi_logger.post({
                        "device": C.DEVICE_NAME,
                        "co2_ppm": co2,
                        "temp_c": round(t, 2),
                        "humidity": round(h, 2),
                        "servo_angle": round(target, 1),
                    })
                    print("[canary] post:", "ok" if ok else "FAILED")
```

Note the tick math stays inside `ticks_diff`/`ticks_add` per the CLAUDE.md gotcha — do not introduce raw tick arithmetic.

- [ ] **Step 2: Sanity-check the edit**

Run: `grep -n "last_post\|last_attempt" /home/pi/co2-canary/canary.py`
Expected: only `last_attempt` occurrences (three: init, `due` check, timestamp update); zero `last_post`.

- [ ] **Step 3: Commit**

```bash
cd /home/pi/co2-canary
git add canary.py
git commit -m "fix: rate-limit collector post attempts so outages don't stall the loop"
```

---

### Task 3: Servo deadband — skip easing for noise-level changes

Fixes review issue #3: `servo_ease_to(target)` runs a 1.5 s sweep every ~7 s even when CO₂ moved a few ppm (a fraction of a degree), causing constant micro-movement, hum, and gear wear. Gate the move on a 2° deadband (≈ 9 ppm at the 800→1600 ppm / 0→180° mapping — below sensor shot-to-shot noise).

**Files:**
- Modify: `config.py` (new tunable), `canary.py:110` (the gate)

**Interfaces:**
- Consumes: module global `_current_angle` (already maintained by `servo_ease_to` and initialized by `boot_anim()` before the loop starts).
- Produces: `C.SERVO_DEADBAND_DEG` (float/int degrees, default 2).

- [ ] **Step 1: Add the tunable to `config.py`**

Append to the servo calibration section (after `DROOP_ANGLE = 180`):

```python
SERVO_DEADBAND_DEG = 2   # skip easing when target moved less than this
```

- [ ] **Step 2: Gate the ease call in `canary.py`**

Replace (inside `run()`, after the `print("CO2=...")` line):

```python
                servo_ease_to(target)
```

with:

```python
                if abs(target - _current_angle) >= C.SERVO_DEADBAND_DEG:
                    servo_ease_to(target)
```

(Same module, so reading the module global `_current_angle` needs no `global` declaration.)

- [ ] **Step 3: Sanity-check the gate logic on the host**

Write `/tmp/claude-1000/-home-pi/e5d7b627-da86-4e47-9148-db53e081e4f1/scratchpad/check_deadband.py`:

```python
CO2_GOOD, CO2_BAD, UPRIGHT, DROOP, DEADBAND = 800, 1600, 0, 180, 2

def co2_to_angle(ppm):
    ppm = max(CO2_GOOD, min(CO2_BAD, ppm))
    t = (ppm - CO2_GOOD) / (CO2_BAD - CO2_GOOD)
    return UPRIGHT + t * (DROOP - UPRIGHT)

# 5 ppm of noise around a steady 1000 ppm must NOT move the servo
current = co2_to_angle(1000)
assert abs(co2_to_angle(1005) - current) < DEADBAND
# a real 50 ppm rise MUST move it
assert abs(co2_to_angle(1050) - current) >= DEADBAND
print("deadband ok")
```

Run: `python3 /tmp/claude-1000/-home-pi/e5d7b627-da86-4e47-9148-db53e081e4f1/scratchpad/check_deadband.py`
Expected: `deadband ok`.

- [ ] **Step 4: Commit**

```bash
cd /home/pi/co2-canary
git add canary.py config.py
git commit -m "fix: 2-degree servo deadband so sensor noise doesn't cause constant easing"
```

---

### Task 4: Trust the cached collector host — drop the per-post TCP probe

Fixes review issue #4: every post currently opens two connections — a TCP probe in `resolve_collector()`, then the actual HTTP POST. Instead, trust the cached host without probing: the POST itself validates it, and the existing failure path in `post()` already invalidates the cache and retries with `force_refresh=True` (which does probe). Probing now happens only on first boot, after a failure, or on force refresh.

**Files:**
- Modify: `wifi_logger.py:90-111` (`resolve_collector`)

**Interfaces:**
- Consumes: `_load_cache()`, `_save_cache(host)`, `_tcp_probe(host, port)`, `post()`'s existing retry/invalidations (all unchanged).
- Produces: `resolve_collector(force_refresh=False) -> (host_or_None, port)` — same signature, new behavior: cached host returned without probing.

- [ ] **Step 1: Replace `resolve_collector`**

In `wifi_logger.py`, replace the whole function:

```python
def resolve_collector(force_refresh=False):
    """Return (host_string, port) of a reachable collector or (None, port)."""
    port = C.COLLECTOR_PORT
    candidates = []
    if not force_refresh:
        c = _load_cache()
        if c:
            candidates.append(c)
    for h in C.COLLECTOR_HOSTNAMES:
        if h not in candidates:
            candidates.append(h)
    for ip in C.COLLECTOR_FALLBACK_IPS:
        if ip not in candidates:
            candidates.append(ip)

    for h in candidates:
        if _tcp_probe(h, port):
            if _cached_host != h:
                _log("collector at", h)
                _save_cache(h)
            return h, port
    return None, port
```

with:

```python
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
```

Failure-path walkthrough (verify by reading `post()` — do not change it): attempt 0 posts straight to the cached host with no probe; on a connection exception, `post()` clears `_cached_host` and deletes `CACHE_FILE`, then attempt 1 calls `resolve_collector(force_refresh=True)` which probes hostnames then fallback IPs. Net effect: happy path is one connection per post; recovery behavior is unchanged.

- [ ] **Step 2: Commit**

```bash
cd /home/pi/co2-canary
git add wifi_logger.py
git commit -m "perf: trust cached collector host, probe only on miss or force refresh"
```

---

### Task 5: Deploy to the device and bench-verify end-to-end

**PREREQUISITE — STOP AND ASK THE USER:** the XIAO ESP32-C3 must be plugged into this machine via USB-C. Check with `ls /dev/ttyACM*`. If absent, ask the user to connect the canary and do not proceed. Do not cycle through alternative flashing/connection approaches if it fails twice — stop and ask (standing user rule).

**Files:**
- Deploy (no repo changes): `canary.py`, `config.py`, `wifi_logger.py` → device flash

**Interfaces:**
- Consumes: all four fixes from Tasks 1–4.
- Produces: verified running firmware; fresh rows visible on the collector.

- [ ] **Step 1: Copy the three changed files to the device**

```bash
cd /home/pi/co2-canary
mpremote connect /dev/ttyACM0 cp canary.py config.py wifi_logger.py :
```

Expected: three `cp` lines, no errors. (`main.py` and the on-device `wifi_config.py` are untouched.)

- [ ] **Step 2: Run the firmware in the foreground and observe two post cycles**

```bash
timeout 100 mpremote connect /dev/ttyACM0 exec "import canary; canary.run()" || true
```

(Connecting interrupts the auto-started boot instance; `exec` runs a fresh loop with output attached; `timeout` detaches after ~100 s, enough for warm-up plus the first post at t≈10 s. The `|| true` absorbs timeout's exit code 124.)

Expected serial output, in order:
1. `[logger] connecting to ...` then `[logger] wifi ok ip= 192.168.0.x`
2. `starting SCD41...`
3. Repeating `CO2= NNN ppm  T=..F (..C)  RH=..%  -> angle=..` lines with plausible values (CO₂ 400–2000, RH 20–60)
4. `[canary] posting to collector...` then `[canary] post: ok`
5. **No** `SCD41 CRC mismatch` or `loop error` lines during normal operation
6. Steady readings should NOT produce visible/audible servo motion every cycle (deadband working — angle printed may wiggle by <2° with no movement)

If `post: FAILED` appears, check the collector is up (`curl -s http://localhost:5004/health`) before debugging the firmware.

- [ ] **Step 3: Verify the reading landed on the collector**

```bash
curl -s "http://localhost:5004/co2/recent?limit=1"
```

Expected: one JSON row from `canary-01` with a `ts` within the last couple of minutes.

- [ ] **Step 4: Reset the device to resume autonomous boot operation**

```bash
mpremote connect /dev/ttyACM0 reset
```

Expected: device reboots, `main.py` auto-starts the loop. Optionally re-attach for 30 s to confirm it came back: `timeout 30 mpremote connect /dev/ttyACM0 repl || true` (Ctrl-C not needed; timeout detaches).

- [ ] **Step 5: Record the bench verification in CLAUDE.md**

Append one line to the "Bring-up test — 2026-05-02" section's parent area of `/home/pi/co2-canary/CLAUDE.md` (a new dated bullet under **Current status** is fine):

```markdown
**2026-07-12 review fixes deployed:** CRC-8 validation on SCD41 reads, 60 s post backoff on failure, 2° servo deadband, cached-host trust (single connection per post). Bench-verified end-to-end: readings sane, post ok, no CRC errors.
```

- [ ] **Step 6: Commit**

```bash
cd /home/pi/co2-canary
git add CLAUDE.md
git commit -m "docs: record 2026-07-12 review-fix deployment and bench verification"
```
