# 🚗 Smart EV Charging (EV Planner & Integration)

[← Back to README](../../README.md) · 🌐 English | [Svenska](../SMART_EV_CHARGING_GUIDE.md)

Battery Optimizer Light offers three levels of EV charging support to optimize electricity costs while protecting your main fuse and home battery:

* [🚗 **Scheduled EV Charging (Web App):**](#ev-planner-webapp) Schedule fixed charging windows in the web app with virtual load balancing and 60-minute auto-cancel. Zero YAML required!
* [🚗 **Real-Time EV Protection (Basic in HA):**](#realtime-protection) Point to your EV charger in HA so the home battery stays in `HOLD` while charging (or `IDLE` during solar surplus).
* [🚗 **Dynamic EV Charging (V2 in HA):**](#dynamic-charging-ha) Price-optimized charging for up to 2 cars based on departure time and target kWh as soon as the cable is plugged in.

---

<a id="ev-planner-webapp"></a>
## 🚗 Option 1: Scheduled EV Charging (Web App)

If you charge your car on fixed schedules, this is the easiest option. Everything is configured visually in the web app dashboard with zero YAML.

### How to set it up:
1. Log in to the [Web Dashboard](https://battery-prod.awestinconsulting.se).
2. Go to **Settings → EV & PeakGuard**.
3. Under **🚗 Scheduled EV Charging**, expand your car (or click *➕ Add Schedule*):
   * **Active Schedule:** Check to enable the schedule.
   * **Name:** Give the car or schedule a name (e.g., *Skoda*, *Tesla*).
   * **Weekdays:** Select which days of the week charging should occur (Monday–Sunday, multi-select supported).
   * **Time Window:** Drag the time slider (0–24) to select start and end times (e.g., `18:00 - 24:00` or `22:00 - 06:00`). The algorithm automatically supports windows crossing midnight!
   * **Max Charge Power (kW):** Enter the charger's/car's max power in kW (e.g., `11.0` kW).
   * **Repeat Weekly:** Check for a recurring weekly schedule. Leave unchecked to save as a one-time charge that is automatically cleaned up after the date passes.
   * **Pause Schedule:** A schedule can be paused temporarily without losing your settings (shown as ⏸️ *Schedule is paused*).
   * *(Multiple cars are supported – you can maintain separate schedules for each vehicle in your household).*

### How the AI and optimizer work behind the scenes:
* **Pre-buying cheap electricity:** The AI factors the expected EV load into its forecast. It pre-charges the home battery during the cheapest hours before the charging window and avoids draining the home battery right before the car plugs in.
* **Virtual Load Balancing (Main Fuse Protection):** The optimizer automatically subtracts the house's other estimated load from the car's configured power based on your main fuse (*Settings → Solar & Property*, with a 10% safety margin). The car's allocated power in the simulation becomes `min(max_kw, max(0, fuse_kw - house_load))`. This ensures the optimization never plans for a higher total load than your main fuse can handle.
* **No phantom load in real time:** If the car is not actually plugged in at the moment (`is_ev_charging: False` from Home Assistant), no fictional load is added in real time. Solar surplus or battery charging is never mistakenly blocked if you arrive home late.
* **Automatic cancellation after 60 minutes:** If we are inside a scheduled window and 60 minutes have passed since the scheduled start time without the car starting to charge (`is_ev_charging: False`), the schedule is automatically cancelled for the rest of the night. This frees up the home battery so it is not locked unnecessarily for a car that is away or already full.
* **Battery priority (HOLD while charging):** Once the car is charging, the home battery is placed in `HOLD` so its cycles are preserved for the household. If there is a direct solar surplus large enough to cover both the house and the car, the optimizer automatically switches to `IDLE` so the home battery can absorb the surplus!

---

<a id="realtime-protection"></a>
## 🚗 Option 2: Real-Time EV Protection (Basic in HA)

Regardless of whether you use **Option 1** (Web App schedule) or **Option 3** (Dynamic V2 schedule), it is strongly recommended to configure your EV charger sensor in Home Assistant.

### How to set it up:
1. Go to *Settings → Devices & Services → Battery Optimizer Light Plus → Configure*.
2. Select your charger's sensor under **EV Charging Sensor** (your charger's power meter in Watts/kW or its binary charging status sensor).

### How it works:
* When the charger draws power (`> 0 W` or status `charging`/`on`), the integration detects it in real time and signals `is_ev_charging: True` to the cloud.
* By default, the home battery is placed in `HOLD` so it never discharges into your EV.
* If your solar panels produce more power than the house and car consume combined (`solar > house + car`), the system automatically switches to `IDLE` so the excess charges the home battery instead of being exported to the grid!

### 🏠 House Load Support While EV Charging

If you select your EV charger's **power sensor (W or kW)** instead of a simple on/off sensor, the home battery can continue supporting the house (and shaving peaks from e.g. an oven or heat pump) **without discharging into the EV**.

* **1 EV charger:** Select the charger's power sensor (W/kW) under **EV Charging Sensor** *(or under Car 1 if using dynamic charging – do not select it in both places)*.
* **2 EV chargers:** Leave **EV Charging Sensor** empty and select each charger's power sensor under **Is Charging Sensor (Car 1)** and **Is Charging Sensor (Car 2)**. *(Alternatively: create a sum template sensor in Home Assistant for both chargers and select it under EV Charging Sensor.)*
* **No power sensor available?** A standard on/off sensor works great – the home battery will simply pause completely while the car charges. The same fallback applies automatically if you have two cars and only one reports power.
* **Important:** Prefer a **local** power sensor that updates quickly (within 30 seconds), and do not assign two different power sensors to the same car.

---

<a id="dynamic-charging-ha"></a>
## 🚗 Option 3: Dynamic EV Charging (V2 in HA)

For drivers with varying daily needs who want the cloud to dynamically calculate the cheapest possible charging schedule as soon as the cable is plugged in. Supports up to two cars simultaneously.

![Dynamic EV Charging (V2 in Home Assistant) – Configuration Overview](dynamic_ev_charging_v2_guide.svg)

### Step-by-Step Guide (1 or 2 cars)

#### Step 1: Create Helpers
Create the following Helpers in Home Assistant (*Settings → Devices & Services → Helpers*) to define your charging needs. For two cars, create two sets (e.g., with suffixes `_car1` and `_car2`):
- `input_number` for target energy in kWh (e.g., `input_number.ev_target_kwh_car1`). Range: 0–100.
- `input_number` for the car's max charging power in kW (e.g., `input_number.ev_max_kw_car1`). Range: 0–22.
- `input_datetime` for desired departure time (e.g., `input_datetime.ev_depart_time_car1`). Set to Time only.

#### Step 2: Connect in the Integration
1. Go to *Settings → Devices & Services*.
2. Click **Configure** on Battery Optimizer Light Plus.
3. Select your Helpers from the dropdowns for **Car 1**. Also configure:
   - **On/Off only – fixed max power (`ev_c1_fixed_power`):** Check this if your charger or vehicle control only supports On/Off at full power (e.g., basic GARO wallboxes or vehicle APIs without dynamic amperage throttling). The planner will then schedule whole full-power blocks without partial-power quarters, avoid short-cycling relay chatter, and **automatically sequence two cars** so your main fuse is never overloaded.
   - **Cable Connected Sensor (`cable_connected`):** A `binary_sensor` or `sensor` from either your **EV charger** or your **car's integration** in Home Assistant showing when the cable is plugged in (e.g., `on`, `connected`, `plugged_in`, `EV Connected`, or `Waiting for EV`).
   - **Is Charging Sensor (`is_charging`):** A `binary_sensor`, `sensor` (status or power in W > 0), or `switch` from the charger or car integration showing when the car is actively drawing power (e.g., `on`, `charging`, `boosting`, or `> 0 W`).
4. *(Have a second car?)* Fill in the corresponding dropdowns for **Car 2** further down on the same page.

> **Tip – Sensors from a car integration or EV charger:**
> If your charger lacks per-car smart sensors (e.g., older or load-balanced GARO groups), you can pull the sensors directly from your **car's integration** in Home Assistant:
> * **MyŠkoda:** Cable connected = `binary_sensor.<car>_charger_connected`, Charging = `sensor.<car>_charging_state` (or `switch.<car>_charging`).
> * **Renault:** Cable connected = `binary_sensor.<car>_plugged_in`, Charging = `binary_sensor.<car>_charging`.
> * **myenergi Zappi:** Select `sensor.myenergi_zappi_<serial>_plug_status` (*Plug status*).

#### Step 3: How It Works in Practice
1. **You plug in the cable:** Your `cable_connected` sensor turns `on` (also works immediately if the cable is already plugged in when you save settings or restart Home Assistant).
2. **Schedule is created (and updated automatically):** The integration reads your Helpers and calculates the cheapest charging timeline. If you change target kWh, departure time, or max kW while the car is plugged in, the schedule recalculates automatically after a few seconds! If you plug in both cars, a coordinated schedule is generated that respects your main fuse configured in the web app.
3. **Charges as much as time allows ("Best Effort"):** If you plug in late or request more kWh than can physically be delivered before departure (considering the car's max power and your main fuse), planning is not aborted – instead, the optimizer schedules maximum possible charging across all available time until departure.
4. **Data & control sensors are exposed automatically:**
   - **Ready-to-use binary sensors for automations:** The integration automatically creates `binary_sensor.optimizer_light_ev_car1_active` (and `..._ev_car2_active` for Car 2). It turns `on` during **every** scheduled charging block and `off` during pauses between blocks and once complete – exposing `car_name`, `target_kw`, `current_start`, `current_end`, `next_start`, `next_end`, and `is_preliminary` as attributes.
   - **Full timeline:** The dynamic V2 schedule is stored in `sensor.optimizer_light_ev_schedule` (the `schedules` attribute) and is synced continuously from the cloud. *(Note that fixed weekly schedules from Option 1 in the web app are handled internally by the cloud and are not shown in this sensor).*

#### Step 4: Your Automation (Start & Stop Across All Scheduled Blocks)
Create one automation per car listening to `binary_sensor.optimizer_light_ev_car1_active` (and `car2_active`). Because the binary sensor automatically switches between `on` and `off` at the exact start and end of every scheduled block, you need no complex Jinja templates and automatically get both **start and stop** between cheap periods.

> **Tip:** Go to *Automations → Create Automation → Click the three dots in the top-right corner and select "Edit in YAML"*. Then paste the variant below that matches your charger. (Variant A can also be created entirely in the visual UI without YAML!)

##### Variant A: Simple On/Off Charger or Vehicle Control (e.g., GARO, MyŠkoda, Renault)
First check **On/Off only – fixed max power** for the car under *Configure*. No `number.set_value` is needed:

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
          # Replace with your charger switch or car charging switch
          # (e.g. switch.<skoda>_charging, or button.press for button.<renault>_start_charging)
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

##### Variant B: Charger with Dynamic Power Control (e.g., Easee, Zaptec)
Leave **On/Off only** unchecked if your charger supports stepless current/power throttling. This automation automatically adjusts power whenever `target_kw` changes and stops charging during pauses:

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
          # 1. Set charger power based on cloud optimization
          # (If your charger takes Amps on 3-phase instead of kW, divide target_kw by 0.69)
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

*(For **Car 2**, create an identical automation replacing `binary_sensor.optimizer_light_ev_car1_active` with `binary_sensor.optimizer_light_ev_car2_active` and targeting your second charger/car.)*

> **Backwards compatibility (`sensor.optimizer_light_ev_schedule`):** If you already have an automation following the previous model reading `sensor.optimizer_light_ev_schedule`, **it will continue to work just as before** – the sensor and its `schedules` attribute are completely unchanged. We recommend migrating to `binary_sensor.optimizer_light_ev_car1_active` / `car2_active` above over time since it is simpler and handles all blocks automatically, but if you prefer to keep reading `ev_schedule` directly, an improved version that handles multiple blocks, pauses, and power changes is available below.

<details>
<summary>Alternative for existing / advanced users: Improved automation using <code>sensor.optimizer_light_ev_schedule</code></summary>

Unlike the older example (which only read the first slot `schedules[car_name][0]`), this version loops through **all** scheduled blocks, automatically stops charging during pauses between blocks, and updates `charge_kw` when power changes:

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
          # 1. Set charger power based on the active block (remove this step for On/Off-only chargers)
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

#### Step 5: Display the Charging Schedule as a Table in Your Home Assistant Dashboard
To view your planned charging windows directly in Home Assistant, add a built-in **Markdown card** (no external add-ons required) to your Dashboard:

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
