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

![Dynamic EV Charging (V2 in Home Assistant) – Configuration Overview](../dynamisk_elbilsladdning_v2_guide.jpg)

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
2. **Schedule is created (and updated automatically):** The integration reads your Helpers and calculates the cheapest charging timeline. If you change target kWh, departure time, or max kW while the car is plugged in, the schedule recalculates automatically after a few seconds! If you plug in both cars, a coordinated schedule is generated for both simultaneously.
3. **Charges as much as time allows ("Best Effort"):** If you plug in late or request more kWh than can physically be delivered before departure (considering the car's max power and your main fuse), planning is not aborted – instead, the optimizer schedules maximum possible charging across all available time until departure.
4. **Data is exposed:** The dynamic V2 schedule is stored in `sensor.optimizer_light_ev_schedule` (the `schedules` attribute contains start and end times for your cars) and is also synced continuously from the cloud. *(Note that fixed weekly schedules from Option 1 in the web app are handled internally by the cloud and are not shown in this sensor).*

#### Step 4: Your Automation (Example)
Create an automation in Home Assistant for each car. Use a `Template` trigger to trigger at the scheduled start time, and optionally set the charger's power (`charge_kw`) to the optimal value calculated by the cloud!

> **Tips if controlling via a car integration (or if your charger lacks power control):**
> * If your charger runs at a fixed power (e.g., 11 kW) and has no `number` entity for power/current control in Home Assistant, simply **remove step 1 (`service: number.set_value`)** in the `action:` block below.
> * You can also start/stop charging directly via your **car's integration** instead of the wallbox (e.g., `switch.turn_on` on `switch.<skoda>_charging` or `button.press` on `button.<renault>_start_charging`).

> **Tip:** Go to *Automations → Create Automation → Click the three dots in the top-right corner and select "Edit in YAML"*. Then paste the code below.

In the template below, enter the **exact same car name** that you configured in the integration:

```yaml
# ==========================================
# AUTOMATION 1: Start EV Charger (Car 1)
# ==========================================
alias: "EV: Start Charging Car 1"
trigger:
  - platform: template
    value_template: >-
      {% set car_name = 'My First Car' %}  # Replace with the exact name configured in the integration
      {% set schedules = state_attr('sensor.optimizer_light_ev_schedule', 'schedules') %}
      {% if schedules and car_name in schedules and schedules[car_name]|length > 0 %}
        {% set start_time = as_timestamp(schedules[car_name][0]['start']) %}
        {{ now().timestamp() >= start_time }}
      {% else %}
        false
      {% endif %}
action:
  # 1. Set charger power based on cloud optimization
  - service: number.set_value
    target:
      # Replace with your charger's power/current limit entity (e.g., number.easee_dynamic_circuit_limit)
      entity_id: number.your_charger_power_car1
    data:
      value: >-
        {% set car_name = 'My First Car' %}
        {{ state_attr('sensor.optimizer_light_ev_schedule', 'schedules')[car_name][0]['charge_kw'] }}
  # 2. Turn on charging
  - service: switch.turn_on
    target:
      # Replace with your charger's start/stop switch entity (e.g., switch.easee_is_enabled)
      entity_id: switch.your_charger_car1

# ==========================================
# AUTOMATION 2: Start EV Charger (Car 2)
# ==========================================
alias: "EV: Start Charging Car 2"
trigger:
  - platform: template
    value_template: >-
      {% set car_name = 'My Second Car' %}  # Replace with the exact name configured in the integration
      {% set schedules = state_attr('sensor.optimizer_light_ev_schedule', 'schedules') %}
      {% if schedules and car_name in schedules and schedules[car_name]|length > 0 %}
        {% set start_time = as_timestamp(schedules[car_name][0]['start']) %}
        {{ now().timestamp() >= start_time }}
      {% else %}
        false
      {% endif %}
action:
  # 1. Set charger power
  - service: number.set_value
    target:
      # Replace with the power entity for charger #2
      entity_id: number.your_charger_power_car2
    data:
      value: >-
        {% set car_name = 'My Second Car' %}
        {{ state_attr('sensor.optimizer_light_ev_schedule', 'schedules')[car_name][0]['charge_kw'] }}
  # 2. Turn on charging
  - service: switch.turn_on
    target:
      # Replace with the start/stop entity for charger #2
      entity_id: switch.your_charger_car2
```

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
