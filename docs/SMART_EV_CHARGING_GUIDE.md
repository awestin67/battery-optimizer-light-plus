# 🚗 Smart Elbilsladdning (EV Planner & Integration)

[← Tillbaka till README](../README.sv.md) · 🌐 [English](en/SMART_EV_CHARGING_GUIDE.md) | Svenska

Välj den nivå som passar ditt laddmönster bäst – eller kombinera dem:

| Alternativ | Passar dig som... | Inställning i HA |
| :--- | :--- | :--- |
| [1. Schemalagd laddning (Webbapp)](#ev-planner-webbapp) | Laddar på fasta veckotider | Ingen (noll YAML) |
| [2. Elbilsskydd i realtid](#realtidsskydd) | Vill skydda hembatteriet vid laddning *(rekommenderas för alla)* | 1 sensor i *Konfigurera* |
| [3. Dynamisk laddning (V2)](#dynamisk-laddning-ha) | Vill prisoptimera laddning för 1–2 bilar när kabeln sätts i | Helpers + enkel automation |

---

<a id="ev-planner-webbapp"></a>
## 1. Schemalagd elbilsladdning (Webbapp)

Smidigast vid fasta laddtider – allt ställs in grafiskt i webbappen utan någon YAML i Home Assistant.

1. Logga in på [Web Dashboarden](https://battery-prod.awestinconsulting.se) → **Inställningar → Elbil & Effektvakt**.
2. Öppna **🚗 Schemalagd Elbilsladdning** och klicka på bilen (eller **➕ Lägg till schema**).
3. Fyll i veckodagar, tidsintervall och maxeffekt, kryssa i **Aktivt Schema** och spara.

<details>
<summary>⚙️ Fältförklaringar för webbappschemat</summary>

- **Aktivt Schema:** Slår på/av schemat.
- **Namn:** Namn på bilen/schemat (t.ex. *Bil 1*, *Bil 2*). Flera bilar kan ha egna scheman.
- **Veckodagar:** Välj en eller flera dagar (Måndag–Söndag).
- **Tidsintervall (0–24):** Start- och sluttid (t.ex. `22:00 – 06:00`). Fönster över midnatt stöds automatiskt.
- **Max Ladd-effekt (kW):** Bilens/laddboxens maxeffekt (t.ex. `11.0 kW`).
- **Återkommande varje vecka:** Kryssa i för fast veckoschema; okryssat blir engångsladdning som rensas automatiskt efter passerat datum.
- **Pausa schema:** Tillfällig paus utan att radera inställningarna (visas som `⏸️ Schemat är pausat`).

</details>

<details>
<summary>🧠 Så arbetar AI:n i bakgrunden (förköp, huvudsäkring & 60-min skrotning)</summary>

- **Förköp av billig el:** AI:n räknar in elbilslasten i prognosen, förköper el till hembatteriet under billiga timmar och undviker att tömma batteriet precis före laddstart.
- **Virtuell lastbalansering:** Optimeraren reserverar utrymme för huslasten utifrån din huvudsäkring (*Inställningar → Sol & Fastighet*, 10 % säkerhetsmarginal): `min(max_kw, max(0, fuse_kw - huslast))`.
- **Ingen fantomlast i realtid:** Om bilen inte laddar (`is_ev_charging: False` från HA) läggs ingen fiktiv last på i realtid, så solöverskott och batteriladdning blockeras inte om du kommer hem sent.
- **Automatisk skrotning efter 60 minuter:** Om bilen inte börjat ladda inom 60 minuter från schemats starttid avbryts schemat för resten av natten och hembatteriet frigörs.
- **Batteriprioritering:** Hembatteriet hålls i `HOLD` medan bilen laddar, men växlar automatiskt till `IDLE` om direkt solelöverskott räcker till både hus och bil.

</details>

---

<a id="realtidsskydd"></a>
## 2. Elbilsskydd i realtid (Basic i HA)

Rekommenderas oavsett om du använder **Alternativ 1** eller **Alternativ 3**.

1. Gå till *Inställningar → Enheter och tjänster → Battery Optimizer Light Plus → Konfigurera*.
2. Peka ut din laddbox sensor under **Elbilsladdning Sensor** (effekt i W/kW eller binär laddningsstatus).

När bilen laddar (`> 0 W` eller `charging`/`on`) hålls hembatteriet automatiskt i `HOLD` så att det inte laddas ur i elbilen – och går över till `IDLE` om solelöverskottet täcker både hus och bil (`sol > hus + bil`).

<details>
<summary>🏠 Husstöd vid elbilsladdning (kräver effektsensor i W/kW)</summary>

Väljer du laddboxens **effektsensor (W eller kW)** istället för en ren på/av-sensor kan hembatteriet fortsätta stötta huset och kapa effekttoppar (t.ex. ugn eller värmepump) **utan att ladda ur i elbilen**.

- **1 laddbox:** Välj effektsensorn under **Elbilsladdning Sensor** *(eller under Bil 1 om du kör V2 – inte på båda ställena)*.
- **2 laddboxar:** Lämna **Elbilsladdning Sensor** tom och välj respektive effektsensor under **Laddar Sensor (Bil 1)** och **Laddar Sensor (Bil 2)** *(eller använd en gemensam summa-sensor i HA under Elbilsladdning Sensor)*.
- **Saknas effektsensor?** En vanlig på/av-sensor fungerar utmärkt – då pausas hembatteriet helt under laddning (gäller även automatiskt om bara en av två bilar mäter effekt).
- **Viktigt:** Använd helst en **lokal** effektsensor som uppdateras inom 30 sek, och koppla aldrig två olika effektsensorer till samma bil.

</details>

---

<a id="dynamisk-laddning-ha"></a>
## 3. Dynamisk elbilsladdning (V2 i HA)

Beräknar automatiskt de billigaste laddtiderna för **1 eller 2 bilar** varje gång kabeln kopplas in, med hänsyn till elpris, avresetid och huvudsäkring.

![Dynamisk Elbilsladdning (V2 i Home Assistant) – Konfigurationsöversikt](dynamisk_elbilsladdning_v2_guide.svg)

### Steg 1: Skapa 3 Hjälpare per bil
Skapa följande under *Inställningar → Enheter och tjänster → Hjälpare* (för 2 bilar: skapa dubbla uppsättningar, t.ex. `_car1` och `_car2`):

| Hjälpare | Typ | Exempel | Inställning |
| :--- | :--- | :--- | :--- |
| Målenergi | `input_number` | `input_number.ev_target_kwh_car1` | Skala `0–100` (kWh) |
| Maxeffekt | `input_number` | `input_number.ev_max_kw_car1` | Skala `0–22` (kW) |
| Avresetid | `input_datetime` | `input_datetime.ev_depart_time_car1` | Endast **Tid** (*Time*) |

### Steg 2: Koppla i Integrationen
Gå till *Inställningar → Enheter och tjänster → Battery Optimizer Light Plus → Konfigurera* och fyll i för **Bil 1** (och vid behov **Bil 2**):

- **Helpers:** Koppla de tre hjälparna från Steg 1 och ge bilen ett namn.
- **Endast Av/På – fast maxeffekt (`ev_c1_fixed_power`):** Kryssa i om laddboxen/bilen inte kan reglera effekten steglöst.
- **Kabel Ansluten (`cable_connected`):** Sensor (`binary_sensor`/`sensor`) som visar när kabeln sitter i (t.ex. `on`, `connected`, `plugged_in`, `EV Connected`).
- **Laddar Sensor (`is_charging`):** Sensor (`binary_sensor`/`sensor`/`switch`) som visar aktiv laddning (`on`, `charging`, `boosting` eller `> 0 W`).

<details>
<summary>ℹ️ När ska jag kryssa i "Endast Av/På – fast maxeffekt"?</summary>

Kryssa i denna om din laddbox eller bilstyrning bara kan slås på/av på full effekt (utan steglös strömreglering). Planeraren:
- schemalägger då alltid hela full-effektsblock utan del-effektskvartar,
- undviker onödigt kontaktor-klapprande, och
- **turordnar automatiskt två bilar** så att huvudsäkringen inte överbelastas.

Lämna rutan urkryssad om din laddbox kan reglera laddeffekten steglöst.

</details>

<details>
<summary>💡 Tips: Sensorer från bilens integration istället för laddboxen</summary>

Saknar din laddbox egna smarta sensorer per bil (t.ex. äldre eller gruppkopplade boxar) går det utmärkt att hämta `cable_connected` och `is_charging` direkt från **bilens egen integration** i Home Assistant – exempelvis en `binary_sensor`/`sensor` för ansluten kabel samt bilens laddstatus eller laddnings-`switch`.

</details>

### Steg 3: Skapa automation (Start & Stopp)
Integrationen skapar automatiskt `binary_sensor.optimizer_light_ev_car1_active` (och `..._ev_car2_active` för Bil 2). Den blir `on` under varje planerat laddblock och `off` i pauser/när laddningen är klar.

Skapa en automation under *Automationer → Skapa ny automation → ⋮ → Redigera som YAML* och välj den variant som passar din laddbox *(för **Bil 2**: byt `car1_active` mot `car2_active` och peka på andra laddboxen)*:

<details>
<summary>📋 Variant A: Enkel Av/På-laddbox eller bilstyrning</summary>

Kryssa först i **Endast Av/På – fast maxeffekt** under *Konfigurera*. *(Kan även byggas helt grafiskt i HA utan YAML!)*

```yaml
alias: "EV: Styr laddning Av/På (Bil 1)"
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
          # Byt till din laddbox-switch eller bilens laddnings-switch (alt. button.press)
          - service: switch.turn_on
            target:
              entity_id: switch.din_laddbox_car1
      - conditions:
          - condition: trigger
            id: stop
        sequence:
          - service: switch.turn_off
            target:
              entity_id: switch.din_laddbox_car1
```

</details>

<details>
<summary>📋 Variant B: Laddbox med dynamisk effektstyrning</summary>

Lämna **Endast Av/På** urkryssad under *Konfigurera*. Effekten uppdateras automatiskt via attributet `target_kw`:

```yaml
alias: "EV: Styr laddning med dynamisk effekt (Bil 1)"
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
          # 1. Ställ in laddboxens effekt (för Ampere på 3-fas: dela target_kw med 0.69)
          - service: number.set_value
            target:
              entity_id: number.din_laddbox_effekt_car1
            data:
              value: "{{ state_attr('binary_sensor.optimizer_light_ev_car1_active', 'target_kw') | float(0) }}"
          # 2. Slå på laddningen
          - service: switch.turn_on
            target:
              entity_id: switch.din_laddbox_car1
      - conditions:
          - condition: trigger
            id: stop
        sequence:
          - service: switch.turn_off
            target:
              entity_id: switch.din_laddbox_car1
```

</details>

<details>
<summary>🔧 Avancerat / Bakåtkompatibilitet: Automation via <code>sensor.optimizer_light_ev_schedule</code></summary>

Befintliga automationer som läser `sensor.optimizer_light_ev_schedule` fortsätter att fungera som förut (attributet `schedules` är oförändrat). Vi rekommenderar binärsensorn ovan för nya uppsättningar, men vill du parsa råschemat själv hanterar denna förbättrade variant alla delblock, pauser och effektändringar:

```yaml
alias: "EV: Styr laddning via ev_schedule (Bil 1)"
mode: queued
trigger_variables:
  car_name: "Min första bil"  # Byt ut mot exakt det namn du gav bilen i integrationen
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
          # 1. Ställ in laddboxens effekt (ta bort steget för ren Av/På-box)
          - service: number.set_value
            target:
              entity_id: number.din_laddbox_effekt_car1
            data:
              value: "{{ active_kw | float(0) }}"
          # 2. Slå på laddningen
          - service: switch.turn_on
            target:
              entity_id: switch.din_laddbox_car1
      - conditions:
          - condition: trigger
            id: stop
        sequence:
          - service: switch.turn_off
            target:
              entity_id: switch.din_laddbox_car1
```

</details>

### Steg 4: Visa schemat i Dashboard *(valfritt)*

<details>
<summary>📊 YAML för inbyggt Markdown-kort (tabell över planerade laddblock)</summary>

Kräver inga externa tillägg – lägg till ett vanligt **Markdown-kort** i din Dashboard:

```yaml
type: markdown
title: 🚗 Planerat Laddschema
content: >
  {% set schedules = state_attr('sensor.optimizer_light_ev_schedule', 'schedules') %}
  {% if schedules and schedules is mapping and schedules | count > 0 %}
  | Bil | Datum | Tid (Start – Slut) | Effekt | Energi | Status |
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
          {%- set status = '🟢 Laddar' %}
        {%- elif now_ts < s_dt %}
          {%- set status = '⏳ Planerad' %}
        {%- else %}
          {%- set status = '✅ Klar' %}
        {%- endif %}
  | **{{ car_name }}** | {{ s_dt.strftime('%d/%m') }} | `{{ s_dt.strftime('%H:%M') }} – {{ e_dt.strftime('%H:%M') }}` | **{{ kw | round(1) }} kW** | {{ kwh }} kWh | {{ status }} |
      {%- endfor %}
    {%- else %}
  | **{{ car_name }}** | – | *Inget aktivt schema* | – | – | – |
    {%- endif %}
  {%- endfor %}
  {% else %}
  *Inga aktiva laddscheman just nu. Koppla in laddkabeln för att beräkna billigaste laddtiderna.*
  {% endif %}
```

</details>

<details>
<summary>⚙️ Så fungerar V2-planeringen i praktiken (auto-omräkning, Best Effort & sensorer)</summary>

- **Automatisk start:** När `cable_connected` slår om till ansluten (eller redan sitter i vid omstart/sparade inställningar) beräknas schemat direkt.
- **Automatisk omräkning:** Ändrar du mål-kWh, avresetid eller maxeffekt medan kabeln sitter i räknas schemat om automatiskt efter några sekunder. Med två bilar inkopplade samoptimeras båda mot din huvudsäkring i webbappen.
- **Best Effort:** Hinner inte begärd energi laddas före avresa avbryts inte planeringen – optimeraren schemalägger istället maximal möjlig laddning under all tillgänglig tid.
- **Exponerade sensorer:**
  - `binary_sensor.optimizer_light_ev_car1_active` / `car2_active` – `on`/`off` per delblock, med attributen `car_name`, `target_kw`, `current_start`, `current_end`, `next_start`, `next_end` och `is_preliminary`.
  - `sensor.optimizer_light_ev_schedule` – komplett V2-tidslinje i attributet `schedules`. *(Fasta veckoscheman från Alternativ 1 hanteras internt i molnet och visas inte här.)*

</details>
