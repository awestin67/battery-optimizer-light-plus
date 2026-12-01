# 📊 Dashboard Examples

[← Back to README](../../README.md) · 🌐 English | [Svenska](../DASHBOARD_EXAMPLES.md)

## 🤖 AI Summary

Because Home Assistant limits standard sensor states to 255 characters, the full AI-generated summary is stored safely in the sensor's *attributes*. To display it cleanly on your Dashboard, use a built-in **Markdown card**.

Add a new manual card to your Dashboard and paste the following YAML:

```yaml
type: markdown
title: 🤖 AI Summary
content: >
  {{ state_attr('sensor.optimizer_light_ai_summary', 'summary_text') }}
```

## 📅 Next Scheduled Action

To get a clean text string showing the *next* scheduled action (e.g., `"↳ Scheduled: 🟢 CHARGE at 14:00"`), you can add a custom Template Sensor in Home Assistant.

Add the following to your `configuration.yaml` (under `template:`):

```yaml
template:
  - sensor:
      - name: "Battery Optimizer Next Action"
        icon: mdi:calendar-arrow-right
        state: >
          {% set action = states('sensor.optimizer_light_next_action') %}
          {% set time_str = states('sensor.optimizer_light_next_action_time') %}

          {% if action and time_str and action not in ['None', 'unknown', 'unavailable', 'UNKNOWN'] and time_str not in ['None', 'unknown', 'unavailable'] %}
            {% set dt = time_str | as_datetime | as_local %}
            {% if dt %}
              {% set icon = '⚪' %}
              {% if action == 'CHARGE' %}{% set icon = '🟢' %}{% endif %}
              {% if action == 'DISCHARGE' %}{% set icon = '🔴' %}{% endif %}
              {% if action == 'HOLD' %}{% set icon = '🟠' %}{% endif %}

              {% set today = now().date() %}
              {% if dt.date() == today %}
                ↳ Scheduled: {{ icon }} {{ action }} at {{ dt.strftime('%H:%M') }}
              {% else %}
                ↳ Scheduled: {{ icon }} {{ action }} on {{ dt.strftime('%d/%m %H:%M') }}
              {% endif %}
            {% else %}
              ↳ Scheduled: Pending (Time error)
            {% endif %}
          {% else %}
            ↳ Scheduled: Pending
          {% endif %}
```

Then go to **Developer Tools** → **YAML** and click **Template Entities** under YAML configuration reloading. You will now have a new sensor `sensor.battery_optimizer_next_action` that you can display in any standard Entities card on your Dashboard!

## 🚗 Planned EV Charging Schedule

If you use dynamic EV charging (`sensor.optimizer_light_ev_schedule`), you can display a clean table with your cars' planned charging windows, power, and energy using a built-in **Markdown card**:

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

## 📈 ApexCharts

Using the ApexCharts Card component (installed via HACS), you can build a complete visual overview of your battery optimization. Below are three chart examples.

Create a "Manual" card for each YAML block below on your Dashboard:

### 1. Price & Decisions

