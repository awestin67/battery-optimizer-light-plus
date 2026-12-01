# 📖 Guide: Dynamic Export Limitation (Zero Export) for SolarEdge & AC-Coupled Solar

[← Back to README](../../README.md) · 🌐 English | [Svenska](../SOLAREDGE_ZERO_EXPORT_GUIDE.md)

This guide explains how to protect your installation against **negative electricity prices** when you have an AC-coupled system, such as a **Sonnen battery** paired with a separate solar inverter like **SolarEdge**.

---

## 📌 Background: Why Is Separate Control Needed for SolarEdge?

In a **hybrid system** (where solar panels and battery are connected to the same inverter), Battery Optimizer Light handles export limitation internally.

However, in an **AC-coupled system** (where solar panels are on a separate SolarEdge inverter and the battery is a separate unit like Sonnen):
1. **While the battery has available capacity:** Sonnen detects solar surplus at the grid meter and charges the battery from the AC bus. No export occurs.
2. **Once the battery reaches 100% full:** Sonnen cannot absorb any more energy. Since Sonnen has no direct control cable to SolarEdge, SolarEdge continues feeding solar power into the grid. During negative electricity prices, this means you pay to export electricity.

To solve this, the cloud calculates a **dynamic export limit** in real time and publishes it in Home Assistant on:
👉 `sensor.optimizer_light_dynamic_export_limit` (kW)

* **When the price is > 0 (or there is no negative-price risk):** The sensor is unrestricted (`unknown`).
* **When the price is < 0:** The sensor reports `House load + what the battery can still absorb`.
* **When the battery reaches 100% during negative prices:** The sensor drops to only **the house's actual load** (keeping net grid exchange at 0 W).

---

## 🚀 Method 1: Use Our Ready-Made Blueprint (Easiest)

We include a ready-to-use Home Assistant Blueprint in this repository that handles everything in just a few clicks.

### 1. Import the Blueprint
Copy the link below and add it under **Settings → Automations & Scenes → Blueprints → Import Blueprint** in Home Assistant:

```text
https://github.com/awestin67/battery-optimizer-light-plus/blob/main/blueprints/automation/solaredge_zero_export.yaml
```

*(Or copy [`blueprints/automation/solaredge_zero_export.yaml`](../../blueprints/automation/solaredge_zero_export.yaml) to your Home Assistant instance under `/config/blueprints/automation/solaredge_zero_export.yaml`).*

### 2. Create an Automation from the Blueprint
1. Select **Create Automation** from the Blueprint.
2. Select your SolarEdge active power limit entity (e.g., `number.solaredge_active_power_limit`).
3. Enter your inverter's rated capacity in kW (e.g., `15` for a SolarEdge SE15k, or `10` for SE10k).
4. Click **Save**. Done!

---

## 🛠️ Method 2: Manual Home Assistant Automation (YAML)

If you prefer adding the automation manually in `automations.yaml`, use the following YAML:

```yaml
alias: ☀️ SolarEdge - Dynamic Export Limitation (Zero Export)
description: Adjusts SolarEdge Active Power Limit during negative prices based on Battery Optimizer Light.
trigger:
  - platform: state
    entity_id: sensor.optimizer_light_dynamic_export_limit
variables:
  # Change to your inverter's rated capacity in kW (e.g., 10.0 or 15.0)
  inverter_capacity_kw: 15.0
  raw_state: "{{ states('sensor.optimizer_light_dynamic_export_limit') }}"
action:
  - choose:
      # 1. Normal prices (no negative price) -> Restore SolarEdge to 100%
      - conditions:
          - condition: template
            value_template: >
              {{ raw_state in ['unknown', 'unavailable', 'none', 'None', ''] or not (raw_state | is_number) }}
        sequence:
          - service: number.set_value
            target:
              entity_id: number.solaredge_active_power_limit
            data:
              value: 100

      # 2. Negative prices active -> Set limit as % of rated capacity
      - conditions:
          - condition: template
            value_template: >
              {{ raw_state | is_number }}
        sequence:
          - service: number.set_value
            target:
              entity_id: number.solaredge_active_power_limit
            data:
              value: >
                {% set limit_kw = raw_state | float(0) %}
                {% set cap = inverter_capacity_kw | float(15) %}
                {% if cap > 0 %}
                  {% set pct = ((limit_kw / cap) * 100) | round(0) | int %}
                  {{ [ [pct, 0] | max, 100 ] | min }}
                {% else %}
                  100
                {% endif %}
mode: restart
```

---

## 🏠 Method 3: For Homey Pro & MQTT Users

If you run **Homey Pro** as your main smart home hub, you can control SolarEdge via Homey and MQTT:

1. **Publish the sensor to Homey:** Use Home Assistant's MQTT Statestream or MQTT Hub to publish `homeassistant/sensor/optimizer_light_dynamic_export_limit/state`.
2. **Create an Advanced Flow in Homey:**
   * **Trigger:** *When a message is received on topic `homeassistant/sensor/optimizer_light_dynamic_export_limit/state`*.
   * **Filter:** Check that the message is not identical to a local tag `last_export_limit` (reduces unnecessary calls).
   * **Condition:**
     * If the value is `unknown` → Set SolarEdge Active Power Limit to **100%**.
     * If the value is numeric → Calculate the percentage using:
       `{{round(Message received from topic / 15 * 100)}}`
       and send the *Set Active Power Limit* command to SolarEdge.
     * Update `last_export_limit`.

---

## 🧪 How to Test That Control Works

1. Go to **Developer Tools → States** in Home Assistant.
2. Locate `sensor.optimizer_light_dynamic_export_limit`.
3. Manually set the state to e.g. `3.0`.
4. Verify that `number.solaredge_active_power_limit` immediately updates to the expected percentage (e.g., `20%` for a 15 kW inverter: 3 / 15 = 20%).
5. Set the state back to `unknown` and verify that SolarEdge returns to `100%`.
