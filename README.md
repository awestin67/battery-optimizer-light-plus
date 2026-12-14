# 🔋 Battery Optimizer Light Plus

🌐 **Language:** English | [Svenska](README.sv.md)

<img src="https://raw.githubusercontent.com/awestin67/battery-optimizer-light-plus/main/custom_components/battery_optimizer_light_plus/brand/logo.png" alt="Logo" width="200"/>

[![HACS](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate and Test](https://github.com/awestin67/battery-optimizer-light-plus/actions/workflows/run_tests.yml/badge.svg)](https://github.com/awestin67/battery-optimizer-light-plus/actions/workflows/run_tests.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=awestin67&repository=battery-optimizer-light-plus&category=integration)

**Battery Optimizer Light Plus** is a lightweight hybrid solution that connects your Home Assistant instance to a smart cloud optimization service for home batteries.

The system combines **Cloud Intelligence** (price optimization and arbitrage) with **Local Power** (fast real-time peak shaving directly in Home Assistant). Everything is packaged in **one single integration** where you choose your battery brand during setup.

**Contents:** [Features](#features) · [Supported Batteries](#supported-batteries) · [Installation](#installation) · [Sensors](#sensors) · [Troubleshooting](#troubleshooting) · [Guides](#guides)

---

<a id="features"></a>
## ✨ Features

| Feature | Description |
| :--- | :--- |
| 📈 **Price Optimization (Arbitrage)** | Charges when electricity is cheap and sells/discharges when it is expensive, based on spot prices and forecasts. |
| 🛡️ **Smart PeakGuard (Peak Shaving)** | Monitors the house's net load in real time and shaves power peaks locally. Can be paused or adjusted from the cloud and includes built-in hysteresis to prevent oscillation. |
| 🤖 **Zero-Config Automation** | The integration listens to cloud decisions and controls your battery automatically. No YAML scripts or automations required. |
| 📊 **Analytics** | Track savings and power peaks in the [Web Dashboard](https://battery-prod.awestinconsulting.se). |
| 🚫 **Zero Export** | Receives a dynamic export limit (kW) from the cloud so you avoid losing money exporting solar power during negative electricity prices. For AC-coupled solar inverters (e.g., SolarEdge), see the [Blueprint and guide](docs/en/SOLAREDGE_ZERO_EXPORT_GUIDE.md). |
| 🚗 **Smart EV Charging** | Protects the home battery from discharging into your EV (`HOLD`/`IDLE`) and supports **EV-safe house load support & PeakGuard** when your EV charger's power sensor (W/kW) is configured. Supports scheduling in the web app and dynamic charging optimization in HA for 1–2 cars. [Guide](docs/en/SMART_EV_CHARGING_GUIDE.md) |
| 🚿 **Smart Water Heater Optimization (VVB)** | Heats your water heater or triggers heat pump boost / SG Ready during solar surplus and cheap electricity hours. [Guide](docs/en/WATER_HEATER_GUIDE.md) |
| ⏸️ **External Pause (CheckWatt, etc.)** | Point to a pause sensor and the optimizer releases control and sets the battery to `IDLE`. |
| 🔌 **Off-Grid & Power Outages** | The optimizer automatically pauses when the house is off-grid. For Sonnen, this is detected automatically via the battery API. |

<details>
<summary>Which sensor states does the integration recognize?</summary>

* **EV Charging:** `on`, `true`, `1`, `charging`, `boosting`, `på`, `charge`, `sant`, as well as numeric power values `> 0` W.
* **External Pause:** `on`, `true`, `1`, `active`, `yes`, `på`, or `sant`.
</details>

---

<a id="supported-batteries"></a>
## 🔌 Supported Batteries

| Battery | Requires | Control |
| :--- | :--- | :--- |
| ☀️ [Sonnen](#sonnen) | API v2 + Auth-Token | Local API (EMS Site Limits on newer firmware) |
| 🌑 [Huawei Luna2000](#huawei-luna2000) | Official `Huawei Solar` integration | Via Home Assistant |
| ⚡ [Homevolt](#homevolt) | [Homevolt Local](https://github.com/JohNan/homeassistant-homevolt-local) (HACS) | Via Home Assistant |
| 🔌 [Solis Modbus](#solis-modbus) | [Solis Modbus](https://github.com/Pho3niX90/solis_modbus) (HACS) | Via Home Assistant |
| 🔋 [Sigenergy](#sigenergy) | [Sigenergy-Local-Modbus](https://github.com/TypQxQ/Sigenergy-Local-Modbus) (HACS) | Via Home Assistant |
| 🔋 [Solinteg](#solinteg) | [SolaX Inverter Modbus](https://github.com/wills106/homeassistant-solax-modbus) (HACS) | Via Home Assistant |
| ☀️ [Kostal Plenticore](#kostal-plenticore) | Official `Kostal Plenticore` integration + Modbus TCP | Modbus TCP |
| ☁️ [Generic / Light](#generic-light) | Your own sensors and automations | Controlled by you |

For all brands except Generic, most measurement and control entities are found automatically via **Auto-Discovery**.

<a id="sonnen"></a>
### ☀️ Sonnen
Supports all common generations of SonnenBatterie (including **eco 8**, **eco 9**, and **eco 10**). Requires **API v2** to be enabled on the battery.

* **Auth-Token:** Log in to your battery (`http://<IP-ADDRESS>/dash/login`) as *User*, open **Software integration**, enable **JSON API** (Read & Write), and copy your Auth-Token.
* **Older systems (< 1.35.14, e.g., eco 8):** Automatically detected and controlled via classic control (manual setpoints and operating mode switching).
* **Backup Reserve (EM_USOC):** If you use Sonnen's backup feature, the integration reads your reserved level (e.g., 5%). The reserve is hidden locally so the cloud sees your usable window as 0–100%.

  > [!IMPORTANT]
  > Subtract the reserve from your *total battery capacity* when configuring the battery in the cloud portal (e.g., 22 kWh − 5% = 20.9 kWh), otherwise the AI will miscalculate available energy.

<details>
<summary><b>Modern Systems &amp; EMS Site Limits (firmware ≥ 1.35.14, e.g., eco 10)</b></summary>

The integration detects the firmware version and controls the battery via Sonnen's built-in Energy Management System (`PUT /api/v2/site/limits`). Instead of manual setpoints and frequent operating mode switching, the optimizer sets hardware limits and lets the battery's own electronics handle fine-grained regulation.

* **⚡ Hardware PeakGuard:** The grid import ceiling (`p_gcp_max_import_limit`) is set directly in the inverter's metering loop and shaves spikes autonomously in milliseconds.
* **🔄 Asymmetric Control in IDLE &amp; HOLD:**

  | Mode | Behavior |
  | :--- | :--- |
  | **Normal IDLE** | Standard self-consumption – the battery absorbs solar energy and covers house loads freely. |
  | **Protected Solar Charging (IDLE)** | The battery charges from solar but is blocked from discharging to the house (`p_bess_inv_max_export_limit: 0`), saving cheap solar energy for a planned expensive evening peak. |
  | **Smart Solar Export (HOLD)** | During high electricity prices, solar charging is blocked (`p_bess_inv_max_import_limit: 0`) to sell all solar power at peak prices, while discharging remains open to handle clouds and cooking spikes. |
  | **Pure HOLD** | Both charging and discharging are frozen (`0 W`) for buffer protection or a frozen battery. |

* **🚫 Negative Prices (Zero Export):** Grid export is blocked (`p_gcp_max_export_limit: 0`) and all surplus is routed into the battery for free.
* **🛡️ Failsafe Watchdog:** Limits are stored in RAM (saving flash memory wear) with a 10-minute watchdog (`PT600S`) that restores normal operation if the network goes down.
</details>

<a id="huawei-luna2000"></a>
### 🌑 Huawei Luna2000
Controls Huawei batteries via the official Home Assistant integration.

* **Requirement:** A working, pre-configured installation of the `Huawei Solar` integration (`wlcrs/huawei_solar`) configured with **Elevate permissions** (installer permissions for Modbus writes).
* **Charge from AC (Grid Charging):** The *Charge from AC* feature (`switch.*_charge_from_grid`) must be allowed in the inverter/FusionSolar. The integration also automatically turns on `switch.*_charge_from_grid` in Home Assistant before forced charging (`CHARGE`) if the switch is `off`.
* **Device Selection:** Select the **battery device** (*Batteries* / LUNA2000) – not the inverter (SUN2000) – in the config flow.
* **Note:** The battery power sensor is automatically inverted so that **Plus (+)** means the battery is **charging** and **Minus (−)** means it is **discharging**, matching the Huawei Solar integration.

<a id="homevolt"></a>
### ⚡ Homevolt
Controls Homevolt batteries locally via Home Assistant.

* **Requirement:** [Homevolt Local](https://github.com/JohNan/homeassistant-homevolt-local) (HACS) must be installed and configured first.
* **Note:** *Auto-Discovery* automatically finds your sensors for SoC, battery power, grid exchange, and house load.

<a id="solis-modbus"></a>
### 🔌 Solis Modbus
Controls Solis batteries locally via Pho3niX90's Solis Modbus integration.

* **Requirement:** [Solis Modbus](https://github.com/Pho3niX90/solis_modbus) (HACS), pre-configured.
* **Compatibility:** Primarily optimized for **Solis S6 Hybrid** (EH models).
* **Note:** *Auto-Discovery* locates measurement and control entities and adapts to different languages and versions of the integration.

<a id="sigenergy"></a>
### 🔋 Sigenergy
Controls Sigenergy inverters locally via Modbus.

* **Requirement:** [Sigenergy-Local-Modbus](https://github.com/TypQxQ/Sigenergy-Local-Modbus) (HACS), pre-configured.
* **Note:** *Auto-Discovery* locates the entities and automatically detects whether the integration reports W or kW and converts accordingly.

<a id="solinteg"></a>
### 🔋 Solinteg
Controls Solinteg inverters locally via Modbus.

* **Important Requirement:** You *must* use [SolaX Inverter Modbus](https://github.com/wills106/homeassistant-solax-modbus) (HACS). Despite its name, it has built-in support for Solinteg. Other Solinteg integrations are not supported because they lack standardized control entities.
* **Note:** *Auto-Discovery* locates measurement and control entities from the SolaX integration.

<a id="kostal-plenticore"></a>
### ☀️ Kostal Plenticore
Controls Kostal Plenticore inverters with a home battery (e.g., BYD Battery-Box) via Modbus TCP.

* **Requirements:**
  1. The official [Kostal Plenticore](https://www.home-assistant.io/integrations/kostal_plenticore/) integration must be installed (reads SoC, house consumption, solar production, and grid exchange).
  2. **Enable external Modbus control:** Log in to the inverter's web interface as *Installer*, go to **Settings → Battery Management**, and select battery mode **"External via Modbus protocol (TCP)"**. Verify that Modbus TCP is enabled (default port `1502`, unit ID `71`).
* **Note:** *Auto-Discovery* finds the inverter, retrieves the IP address from Home Assistant, and links the sensors (`battery_soc`, `Home_P`, `Dc_P`, `Grid_P`, `Inverter:State`).

<a id="generic-light"></a>
### ☁️ Generic / Light
For users who only want to fetch optimization decisions and calculate house load locally, while controlling the battery via their own automations. See the [Generic Battery Setup Guide](docs/en/GENERIC_BATTERY_SETUP.md), which also includes ready-to-use automation and script examples.

---

<a id="installation"></a>
## 📦 Installation

### Via HACS
**Fastest way:** click the button at the top of this page to open the integration directly in HACS. Otherwise:

1. Open **HACS** → **Integrations** and search for **Battery Optimizer Light Plus**.
2. Click **Download** and restart Home Assistant if prompted.

<details>
<summary><b>Install as a custom repository (if not visible in the default catalog)</b></summary>

1. Go to **HACS** → **Integrations**.
2. Click the three dots in the top-right corner and select **Custom repositories**.
3. Add the URL `https://github.com/awestin67/battery-optimizer-light-plus` with category **Integration**.
4. Download "Battery Optimizer Light Plus" and restart Home Assistant.
</details>

### Configuration
1. Go to **Settings** → **Devices & Services** → **Add Integration** and search for **Battery Optimizer Light Plus**.
2. Follow the setup wizard:

   | Step | Description |
   | :--- | :--- |
   | **1** | Select your battery type (Sonnen, Huawei Luna2000, Homevolt, Solis Modbus, Sigenergy, Solinteg, Kostal Plenticore, Generic). |
   | **2** | Enter battery-specific details (e.g., IP address and API token for Sonnen, or device selection for Huawei). |
   | **3** | Enter your API Key from the Dashboard. Except for **Generic**, most entities are discovered automatically; for Generic, select your sensors manually. |
   | **4** *(optional)* | **House Total Load Sensor.** If you lack a reliable grid exchange sensor but have a sensor for total house load, select it here and leave Grid Sensor empty. |
   | **5** *(optional)* | **EV Charging Sensor** for smart EV charging protection and support. |
   | **6** *(optional)* | **Pause Battery Optimizer** sensor if you use external grid services (e.g., CheckWatt). |
   | **7** *(optional)* | **Off-grid / Power Outage** sensor to pause the optimizer during grid outages. |

> [!TIP]
> Click **"Configure"** on the integration at any time to change sensors or toggle options such as **"Invert Battery Sensor"** (useful if your inverter reports positive values for charging).

---

<a id="sensors"></a>
## ℹ️ Sensors

Once running, the integration creates sensors to monitor the optimization.

### Decisions and Control
| Sensor | Description |
| :--- | :--- |
| ⚡ `sensor.optimizer_light_action` | Current cloud decision: `CHARGE`, `DISCHARGE`, `HOLD`, `IDLE`. |
| 🎯 `sensor.optimizer_light_charge_target` | Desired charge power (W, always positive). |
| 🎯 `sensor.optimizer_light_discharge_target` | Desired discharge power (W, always positive). |
| ⏭️ `sensor.optimizer_light_next_action` | Next upcoming cloud decision. |
| 🕒 `sensor.optimizer_light_next_action_time` | Timestamp when the next decision is expected. |
| 🚫 `sensor.optimizer_light_dynamic_export_limit` | Dynamic export limit in kW (e.g., `0.0` during Zero Export, unknown if unrestricted by the cloud). |

### PeakGuard and Load
| Sensor | Description |
| :--- | :--- |
| 🛡️ `sensor.optimizer_light_peakguard_status` | Status of the local PeakGuard (e.g., `Monitoring`, `Triggered`, `Paused`). |
| 🛑 `sensor.optimizer_light_peak_limit` | Power limit (W) defended by PeakGuard. |
| 🏠 `sensor.optimizer_light_virtual_load` | Calculated real-time house net load (W). |
| 🏠 `sensor.optimizer_light_house_consumption` | Actual house consumption (W) reported to the cloud. |

### Battery
| Sensor | Description |
| :--- | :--- |
| 🔌 `sensor.sonnen_grid_in_out` *(Sonnen)* | Real-time grid exchange (W). **+** = importing, **−** = exporting. |
| 🔋 `sensor.*_battery_in_out` *(Sonnen, Huawei, Homevolt)* | Battery power (W). Default is **−** = charging; for Huawei it is inverted. |
| 📊 `sensor.*_soc` *(Sonnen, Huawei, Homevolt)* | State of Charge (%). |
| 🛡️ `sensor.*_sonnen_backup_reserv` *(Sonnen)* | Configured hardware backup reserve (%), so you can verify what reserve the cloud accounts for. |

### Analytics, Water Heater (VVB), and EV
| Sensor | Description |
| :--- | :--- |
| 💰 `sensor.optimizer_light_daily_savings` | Today's savings (SEK). |
| 🤖 `sensor.optimizer_light_ai_summary` | Daily AI summary (full text in the `summary_text` attribute). |
| 📉 `sensor.battery_optimizer_graph_data` | Graph data (history and forecast) in JSON attributes, used by ApexCharts. |
| 🚿 `binary_sensor.optimizer_light_vvb_boost` | `on` when water heater / heat pump boost should be activated. |
| ℹ️ `sensor.optimizer_light_vvb_orsak` | Explanation of why VVB boost is active or paused. |
| 🚗 `sensor.optimizer_light_ev_schedule` | Dynamic charging schedule for EVs (V2, JSON in the `schedules` attribute). |

📊 Ready-to-use dashboard cards for the AI summary, next scheduled action, EV charging schedule, and ApexCharts are available in [`docs/en/DASHBOARD_EXAMPLES.md`](docs/en/DASHBOARD_EXAMPLES.md).

---

<a id="troubleshooting"></a>
## 🐞 Troubleshooting

Enable debug logging if you want to verify battery control or inspect the data sent to and from the cloud.

**Option 1 – via Home Assistant UI (recommended, no restart required):**
1. Go to **Settings** → **Devices & Services** and locate **Battery Optimizer Light Plus**.
2. Click **⋮** and select **"Enable debug logging"**.
3. Let the integration run for a few minutes.
4. Select **"Disable debug logging"** – Home Assistant will automatically download a ready-to-share log file.

**Option 2 – permanent via `configuration.yaml`** (requires restart):

```yaml
logger:
  default: warning
  logs:
    custom_components.battery_optimizer_light_plus: debug
```

Logs are available under **Settings** → **System** → **Logs**.

**Keywords to search for** *(log messages from the integration are written in Swedish)*:

| Keyword | Shows |
| :--- | :--- |
| `Light-Request` | Payload sent to the cloud (battery type, version, SoC, consumption). |
| `Verkställer beslut via Sonnen Site Limits` | Confirms that EMS Site Limits are being sent locally to Sonnen. |
| `Sonnen är i driftläge` | Operating mode checks and transitions to Mode 2. |
| `PeakGuard` | When PeakGuard activates or adjusts power limits. |

---

<a id="guides"></a>
## 📚 Guides & Documentation

| Guide | Contents |
| :--- | :--- |
| [Generic / Other Batteries](docs/en/GENERIC_BATTERY_SETUP.md) | Prerequisites, automations, and scripts for batteries without native control. |
| [Smart EV Charging](docs/en/SMART_EV_CHARGING_GUIDE.md) | Web app scheduling, real-time protection, and dynamic charging for 1–2 cars. |
| [Water Heater Optimization (VVB)](docs/en/WATER_HEATER_GUIDE.md) | Connect a smart switch, heat pump, or Shelly relay. |
| [Dashboard Examples](docs/en/DASHBOARD_EXAMPLES.md) | AI summary, next action, EV schedule, and ApexCharts cards. |
| [SolarEdge Zero Export](docs/en/SOLAREDGE_ZERO_EXPORT_GUIDE.md) | Blueprint and guide for AC-coupled solar inverters. |
| [Architecture](docs/en/ARCHITECTURE.md) | How the cloud service and local integration work together. |

---

## 📄 License
Distributed under GPL v3. See [LICENSE](LICENSE).