```yaml
type: custom:apexcharts-card
header:
  show: true
  title: Price & Decisions
graph_span: 3d    # Works well with history = 48h
span:
  start: day
  offset: "-24h"
now:
  show: true
  label: Now
  color: white
stacked: false
apex_config:
  plotOptions:
    bar:
      columnWidth: 100%
  tooltip:
    x:
      format: dd MMM HH:mm
yaxis:
  - min: 0
    decimals: 2
    apex_config:
      title:
        text: SEK
series:
  - entity: sensor.battery_optimizer_graph_data
    name: CHARGE
    type: column
    unit: " SEK"
    color: "#4CAF50"
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const hist = (api.history || []).filter(x => x.action === 'CHARGE').map(x => [new Date(x.timestamp).getTime(), x.price_sek]);
        const fore = (api.forecast || []).filter(x => x.action === 'CHARGE').map(x => [new Date(x.timestamp).getTime(), x.price_sek]);
        return hist.concat(fore);
      });
  - entity: sensor.battery_optimizer_graph_data
    name: DISCHARGE
    type: column
    unit: " SEK"
    color: "#F44336"
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const hist = (api.history || []).filter(x => x.action === 'DISCHARGE').map(x => [new Date(x.timestamp).getTime(), x.price_sek]);
        const fore = (api.forecast || []).filter(x => x.action === 'DISCHARGE').map(x => [new Date(x.timestamp).getTime(), x.price_sek]);
        return hist.concat(fore);
      });
  - entity: sensor.battery_optimizer_graph_data
    name: HOLD
    type: column
    unit: " SEK"
    color: "#FF9800"
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const hist = (api.history || []).filter(x => x.action === 'HOLD').map(x => [new Date(x.timestamp).getTime(), x.price_sek]);
        const fore = (api.forecast || []).filter(x => x.action === 'HOLD').map(x => [new Date(x.timestamp).getTime(), x.price_sek]);
        return hist.concat(fore);
      });
  - entity: sensor.battery_optimizer_graph_data
    name: IDLE
    type: column
    unit: " SEK"
    color: "#9E9E9E"
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const hist = (api.history || []).filter(x => x.action === 'IDLE').map(x => [new Date(x.timestamp).getTime(), x.price_sek]);
        const fore = (api.forecast || []).filter(x => x.action === 'IDLE').map(x => [new Date(x.timestamp).getTime(), x.price_sek]);
        return hist.concat(fore);
      });
```

### 2. Battery Level (SoC) & Power

```yaml
type: custom:apexcharts-card
header:
  show: true
  title: Battery Level (SoC) & Power
graph_span: 3d    # Works well with history = 48h
span:
  start: day
  offset: "-24h"
now:
  show: true
  label: Now
  color: white
yaxis:
  - id: soc
    min: 0
    max: 100
    decimals: 0
    apex_config:
      title:
        text: "%"
  - id: power
    opposite: true
    min: 0
    decimals: 1
    apex_config:
      title:
        text: kW
series:
  - entity: sensor.battery_optimizer_graph_data
    name: SoC (History)
    unit: " %"
    type: line
    yaxis_id: soc
    color: "#FFFFFF"
    stroke_width: 2
    extend_to: false
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const now = new Date().getTime();
        return (api.history || []).filter(x => new Date(x.timestamp).getTime() <= now).map(x => {
          let soc = x.reported_soc;
          if (soc > 90 && x.reason && x.reason.includes('Tomt')) soc = 0;
          return [new Date(x.timestamp).getTime(), soc];
        });
      });
  - entity: sensor.battery_optimizer_graph_data
    name: SoC (Forecast)
    unit: " %"
    type: line
    yaxis_id: soc
    color: "#00BCD4"
    stroke_width: 2
    extend_to: false
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const fore = (api.forecast || []).map(x => [new Date(x.timestamp).getTime(), x.simulated_soc]);
        const hist = api.history || [];
        if (hist.length > 0 && fore.length > 0) {
          fore.unshift([new Date(hist[hist.length - 1].timestamp).getTime(), hist[hist.length - 1].reported_soc]);
        }
        return fore;
      });
  - entity: sensor.battery_optimizer_graph_data
    name: Solar (History)
    unit: " kW"
    type: area
    yaxis_id: power
    color: "#FFD700"
    opacity: 0.2
    stroke_width: 1
    extend_to: false
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const now = new Date().getTime();
        return (api.history || []).filter(x => x.solar_kw !== undefined && new Date(x.timestamp).getTime() <= now).map(x => [new Date(x.timestamp).getTime(), x.solar_kw]);
      });
  - entity: sensor.battery_optimizer_graph_data
    name: Solar (Forecast)
    unit: " kW"
    type: area
    yaxis_id: power
    color: "#FFD700"
    opacity: 0.2
    stroke_width: 1
    extend_to: false
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const fore = (api.forecast || []).map(x => [new Date(x.timestamp).getTime(), x.solar_kw]);
        const hist = (api.history || []).filter(x => x.current_solar_kw !== undefined);
        if (hist.length > 0 && fore.length > 0) {
          fore.unshift([new Date(hist[hist.length - 1].timestamp).getTime(), hist[hist.length - 1].current_solar_kw]);
        }
        return fore;
      });
  - entity: sensor.battery_optimizer_graph_data
    name: House Consumption (Base Load)
    unit: " kW"
    type: line
    yaxis_id: power
    color: "#FF5722"
    stroke_width: 2
    extend_to: false
    show:
      legend_value: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const hist = (api.history || []).filter(x => x.house_base_load_kw !== undefined).map(x => [new Date(x.timestamp).getTime(), x.house_base_load_kw]);
        const fore = (api.forecast || []).filter(x => x.base_load_kw !== undefined).map(x => [new Date(x.timestamp).getTime(), x.base_load_kw]);
        return hist.concat(fore);
      });
```

