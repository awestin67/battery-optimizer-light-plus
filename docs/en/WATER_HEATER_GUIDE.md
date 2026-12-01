# 🚿 Smart Water Heater Optimization (VVB Boost)

[← Back to README](../../README.md) · 🌐 English | [Svenska](../WATER_HEATER_GUIDE.md)

When the integration is running, two entities are automatically created for smart water heater control:
* `binary_sensor.optimizer_light_vvb_boost`: Switches to `on` when the optimizer commands extra water heating (e.g., during cheap electricity hours or solar surplus when the home battery is full).
* `sensor.optimizer_light_vvb_orsak`: Shows the current reason in plain text (e.g., *"Solöverskott (1.4 kW) | Batteri 94%"*).

## Controlling Your Water Heater / Heat Pump

There are two ways to connect your hardware:

* **Option 1 (Easiest – Directly in Integration Settings):**
  Go to *Settings → Devices & Services → Battery Optimizer Light Plus → Configure*:
  - Select your switch under **Water Heater / Heat Pump Boost Switch**. The integration will automatically turn the switch on and off for you in real time!
  - *(Optional)* Select your temperature sensor under **Water Heater Temperature Sensor**. The temperature is sent to the cloud so boost is automatically blocked if the tank reaches the configured maximum temperature (e.g., 65 °C).

* **Option 2 (Via Automation):**
  If you have advanced conditions or want to control scripts/climate entities, leave the switch field empty and create a standard Home Assistant automation triggered by `binary_sensor.optimizer_light_vvb_boost`:

## 1. Automation: IVT / Heat Pump (Extra Hot Water / SG Ready)
Connect the signal to your heat pump's boost switch or SG Ready input:

```yaml
alias: "🚿 IVT Extra Hot Water (Smart VVB)"
description: "Activates heat pump hot water boost during cheap electricity or solar surplus"
trigger:
  - platform: state
    entity_id: binary_sensor.optimizer_light_vvb_boost
condition: []
action:
  - if:
      - condition: state
        entity_id: binary_sensor.optimizer_light_vvb_boost
        state: "on"
    then:
      - service: switch.turn_on
        target:
          entity_id: switch.ivt_extra_varmvatten   # <-- Your IVT boost switch entity
    else:
      - service: switch.turn_off
        target:
          entity_id: switch.ivt_extra_varmvatten   # <-- Your IVT boost switch entity
mode: restart
```

## 2. Automation: Immersion Heater / Auxiliary Tank (Shelly Relay / Contactor)
If you control an immersion heater or auxiliary water heater via a Shelly relay or contactor:

```yaml
alias: "🚿 Water Heater Contactor (Smart VVB)"
description: "Turns on the water heater during cheap electricity or solar surplus"
trigger:
  - platform: state
    entity_id: binary_sensor.optimizer_light_vvb_boost
condition: []
action:
  - if:
      - condition: state
        entity_id: binary_sensor.optimizer_light_vvb_boost
        state: "on"
    then:
      - service: switch.turn_on
        target:
          entity_id: switch.shelly_extra_vvb       # <-- Your Shelly switch entity
    else:
      - service: switch.turn_off
        target:
          entity_id: switch.shelly_extra_vvb       # <-- Your Shelly switch entity
mode: restart
```

## 3. Home Assistant Dashboard Card (Example)
```yaml
type: entities
title: 🚿 Water Heater Optimization
entities:
  - entity: binary_sensor.optimizer_light_vvb_boost
    name: VVB Boost Status
  - entity: sensor.optimizer_light_vvb_orsak
    name: Reason
  - entity: switch.extra_vvb
    name: Water Heater / Boost Switch
```
