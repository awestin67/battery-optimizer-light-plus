# 📖 Setup Guide: Generic Battery Optimizer Light

[← Back to README](../../README.md) · 🌐 English | [Svenska](../GENERIC_BATTERY_SETUP.md)

This guide is written for users who want to install and configure the **Battery Optimizer Light Plus** integration in Home Assistant for a battery/inverter brand that does not have native control support (e.g., Sungrow, Fronius, GoodWe, etc.). You do this by selecting the **"Generic / Other (No local control)"** platform during setup.

When you choose *Generic*, the integration operates in **passive mode (Read-Only)**. It monitors your battery state and grid energy flow, communicates with the cloud (which builds the optimal price plan based on Nord Pool prices, solar forecasts, and EV charging), and exposes the smart decisions back to Home Assistant as sensors.

You then create a small automation in Home Assistant to "translate" the integration's sensor decisions (e.g., `CHARGE`, `HOLD`, `DISCHARGE`) into the specific registers and service calls your inverter expects.

---

## Step 1: Prerequisites Before Installation
For the cloud service to make accurate economic calculations and know how much energy is flowing in your home, you **must** have three (3) specific sensors ready in Home Assistant before starting:

1. **Battery State of Charge (SoC):**
   - A sensor showing percentage (`%`), e.g., `sensor.my_battery_soc`.
   - Must be a number between 0 and 100.
2. **Battery Power (In/Out):**
   - A sensor showing real-time power flowing to/from the battery in **Watts (W)**.
   - **IMPORTANT (Sign Convention):** The sensor must report a negative value (`-`) when the battery is *charging*, and a positive value (`+`) when the battery is *discharging*. If your inverter uses the opposite sign convention, you can enable **"Invert Battery Sensor"** in the integration settings (or create a template sensor that multiplies by `-1`).
3. **House Grid Exchange (Grid In/Out):**
   - A sensor showing your grid meter power in **Watts (W)**.
   - **IMPORTANT (Sign Convention):** The sensor must report a negative value (`-`) when the house is *selling/exporting* power, and a positive value (`+`) when the house is *buying/importing* power. (If inverted, you can enable **"Invert Grid Sensor"** during setup.)

Once you have these three sensors ready and following the sign conventions, you are ready for the next step!

---

## Step 2: Install & Configure in Home Assistant
1. Go to **Settings → Devices & Services → Add Integration**.
2. Search for *Battery Optimizer Light Plus*.
3. Select **Generic / Other (No local control)** as your battery type.
4. Paste your **API Key** (created in the cloud web dashboard).
5. Map the three sensors you prepared in Step 1 using the dropdown menus.
6. If you also use EV Charging or Solar / Water Heater features, configure those optional sensors on the same page.
7. Finish setup. The integration now creates all necessary `sensor.optimizer_light_*` entities in the background.

---

## Step 3: Automate Your Battery
Because the integration is in *Generic* mode, it will not touch your inverter. You need to create an automation that listens to `sensor.optimizer_light_action` and executes the right action on your inverter.

### The 4 Operating Modes
The `sensor.optimizer_light_action` sensor takes one of four states every 5-minute interval:
- `CHARGE`: The battery should be charged from the grid (electricity is very cheap right now).
- `DISCHARGE`: The battery should be force-discharged to the grid (price spike / profitable export).
- `HOLD`: The battery should be paused (neither charging nor discharging, e.g., overnight while waiting for the morning price peak).
- `IDLE`: The battery should return to its default mode (automatically maximize solar self-consumption).

For `CHARGE` and `DISCHARGE`, the integration also provides specific power targets for **how fast** to charge or discharge. These values are exposed in `sensor.optimizer_light_charge_target` and `sensor.optimizer_light_discharge_target` (always expressed as positive absolute values in **Watts**, e.g., `3500`).

### The Automation YAML
Below is the simplest way to wire this together in YAML. Copy the code into a new automation and point the `action:` calls to the services or scripts that control your inverter.

