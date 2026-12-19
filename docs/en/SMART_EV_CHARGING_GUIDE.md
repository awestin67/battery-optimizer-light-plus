# 🚗 Smart EV Charging (EV Planner & Integration)

[← Back to README](../../README.md) · 🌐 English | [Svenska](../SMART_EV_CHARGING_GUIDE.md)

Choose the level that best fits your charging habits – or combine them:

| Option | Best for... | Setup in HA |
| :--- | :--- | :--- |
| [1. Scheduled Charging (Web App)](#ev-planner-webapp) | Fixed weekly charging times | None (zero YAML) |
| [2. Real-Time EV Protection](#realtime-protection) | Protecting your home battery while charging *(recommended for all)* | 1 sensor in *Configure* |
| [3. Dynamic Charging (V2)](#dynamic-charging-ha) | Price-optimized charging for 1–2 cars when plugged in | Helpers + simple automation |

---

<a id="ev-planner-webapp"></a>
## 1. Scheduled EV Charging (Web App)

Easiest for fixed charging times – configured visually in the web app with zero YAML in Home Assistant.

1. Log in to the [Web Dashboard](https://battery-prod.awestinconsulting.se) → **Settings → EV & PeakGuard**.
2. Open **🚗 Scheduled EV Charging** and expand your car (or click **➕ Add Schedule**).
3. Set weekdays, time window, and max power, enable **Active Schedule**, and save.

<details>
<summary>⚙️ Schedule field reference</summary>

- **Active Schedule:** Enables/disables the schedule.
- **Name:** Name for the car/schedule (e.g., *Car 1*, *Car 2*). Multiple cars are supported.
- **Weekdays:** Select one or more days (Monday–Sunday).
- **Time Window (0–24):** Start and end time (e.g., `22:00 – 06:00`). Overnight windows crossing midnight are supported automatically.
- **Max Charge Power (kW):** Car/charger max power (e.g., `11.0 kW`).
- **Repeat Weekly:** Check for a recurring schedule; leave unchecked for a one-time charge that is auto-removed after the date passes.
- **Pause Schedule:** Temporarily pause without losing settings (shown as `⏸️ Schedule is paused`).

</details>

<details>
<summary>🧠 How the AI works behind the scenes (pre-buying, main fuse & 60-min auto-cancel)</summary>

- **Pre-buying cheap electricity:** Factors expected EV load into the forecast, pre-charges the home battery during cheap hours, and avoids draining it right before charging begins.
- **Virtual Load Balancing:** Subtracts estimated house load using your main fuse (*Settings → Solar & Property*, 10% safety margin): `min(max_kw, max(0, fuse_kw - house_load))`.
- **No phantom load in real time:** If the car is not charging (`is_ev_charging: False` from HA), no fictional load is applied in real time, so solar surplus and battery charging are never blocked if you arrive home late.
- **Automatic cancellation after 60 minutes:** If charging has not started within 60 minutes of the scheduled start time, the schedule is cancelled for the rest of the night and the home battery is freed up.
- **Battery priority:** Holds the home battery in `HOLD` while charging, switching automatically to `IDLE` whenever direct solar surplus covers both house and car.

</details>

---

<a id="realtime-protection"></a>
## 2. Real-Time EV Protection (Basic in HA)

Recommended regardless of whether you use **Option 1** or **Option 3**.

1. Go to *Settings → Devices & Services → Battery Optimizer Light Plus → Configure*.
2. Select your charger's sensor under **EV Charging Sensor** (power in W/kW or binary charging status).

When the car draws power (`> 0 W` or `charging`/`on`), the home battery is placed in `HOLD` so it never discharges into your EV – and automatically switches to `IDLE` when solar surplus covers both house and car (`solar > house + car`).

<details>
<summary>🏠 House Load Support while EV charging (requires power sensor in W/kW)</summary>

If you pick your charger's **power sensor (W or kW)** instead of a simple on/off sensor, the home battery can continue supporting the house and shaving peaks (e.g., oven or heat pump) **without discharging into the EV**.

- **1 EV charger:** Select the power sensor under **EV Charging Sensor** *(or under Car 1 if using V2 – not in both places)*.
- **2 EV chargers:** Leave **EV Charging Sensor** empty and assign each charger's power sensor under **Is Charging Sensor (Car 1)** and **Is Charging Sensor (Car 2)** *(or use a combined sum template sensor under EV Charging Sensor)*.
- **No power sensor available?** A regular on/off sensor works great – the home battery simply pauses completely during EV charging (also applies automatically if only one of two cars reports power).
- **Important:** Prefer a **local** power sensor updating within 30 seconds, and never assign two different power sensors to the same car.

</details>

---

<a id="dynamic-charging-ha"></a>
## 3. Dynamic EV Charging (V2 in HA)

Automatically calculates the cheapest charging windows for **1 or 2 cars** whenever the cable is plugged in, respecting spot prices, departure time, and your main fuse.

![Dynamic EV Charging (V2 in Home Assistant) – Configuration Overview](dynamic_ev_charging_v2_guide.svg)

### Step 1: Create 3 Helpers per car
Create these under *Settings → Devices & Services → Helpers* (for 2 cars: create two sets, e.g., `_car1` and `_car2`):

| Helper | Type | Example | Configuration |
| :--- | :--- | :--- | :--- |
| Target energy | `input_number` | `input_number.ev_target_kwh_car1` | Range `0–100` (kWh) |
| Max power | `input_number` | `input_number.ev_max_kw_car1` | Range `0–22` (kW) |
| Departure time | `input_datetime` | `input_datetime.ev_depart_time_car1` | **Time** only |

### Step 2: Connect in the Integration
Go to *Settings → Devices & Services → Battery Optimizer Light Plus → Configure* and fill in **Car 1** (and **Car 2** if needed):

- **Helpers:** Select the three helpers from Step 1 and give the car a name.
- **On/Off only – fixed max power (`ev_c1_fixed_power`):** Check if your charger/vehicle cannot throttle power steplessly.
- **Cable Connected (`cable_connected`):** Sensor (`binary_sensor`/`sensor`) showing when the cable is plugged in (e.g., `on`, `connected`, `plugged_in`, `EV Connected`).
- **Is Charging (`is_charging`):** Sensor (`binary_sensor`/`sensor`/`switch`) showing active charging (`on`, `charging`, `boosting`, or `> 0 W`).

<details>
<summary>ℹ️ When should I check "On/Off only – fixed max power"?</summary>

Check this if your charger or vehicle control only supports On/Off at full power (without stepless current control). The planner will:
- schedule full-power blocks without partial-power quarters,
- avoid unnecessary relay short-cycling, and
- **automatically sequence two cars** so your main fuse is never overloaded.

Leave unchecked if your charger supports dynamic power/current control.

</details>

<details>
<summary>💡 Tip: Using sensors from your car's integration instead of the charger</summary>

If your charger lacks per-car smart sensors (e.g., older or load-balanced charger groups), you can pull `cable_connected` and `is_charging` directly from your **car's integration** in Home Assistant – such as a `binary_sensor`/`sensor` for cable connection and the car's charging status or charging `switch`.

</details>

### Step 3: Create Automation (Start & Stop)
The integration automatically creates `binary_sensor.optimizer_light_ev_car1_active` (and `..._ev_car2_active` for Car 2). It turns `on` during every scheduled charging block and `off` during pauses/when finished.

Go to *Automations → Create Automation → ⋮ → Edit in YAML* and pick the variant matching your charger *(for **Car 2**: replace `car1_active` with `car2_active` and target your second charger)*:

<details>
<summary>📋 Variant A: Simple On/Off Charger or Vehicle Control</summary>

First enable **On/Off only – fixed max power** under *Configure*. *(Can also be built completely in the visual UI without YAML!)*

```yaml
alias: "EV: Control Charging On/Off (Car 1)"
mode: single
trigger:
  - platform: state
    entity_id: binary_sensor.optimizer_light_ev_car1_active
    to: "on"
    id: start
  - platform: state
    entity_id: binary_sensor.optimizer_light_ev_car1_active
    to: "off"
    id: stop
action:
  - choose:
      - conditions:
          - condition: trigger
            id: start
        sequence:
          # Replace with your charger switch or car charging switch (or button.press)
          - service: switch.turn_on
            target:
              entity_id: switch.your_charger_car1
      - conditions:
          - condition: trigger
            id: stop
        sequence:
          - service: switch.turn_off
            target:
              entity_id: switch.your_charger_car1
```

</details>

<details>
<summary>📋 Variant B: Charger with Dynamic Power Control</summary>

Leave **On/Off only** unchecked under *Configure*. Power adjusts automatically via the `target_kw` attribute:

```yaml
alias: "EV: Control Charging with Dynamic Power (Car 1)"
mode: restart
trigger:
  - platform: state
    entity_id: binary_sensor.optimizer_light_ev_car1_active
    to: "on"
    id: start_or_adjust
  - platform: state
    entity_id: binary_sensor.optimizer_light_ev_car1_active
    attribute: target_kw
    id: start_or_adjust
  - platform: state
    entity_id: binary_sensor.optimizer_light_ev_car1_active
    to: "off"
    id: stop
action:
  - choose:
      - conditions:
          - condition: state
            entity_id: binary_sensor.optimizer_light_ev_car1_active
            state: "on"
        sequence:
          # 1. Set charger power (for Amps on 3-phase: divide target_kw by 0.69)
          - service: number.set_value
            target:
              entity_id: number.your_charger_power_car1
            data:
              value: "{{ state_attr('binary_sensor.optimizer_light_ev_car1_active', 'target_kw') | float(0) }}"
          # 2. Turn on charging
          - service: switch.turn_on
            target:
              entity_id: switch.your_charger_car1
      - conditions:
          - condition: trigger
            id: stop
        sequence:
          - service: switch.turn_off
            target:
              entity_id: switch.your_charger_car1
```

</details>

<details>
<summary>🔧 Advanced / Backwards Compatibility: Automation via <code>sensor.optimizer_light_ev_schedule</code></summary>

Existing automations reading `sensor.optimizer_light_ev_schedule` continue to work unchanged (the `schedules` attribute is untouched). We recommend the binary sensor above for new setups, but if you prefer parsing the raw schedule yourself, this improved version handles multiple blocks, pauses, and power changes:

```yaml
alias: "EV: Control Charging via ev_schedule (Car 1)"
mode: queued
trigger_variables:
  car_name: "My first car"  # Replace with the exact car name configured in the integration
trigger:
  - platform: template
    id: start
    value_template: >-
      {% set schedules = state_attr('sensor.optimizer_light_ev_schedule', 'schedules') %}
      {% set ns = namespace(active=false) %}
      {% if schedules is mapping and car_name in schedules and schedules[car_name] is iterable and schedules[car_name] is not string %}
        {% set now_ts = now().timestamp() %}
        {% for slot in schedules[car_name] %}
          {% set s = as_timestamp(slot.start, 0) %}
          {% set e = as_timestamp(slot.end, 0) %}
          {% if s > 0 and e > 0 and now_ts >= s and now_ts < e %}
            {% set ns.active = true %}
          {% endif %}
        {% endfor %}
      {% endif %}
      {{ ns.active }}
  - platform: template
    id: stop
    value_template: >-
      {% set schedules = state_attr('sensor.optimizer_light_ev_schedule', 'schedules') %}
      {% set ns = namespace(active=false) %}
      {% if schedules is mapping and car_name in schedules and schedules[car_name] is iterable and schedules[car_name] is not string %}
        {% set now_ts = now().timestamp() %}
        {% for slot in schedules[car_name] %}
          {% set s = as_timestamp(slot.start, 0) %}
          {% set e = as_timestamp(slot.end, 0) %}
          {% if s > 0 and e > 0 and now_ts >= s and now_ts < e %}
            {% set ns.active = true %}
          {% endif %}
        {% endfor %}
      {% endif %}
      {{ not ns.active }}
  - platform: time_pattern
    minutes: "/15"
    id: adjust
variables:
  active_kw: >-
    {% set schedules = state_attr('sensor.optimizer_light_ev_schedule', 'schedules') %}
    {% set ns = namespace(kw=0.0) %}
    {% if schedules is mapping and car_name in schedules and schedules[car_name] is iterable and schedules[car_name] is not string %}
      {% set now_ts = now().timestamp() %}
      {% for slot in schedules[car_name] %}
        {% set s = as_timestamp(slot.start, 0) %}
        {% set e = as_timestamp(slot.end, 0) %}
        {% if s > 0 and e > 0 and now_ts >= s and now_ts < e %}
          {% set ns.kw = slot.charge_kw | float(0) %}
        {% endif %}
      {% endfor %}
    {% endif %}
    {{ ns.kw }}
action:
  - choose:
      - conditions:
          - condition: template
            value_template: "{{ active_kw | float(0) > 0 }}"
        sequence:
          # 1. Set charger power (remove this step for On/Off-only chargers)
          - service: number.set_value
            target:
              entity_id: number.your_charger_power_car1
            data:
              value: "{{ active_kw | float(0) }}"
          # 2. Turn on charging
          - service: switch.turn_on
            target:
              entity_id: switch.your_charger_car1
      - conditions:
          - condition: trigger
            id: stop
        sequence:
          - service: switch.turn_off
            target:
              entity_id: switch.your_charger_car1
```

</details>

### Step 4: Display Schedule in Dashboard *(optional)*

<details>
<summary>📊 YAML for built-in Markdown card (table of scheduled charging blocks)</summary>

Requires no external add-ons – add a standard **Markdown card** to your Dashboard:

```yaml
type: markdown
title: 🚗 Planned EV Charging Schedule
content: >
  {% set schedules = state_attr('sensor.optimizer_light_ev_schedule', 'schedules') %}
  {% if schedules and schedules is mapping and schedules | count > 0 %}
  | Car | Date | Time (Start – End) | Power | Energy | Status |
  | :--- | :---: | :---: | :---: | :---: | :---: |
  {%- for car_name, slots in schedules.items() %}
    {%- if slots and slots | count > 0 %}
      {%- for slot in slots %}
        {%- set s_dt = slot.start | as_datetime | as_local %}
        {%- set e_dt = slot.end | as_datetime | as_local %}
        {%- set dur_h = ((e_dt - s_dt).total_seconds() / 3600) | round(2) %}
        {%- set kw = slot.charge_kw | float(0) %}
        {%- set kwh = (kw * dur_h) | round(1) %}
        {%- set now_ts = now() %}
        {%- if now_ts >= s_dt and now_ts < e_dt %}
          {%- set status = '🟢 Charging' %}
        {%- elif now_ts < s_dt %}
          {%- set status = '⏳ Scheduled' %}
        {%- else %}
          {%- set status = '✅ Done' %}
        {%- endif %}
  | **{{ car_name }}** | {{ s_dt.strftime('%d/%m') }} | `{{ s_dt.strftime('%H:%M') }} – {{ e_dt.strftime('%H:%M') }}` | **{{ kw | round(1) }} kW** | {{ kwh }} kWh | {{ status }} |
      {%- endfor %}
    {%- else %}
  | **{{ car_name }}** | – | *No active schedule* | – | – | – |
    {%- endif %}
  {%- endfor %}
  {% else %}
  *No active charging schedules right now. Plug in the charging cable to calculate the cheapest charging times.*
  {% endif %}
```

</details>

<details>
<summary>⚙️ How V2 planning works in practice (auto-recalculation, Best Effort & sensors)</summary>

- **Automatic start:** Whenever `cable_connected` turns connected (or is already plugged in on restart / saving settings), a schedule is generated immediately.
- **Automatic recalculation:** Changing target kWh, departure time, or max power while plugged in recalculates the schedule after a few seconds. With two cars plugged in, both are co-optimized against your main fuse in the web app.
- **Best Effort:** If the requested energy cannot physically fit before departure, planning is not aborted – instead, maximum possible charging is scheduled across all available time.
- **Exposed sensors:**
  - `binary_sensor.optimizer_light_ev_car1_active` / `car2_active` – `on`/`off` per charging block, with attributes `car_name`, `target_kw`, `current_start`, `current_end`, `next_start`, `next_end`, and `is_preliminary`.
  - `sensor.optimizer_light_ev_schedule` – complete V2 timeline in the `schedules` attribute. *(Fixed weekly schedules from Option 1 are handled internally by the cloud and are not shown here.)*

</details>