### 3. Savings Last 24h

```yaml
type: custom:apexcharts-card
header:
  show: true
  title: Savings Last 24h
graph_span: 2d    # Works well with history = 48h
span:
  start: day
  offset: "-24h"
yaxis:
  - id: bar
    decimals: 2
    apex_config:
      title:
        text: SEK
apex_config:
  plotOptions:
    bar:
      columnWidth: 100%
      colors:
        ranges:
          - from: -100000
            to: -0.001
            color: "#FFC107"
          - from: 0
            to: 100000
            color: "#4CAF50"
series:
  - entity: sensor.battery_optimizer_graph_data
    name: Savings (1h)
    type: column
    unit: " SEK"
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        const hourly = {};
        const now = new Date().getTime();
        (api.history || []).forEach(x => {
          const ts = new Date(x.timestamp).getTime();
          if (ts > now || typeof x.savings_sek !== 'number') return;
          const dt = new Date(ts);
          dt.setMinutes(0, 0, 0);
          const key = dt.getTime();
          hourly[key] = (hourly[key] || 0) + x.savings_sek;
        });
        const expandedData = [];
        Object.entries(hourly).forEach(([ts, val]) => {
          if (Math.abs(val) > 0.01) {
            for (let i = 0; i < 11; i++) {
              expandedData.push([Number(ts) + i * 5 * 60 * 1000, val]);
            }
          }
        });
        return expandedData.sort((a, b) => a[0] - b[0]);
      });
  - entity: sensor.battery_optimizer_graph_data
    name: Accumulated Total
    unit: " SEK"
    type: line
    color: "#00BCD4"
    stroke_width: 3
    extend_to: false
    data_generator: >
      const ha = document.querySelector('home-assistant') || document.querySelector('hc-main');
      const hassObj = (typeof hass !== 'undefined' && hass) || (ha && ha.hass);
      const token = hassObj && hassObj.auth && hassObj.auth.data ? hassObj.auth.data.access_token : '';
      return fetch('/api/battery_optimizer_graph_data', { headers: token ? { 'Authorization': 'Bearer ' + token } : {} }).then(r => r.json()).then(d => {
        const api = Object.values(d)[0] || {};
        let sum = 0;
        const now = new Date().getTime();
        const start = new Date();
        start.setHours(0, 0, 0, 0);
        start.setDate(start.getDate() - 1);
        const startTime = start.getTime();
        const filtered = (api.history || []).filter(x => {
          const ts = new Date(x.timestamp).getTime();
          return ts >= startTime && ts <= now && typeof x.savings_sek === 'number';
        });
        const data = filtered.map(x => {
          sum += (x.savings_sek || 0);
          return [new Date(x.timestamp).getTime(), sum];
        });
        data.unshift([startTime, 0]); // Ensures the line starts exactly at 0 at t=0
        return data;
      });
```
