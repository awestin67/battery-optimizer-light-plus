# Home Assistant: Smart EV Charging Integration

[← Back to README](../../README.md) · 🌐 English | [Svenska](../HA_SMART_EV_INTEGRATION.md)

This guide explains how to integrate price-smart EV charging ("Smart EV Charging") from the cloud service into your local Home Assistant instance.

## Two Coexisting Charging Methods
Battery Optimizer supports two different ways to manage EV charging. They work great either independently or side by side (e.g., for two different cars):

1. **Scheduled Charging (Classic method, ADR-014)**
   - Manual scheduling where you specify in the cloud web interface the exact hours the car should charge (e.g., "Every night 01:00 to 05:00").
   - Managed entirely from the cloud. Your Home Assistant only needs to monitor whether `is_ev_charging_hour` is set in the heartbeat response.

2. **Smart EV Charging (Dynamic method, ADR-020)**
   - **Price-smart charging that replaces the need for third-party services like Tibber.**
   - Home Assistant calls the cloud the moment you plug in the car and requests the *cheapest possible timeline* to reach a target amount of kWh before a given departure time.
   - The cloud returns exact start and stop timestamps. **Home Assistant handles actually starting and stopping your charger locally according to this plan.**

> [!NOTE]
> Both methods are automatically co-optimized with your home battery. Whenever a car is scheduled to charge (regardless of method), its load is included in the base load forecast, and your main fuse is protected via virtual load balancing against the car's expected consumption.

---

## Preparation: Required Sensors in Home Assistant
To build a robust setup, create Helpers (variables) in Home Assistant that represent your car's charging needs. The integration reads these and sends the values to the cloud.

### 1. Helpers (Configuration for the API Request)
The Home Assistant integration needs to know your charging preferences. The simplest approach is to create the following Helpers in Home Assistant for each car:
- `input_text.ev_name_car1`: Name of the car (e.g., "Volvo"). Used as the ID in the cloud so you can distinguish cars in the web interface.
- `input_number.ev_target_kwh_car1`: How much energy to charge (e.g., `27.0`). Range: 0 to 100 with step 0.1.
- `input_datetime.ev_departure_time_car1`: When the car should be ready (e.g., `07:00`). Time only.
- `input_number.ev_max_charge_kw_car1`: The car's maximum charging power (e.g., `11.0`).

*(If you have a second car, create a second set of Helpers, e.g., with suffix `_car2`.)*

**How do I connect these to the integration?**
Go to **Settings → Devices & Services** in Home Assistant, click **Configure** on your Battery Optimizer Light Plus integration, and select the Helpers you created in the EV charging dropdown menus.

The integration will then collect these values and construct the JSON payload sent to the cloud whenever a charging plan is requested.

### 2. Sensors (For Triggers and Heartbeat)
For the integration to know *when* to call the API and *when* the car is actively drawing power, it needs the following sensors:
- `binary_sensor.ev_cable_connected`: A sensor from your charger (or car) that turns `on` when the cable is plugged in. This triggers the integration to build its JSON payload and request a charging plan.
- `binary_sensor.ev_is_charging`: A sensor that is `on` *only* when the car is actively drawing power. This value is sent as `"is_ev_charging"` in the regular 5-minute heartbeat (`/v2/signal`).

---

## Step 1: The HA Integration Requests a Charging Plan
The Home Assistant integration handles cloud communication automatically. It sends a REST API request to the cloud to generate the optimal charging plan (e.g., when the cable is plugged in, or via a service call).

When the integration sends this request, the cloud calculates the cheapest charging windows and returns a complete timeline.

**Endpoint:** `POST https://your-cloud-url.com/api/ev/plan`
**Headers:**
- `Content-Type: application/json`

**Payload (Example):**
```json
{
  "api_key": "YOUR_API_KEY",
  "cars": [
    {
      "id": "My Car",
      "target_kwh": 27.0,
      "departure_time": "07:00",
      "max_charge_kw": 11.0
    }
  ]
}
```
*Tip: The integration builds this payload dynamically. Values like `target_kwh` and `departure_time` are read from your HA entities right before sending.*