```yaml
alias: 🔋 Battery Optimizer Light - Manual Control (Generic)
description: Controls the battery via custom scripts based on optimizer decisions.
mode: single
triggers:
  - trigger: state
    entity_id: sensor.optimizer_light_action
conditions:
  - condition: not
    conditions:
      - condition: state
        entity_id: sensor.optimizer_light_action
        state:
          - unknown
          - unavailable
actions:
  - variables:
      current_action: "{{ states('sensor.optimizer_light_action') }}"
      charge_target: "{{ states('sensor.optimizer_light_charge_target') | int(0) }}"
      discharge_target: "{{ states('sensor.optimizer_light_discharge_target') | int(0) }}"
  - choose:
      - conditions:
          - condition: template
            value_template: "{{ current_action == 'CHARGE' }}"
        sequence:
          # REPLACE the lines below with the service call your inverter requires for charging
          - action: script.your_inverter_charge
            data:
              power: "{{ charge_target }}" # Use this variable to get the target power in W

      - conditions:
          - condition: template
            value_template: "{{ current_action == 'DISCHARGE' }}"
        sequence:
          # REPLACE the lines below with the service call your inverter requires for discharging
          - action: script.your_inverter_discharge
            data:
              power: "{{ discharge_target }}"

      - conditions:
          - condition: template
            value_template: "{{ current_action == 'HOLD' }}"
        sequence:
          # REPLACE: Service call to pause the battery (e.g., set max power to 0 W)
          - action: script.your_inverter_hold
            data: {}

      - conditions:
          - condition: template
            value_template: "{{ current_action == 'IDLE' }}"
        sequence:
          # REPLACE: Service call to restore the inverter to default behavior (Self-Consumption)
          - action: script.your_inverter_auto
            data: {}

    default:
      - action: script.your_inverter_auto
        data: {}
```

## Tips for Success
* The integration updates decisions every 5 minutes. Your automation triggers immediately whenever the state changes (e.g., from `IDLE` to `CHARGE`).
* The power values in `charge_target` and `discharge_target` are already capped by the cloud so they never exceed your configured max battery power and also protect your main fuse (if configured in the web portal). You can safely pass these numbers directly to your inverter.
* You do not need to handle minus signs. The discharge target (`discharge_target`) is always a clean positive Watt value (e.g., `4200`). Whether your inverter expects a positive or negative value can easily be handled inside your own script.

## Example: Companion Scripts (`scripts.yaml`)
Since every inverter brand (Fronius, Sungrow, GoodWe, etc.) is controlled differently, you must adapt the contents of these scripts to match your hardware. Typically this involves setting a `number` entity for power and changing an operating mode via a `select` entity or Modbus command.

Make sure the script IDs (`your_inverter_auto`, etc.) match the ones called in the automation above. Here is a concrete example of what your `scripts.yaml` can look like:

```yaml
your_inverter_auto:
  alias: "Battery: Auto Mode"
  sequence:
    # Example: Replace with your own entity to return to self-consumption (Auto)
    - action: select.select_option
      target:
        entity_id: select.inverter_mode
      data:
        option: "Auto"

your_inverter_charge:
  alias: "Battery: Force Charge"
  fields:
    power:
      description: Power in Watts
      default: 0
  sequence:
    # Example: 1. Set inverter to manual charging mode
    - action: select.select_option
      target:
        entity_id: select.inverter_mode
      data:
        option: "Manual Charge"
    # Example: 2. Set the power in Watts (passed automatically from the automation)
    - action: number.set_value
      target:
        entity_id: number.inverter_charge_power
      data:
        value: "{{ power }}"

your_inverter_discharge:
  alias: "Battery: Force Discharge"
  fields:
    power:
      description: Power in Watts
      default: 0
  sequence:
    - action: select.select_option
      target:
        entity_id: select.inverter_mode
      data:
        option: "Manual Discharge"
    - action: number.set_value
      target:
        entity_id: number.inverter_discharge_power
      data:
        value: "{{ power }}"

your_inverter_hold:
  alias: "Battery: Pause (Hold)"
  sequence:
    # A battery is often paused by enabling manual mode while setting max power to 0 W
    - action: select.select_option
      target:
        entity_id: select.inverter_mode
      data:
        option: "Manual Discharge"
    - action: number.set_value
      target:
        entity_id: number.inverter_discharge_power
      data:
        value: 0
```
