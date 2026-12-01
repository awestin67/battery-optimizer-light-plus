# Architecture – Home Assistant Integration

[← Back to README](../../README.md) · 🌐 English | [Svenska](../ARCHITECTURE.md)

**Runtime model and component interactions for Battery Optimizer Light Plus.**
This document describes the overall architecture of the Home Assistant integration, how the hybrid model (Cloud + Edge) works, and how its modules interact.

## 1. System Overview (Core Components)
The integration is built as a standard Home Assistant Custom Component using a hybrid architecture where heavy optimization runs in the cloud while critical real-time safety is handled locally (Edge).

1. **DataUpdateCoordinator (`coordinator.py`):** Manages all asynchronous cloud communication (`aiohttp`). Polls the cloud every 5 minutes, sends current sensor data (SoC, load, EV status), and receives optimization decisions (`action`, `target_power_kw`).
2. **PeakGuard (`__init__.py`):** The local peak shaving controller and safety filter. Listens in real time to Home Assistant's State Machine (via `async_track_state_change_event`) to immediately override cloud decisions during power peaks or extreme solar export.
3. **Battery Adapters (`batteries/`):** Implements a shared interface (Adapter Pattern) for different battery brands (Sonnen, Huawei, Homevolt, Solis, Sigenergy, Solinteg, Kostal, Generic). Translates standardized commands (`CHARGE`, `DISCHARGE`, `HOLD`, `IDLE`) into device-specific API calls, Modbus writes, or HA Service Calls.
4. **Entities (`sensor.py`, etc.):** Exposes cloud decisions, local status, and historical/forecast data (e.g., graph data and savings) as standard Home Assistant entities.

## 2. Execution Model: Hybrid (Cloud + Local)
Because Home Assistant acts as an Edge client, execution is split into two parallel loops:

### A. The Slow Loop (Cloud, every 5 minutes)
* The coordinator calls the cloud via `POST /signal`.
* The cloud computes a 36-hour MPC (Model Predictive Control) forecast based on electricity prices, weather, and historical consumption.
* The cloud returns the optimal decision for *the next 5 minutes*.
* The decision is evaluated by `PeakGuard`, and if safe, the command is sent to the local battery.

### B. The Fast Loop (Local, real time)
* Whenever the house grid meter or battery power sensor updates in Home Assistant's State Machine, `PeakGuard.update()` is triggered.
* If total house load exceeds the configured peak limit (`LIMIT_ENTITY`), the cloud plan is immediately overridden and the battery is commanded to `DISCHARGE`.
* Once the load drops below the safe threshold (`safe_limit`), `PeakGuard` releases control and returns to the latest cloud decision.

### C. Passive Mode (Read-Only)
* If the cloud returns `client_mode = "PASSIVE"` (for example, when the user has selected an Edge dongle as their primary controller), Home Assistant stops sending control signals.
* Local control and PeakGuard are paused, and no Modbus/API writes are performed. Home Assistant acts strictly as a Read-Only display so dashboards continue showing live status.
* During a network outage in passive mode, the fallback `IDLE` command is suppressed so the integration does not accidentally reset a battery currently controlled by an Edge dongle.

## 3. Safety Mechanisms & Filters
To guarantee physical safety and prevent relay wear, the integration implements several local safeguards:

* **Maintenance Override:** If the battery status sensor (e.g., inverter fault/status entity) reports a keyword matching `battery_status_keywords` (such as "Service" or "Calibrating"), the integration releases all control.
* **Local Charge Throttling:** Even when the cloud requests `CHARGE`, PeakGuard calculates the remaining headroom up to the peak limit. If the margin is too narrow, charging power is throttled locally before being sent to the battery.
* **Hardware Reserve (EM_USOC):** For Sonnen batteries, the integration reads the configured hardware backup reserve. If 5% is reserved for power outages, the integration rescales SoC (so the cloud sees 0%) and locally blocks all `DISCHARGE` commands once the physical level reaches 5%.
* **EV-Safe PeakGuard & House Load Support (ADR-043 / ADR-044):** During active EV charging, the battery is normally held in `HOLD`. When a fresh local EV charger power sensor (`W`/`kW`, updated within 30 s) is available, `PeakGuard` calculates house-only load $P_{\text{house}} = \max(0, P_{\text{total}} - P_{\text{ev}} - P_{\text{solar}})$ and allows discharging up to $P_{\text{cap}} = \min(0.90 \cdot P_{\text{house}}, P_{\text{max,discharge}})$ either to shave house load above the peak limit (when $P_{\text{ev}} < P_{\text{limit}}$) or for price-driven house load support (`ev_house_support_allowed: true`), protected by export protection (`grid_w < -100 W` → `HOLD`), `min_soc_buffer`, and anti-oscillation deadbands. For Sonnen EMS (firmware ≥ 1.35.14), equivalent house support is enforced via the hardware limit `p_bess_inv_max_export_limit`.

## 4. Battery Abstraction (Adapter Pattern)
All new inverter integrations follow the standard pattern in `batteries/`. Each adapter must:
1. Be instantiable with `hass`, `device_id`, and sensor IDs.
2. Implement asynchronous measurement helpers (e.g., `get_current_soc()`).
3. Implement `apply_action(action: str, target_kw: float)`.

This makes it straightforward to add new battery brands without modifying core `PeakGuard` or `Coordinator` logic.

## 5. Networking & Resilience
Because the integration controls physical hardware via external APIs, strict resilience rules apply:

* **Non-blocking I/O:** All cloud communication uses `aiohttp` and `asyncio`. Blocking `requests` calls are never used, protecting Home Assistant's Event Loop.
* **Retries & Fallbacks:** If the cloud is unreachable or times out, the coordinator retries 3 times (with `asyncio.sleep` backoff). If all retries fail, the battery is set to `IDLE` (Auto) to avoid getting stuck in a `DISCHARGE` or `CHARGE` command during an outage.
* **Auth Protection:** If the API key is rejected (HTTP 401), updates abort immediately without retries, `IDLE` is sent to the battery, and an error is logged for the user.