### Handling Multiple Cars (Car 1 vs Car 2)
Both the cloud and the integration fully support controlling multiple cars independently. The `"id"` field in the payload distinguishes them.

If your household has two cars, the integration simply tracks two sets of entities (for Car 1 and Car 2).

**Requests can happen in two ways:**
1. **Separately (When plugged in at different times):**
   The integration sends a request for "Car 1" when it is plugged in. If "Car 2" is plugged in later in the evening, a separate request is sent with `"id": "Car 2"`. The cloud intelligently *merges* the new schedule without erasing the schedule for "Car 1".
2. **Simultaneously (If both are plugged in together):**
   The integration can send both cars in the same request:
   ```json
   {
     "api_key": "YOUR_API_KEY",
     "cars": [
       { "id": "Car 1", "target_kwh": 27.0, "departure_time": "07:00", "max_charge_kw": 11.0 },
       { "id": "Car 2", "target_kwh": 15.0, "departure_time": "08:00", "max_charge_kw": 11.0 }
     ]
   }
   ```
   Both cars are then co-optimized together to minimize the risk of charging simultaneously and overloading your main fuse!

---

## Step 2: Receive and Execute the Timeline Locally
The cloud responds immediately with the cheapest, most optimized timeline:
```json
{
  "schedules": {
    "My Car": [
      {
        "start": "2026-07-19T02:00:00+02:00",
        "end": "2026-07-19T04:30:00+02:00",
        "charge_kw": 11.0
      }
    ]
  }
}
```
This timeline guarantees that your car receives the requested energy at the lowest possible price without overloading your main fuse!
*(The schedule is also saved automatically in the cloud database and displayed read-only in the web interface under "EV & PeakGuard".)*

**In Home Assistant:**
The integration receives this response and exposes the timeline in Home Assistant (as the `schedules` attribute on `sensor.optimizer_light_ev_schedule`). Since you know your specific wallbox (or car integration) best, **you handle the local start/stop execution**.

Create an automation in Home Assistant that reads the timeline and sends "Start" or "Stop" to your charger when the clock reaches the scheduled timestamps.

### Best Practice: Fetch a Fresh Schedule When New Spot Prices Are Published
The cloud service is stateless regarding your car's live battery level, meaning **your Home Assistant** owns the truth about the car's current need.
If you plugged in the cable at 09:00, the initial schedule was built using estimated placeholder prices for the following night, since tomorrow's actual Nord Pool spot prices are not published until around 13:00.

To get the most accurate schedule possible, consider creating a simple automation in Home Assistant that triggers a fresh plan in the afternoon:

**Example HA Automation (Re-optimization):**
- **Trigger:** Time is 13:30 (or when `nordpool_kwh_se3_sek` gets attribute `tomorrow_valid: true`).
- **Condition:** The cable is still connected (`binary_sensor.ev_cable_connected` is `on`).
- **Action:** Call the integration's service to request a new charging plan.
*(Because the request reads the car's updated needs, `target_kwh` will automatically be lower if the car already charged partially during the morning!)*

---

## Step 3: Regular Heartbeat (IMPORTANT!)
Your existing 5-minute heartbeat from the integration to the cloud (`POST /v2/signal`) should continue running as usual.
When your local automation turns on the charger according to the nighttime schedule, the heartbeat must include `"is_ev_charging": true` in its payload.

This informs the cloud in real time that *"The car is drawing power now"*, causing the cloud to automatically lock the home battery (`action = "HOLD"`) so your home battery does not unintentionally discharge into your EV.

### Dynamic Auto-Cancellation (Failsafe)
If the cloud has generated a timeline, but for some reason the car never draws power (i.e., the integration keeps reporting `"is_ev_charging": false` in the heartbeat even after the scheduled `start` time has passed), the cloud responds smartly:
After 60 minutes, the cloud concludes that charging did not occur and **automatically cancels the plan** for the rest of the night. This frees up your home battery so the house can benefit from it instead of keeping it locked unnecessarily.
