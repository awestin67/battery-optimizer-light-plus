# 🚗 Smart Elbilsladdning (EV Planner & Integration)

[← Tillbaka till README](../README.sv.md) · 🌐 [English](en/SMART_EV_CHARGING_GUIDE.md) | Svenska

Battery Optimizer Light erbjuder tre nivåer av elbilsladdning för att optimera ekonomin och skydda din huvudsäkring och ditt hembatteri:

* [🚗 **Schemalagd elbilsladdning (Webbapp):**](#ev-planner-webbapp) Schemalägg fasta laddtider i webbappen med virtuell lastbalansering och 60-minuters skrotning. Noll YAML krävs!
* [🚗 **Elbilsskydd i realtid (Basic i HA):**](#realtidsskydd) Peka ut din laddbox i HA så hålls hembatteriet i HOLD vid laddning (eller IDLE vid solelöverskott).
* [🚗 **Dynamisk elbilsladdning (V2 i HA):**](#dynamisk-laddning-ha) Prisoptimerad laddning för upp till 2 bilar baserat på avresetid och önskad kWh när kabeln sätts i.

---

<a id="ev-planner-webbapp"></a>
## 🚗 Alternativ 1: Schemalagd elbilsladdning (Webbapp)

Om du laddar bilen på fasta tider är detta det absolut smidigaste alternativet. Allt ställs in grafiskt i webbappens dashboard med noll YAML-kod.

### Så här ställer du in det:
1. Logga in på [Web Dashboarden](https://battery-prod.awestinconsulting.se).
2. Gå till fliken **Inställningar → Elbil & Effektvakt**.
3. Under rubriken **🚗 Schemalagd Elbilsladdning** klickar du på bilens expander (eller *➕ Lägg till schema*):
   * **Aktivt Schema:** Kryssa i för att aktivera schemat.
   * **Namn:** Ge bilen eller schemat ett namn (t.ex. *Skoda*, *Tesla*).
   * **Veckodagar:** Välj vilka veckodagar laddningen ska ske (Måndag–Söndag, stödjer flerval).
   * **Tidsintervall (Klockslag):** Dra i tids-slidern (0–24) för att välja start- och sluttid (t.ex. `18:00 - 24:00` eller `22:00 - 06:00`). Algoritmen stöder automatiskt laddfönster som korsar midnatt!
   * **Max Ladd-effekt (kW):** Ange laddboxens/bilens maxeffekt i kW (t.ex. `11.0` kW).
   * **Återkommande varje vecka:** Kryssa i för fast veckoschema. Lämnar du den okryssad sparas det som en engångsladdning som automatiskt gallras bort när datumet har passerats.
   * **Pausa schema:** Schemat kan pausas tillfälligt utan att inställningarna försvinner (visas som ⏸️ *Schemat är pausat*).
   * *(Flera bilar stöds – du kan ha separata scheman för hushållets olika fordon).*

### Hur AI:n och optimeraren arbetar i bakgrunden:
* **Förköp av billig el:** AI:n bakar in den förväntade elbilslasten i sin framtidsprognos. Den ser till att förköpa el till hembatteriet under dygnets billigaste timmar inför laddfönstret, och undviker att tömma hembatteriet precis innan bilen kopplas in.
* **Virtuell Lastbalansering (Huvudsäkringsskydd):** Optimeraren drar automatiskt av husets övriga beräknade förbrukning från bilens inställda effekt baserat på din huvudsäkring (*Inställningar → Sol & Fastighet*, med 10 % säkerhetsmarginal). Bilens tilldelade effekt i simuleringen blir `min(max_kw, max(0, fuse_kw - huslast))`. På så vis planerar optimeringen aldrig för en högre totalförbrukning än din huvudsäkring klarar av.
* **Ingen fantomlast i realtid:** Om bilen vid den aktuella tidpunkten inte är inkopplad (`is_ev_charging: False` från Home Assistant) läggs det inte på någon fiktiv förbrukning i realtid. Därmed blockeras inte solöverskott eller batteriladdning felaktigt om du kommer hem sent.
* **Automatisk skrotning efter 60 minuter:** Om vi befinner oss inuti ett schemalagt fönster och 60 minuter har passerat sedan schemats starttid utan att bilen börjat ladda (`is_ev_charging: False`), avbryts schemat automatiskt för resten av natten. Detta frigör hembatteriet helt så att det inte hålls spärrat för en bil som inte är hemma eller som redan är fulladdad.
* **Batteriprioritering (HOLD vid laddning):** När bilen väl laddar sätts hembatteriet i `HOLD` så att batteriets cykler sparas till hushållet. Finns det ett direkt solelöverskott som räcker till både huset och bilen övergår optimeraren automatiskt till `IDLE` så att hembatteriet kan laddas med överskottet!

---

<a id="realtidsskydd"></a>
## 🚗 Alternativ 2: Elbilsskydd i realtid (Basic i HA)

Oavsett om du använder **Alternativ 1** (Webbapp-schema) eller **Alternativ 3** (Dynamiskt V2-schema) rekommenderas starkt att peka ut din laddbox i Home Assistant.

### Så här ställer du in det:
1. Gå till *Inställningar -> Enheter och tjänster -> Battery Optimizer Light Plus -> Konfigurera*.
2. Peka ut din laddbox sensor under **Elbilsladdning Sensor** (din laddbox effektmätare i Watt eller dess binära laddningsstatus).

### Hur det fungerar:
* När laddboxen drar ström (`> 0 W` eller status `charging`/`on`) känner integrationen av det i realtid och signalerar `is_ev_charging: True` till molnet.
* I grundläget sätts hembatteriet i `HOLD` så att batteriet aldrig laddas ur i elbilen.
* Om solcellerna producerar mer el än huset och bilen förbrukar tillsammans (`sol > hus + bil`) övergår systemet automatiskt till `IDLE` så att överskottet laddar hembatteriet istället för att gå ut på elnätet!

### 🏠 Husstöd vid elbilsladdning

Om du väljer din laddbox **effektsensor (W eller kW)** istället för en enkel på/av-sensor kan hembatteriet fortsätta hjälpa huset (och kapa effekttoppar från t.ex. ugn eller värmepump) **utan att ladda ur i elbilen**.

* **1 laddbox:** Välj laddboxens effektsensor (W/kW) under **Elbilsladdning Sensor** *(eller under Bil 1 om du använder dynamisk laddning – välj den inte på båda ställena)*.
* **2 laddboxar:** Lämna **Elbilsladdning Sensor** tom och välj respektive laddbox effektsensor under **Laddar Sensor (Bil 1)** och **Laddar Sensor (Bil 2)**. *(Alternativt: skapa en summa-sensor i Home Assistant för båda boxarna och välj den under Elbilsladdning Sensor.)*
* **Saknas effektsensor?** Då fungerar en vanlig på/av-sensor utmärkt – hembatteriet pausas då helt medan bilen laddar. Samma sak gäller automatiskt om du har två bilar och bara en av dem mäter effekt.
* **Viktigt:** Använd helst en **lokal** effektsensor som uppdateras snabbt (inom 30 sek), och ange inte två olika effektsensorer för samma bil.

---

<a id="dynamisk-laddning-ha"></a>
## 🚗 Alternativ 3: Dynamisk elbilsladdning (V2 i HA)

För dig som har varierande körmönster och vill att molnet ska beräkna det billigaste möjliga laddschemat dynamiskt varje dygn så fort kabeln sätts i. Stöder upp till två bilar samtidigt.

![Dynamisk Elbilsladdning (V2 i Home Assistant) – Konfigurationsöversikt](dynamisk_elbilsladdning_v2_guide.svg)

### Steg-för-steg Guide (1 eller 2 bilar)

#### Steg 1: Skapa Hjälpare (Helpers)
Skapa följande Helpers i Home Assistant (*Inställningar -> Enheter och tjänster -> Hjälpare*) för att definiera dina laddbehov. För två bilar skapar du dubbla uppsättningar (t.ex. med ändelsen `_car1` och `_car2`):
- `input_number` för önskat mål i kWh (t.ex. `input_number.ev_target_kwh_car1`). Skala: 0–100.
- `input_number` för bilens maxeffekt i kW (t.ex. `input_number.ev_max_kw_car1`). Skala: 0–22.
- `input_datetime` för önskad avresetid (t.ex. `input_datetime.ev_depart_time_car1`). Ska endast visa Tid (Time).

#### Steg 2: Koppla i Integrationen
1. Gå till *Inställningar -> Enheter och tjänster*.
2. Klicka på **Konfigurera** på Battery Optimizer Light Plus.
3. Välj dina skapade Helpers från rullistorna för **Bil 1**. Ange även:
   - **Endast Av/På – fast maxeffekt (`ev_c1_fixed_power`):** Kryssa i denna om din laddbox eller bilstyrning bara kan slås på eller av på full effekt (t.ex. enklare GARO-boxar eller styrning via bil-API utan steglös strömreglering). Planeraren schemalägger då alltid hela full-effektsblock utan del-effektskvartar, undviker onödigt kontaktor-klapprande och **turordnar automatiskt två bilar** så att huvudsäkringen inte överbelastas.
   - **Kabel Ansluten Sensor (`cable_connected`):** En sensor (`binary_sensor` eller `sensor`) från antingen din **laddbox** eller **bilens integration** i Home Assistant som visar när laddkabeln sitter i (t.ex. `on`, `connected`, `plugged_in`, `EV Connected` eller `Waiting for EV`).
   - **Laddar Sensor (`is_charging`):** En `binary_sensor`, `sensor` (status eller effekt i W > 0) eller `switch` från laddboxen eller bilintegrationen som visar när bilen faktiskt drar ström (t.ex. `on`, `charging`, `boosting` eller `> 0 W`).
4. *(Har du en andra bil?)* Fyll i motsvarande rullistor för **Bil 2** längre ner på samma sida.

> **Tips – Sensorer från bilintegration eller laddbox:**
> Saknar din laddbox egna smarta sensorer per bil (t.ex. äldre eller gruppkopplade GARO-boxar) går det utmärkt att plocka sensorerna direkt från **bilens integration** i Home Assistant:
> * **MyŠkoda:** Kabel ansluten = `binary_sensor.<bil>_charger_connected`, Laddar = `sensor.<bil>_charging_state` (eller `switch.<bil>_charging`).
> * **Renault:** Kabel ansluten = `binary_sensor.<bil>_plugged_in`, Laddar = `binary_sensor.<bil>_charging`.
> * **myenergi Zappi:** Välj `sensor.myenergi_zappi_<serienummer>_plug_status` (*Plug status*).

#### Steg 3: Så här fungerar det i praktiken
1. **Du pluggar i kabeln:** Din `cable_connected`-sensor slår om till `on` (fungerar även direkt om kabeln redan sitter i när du sparar inställningarna eller startar om Home Assistant).
2. **Schemat skapas (och uppdateras automatiskt):** Integrationen läser av dina Helpers och beräknar den billigaste tidslinjen. Om du ändrar mål-kWh, avresetid eller maxeffekt medan bilen är inkopplad räknas schemat automatiskt om efter några sekunder! Om du pluggar in båda bilarna skapas ett samoptimerat körschema som respekterar din huvudsäkring i webbappen.
3. **Laddar så mycket som hinns med ("Best Effort"):** Om du kopplar in bilen sent eller begär fler kWh än vad som fysiskt hinner laddas före avresetiden (med hänsyn till bilens maxeffekt och huvudsäkringen), avbryts inte planeringen – istället schemalägger optimeraren maximal möjlig laddning under all tillgänglig tid fram till avresa.
4. **Data & styr-sensorer exponeras automatiskt:**
   - **Färdiga binärsensorer för automationer:** Integrationen skapar automatiskt `binary_sensor.optimizer_light_ev_car1_active` (och `..._ev_car2_active` för Bil 2). Den blir automatiskt `on` under **varje** planerat laddblock och `off` i pauserna mellan blocken samt när schemat är klart – och exponerar attributen `car_name`, `target_kw`, `current_start`, `current_end`, `next_start`, `next_end` och `is_preliminary`.
   - **Komplett tidslinje:** Hela V2-schemat sparas i `sensor.optimizer_light_ev_schedule` (attributet `schedules`) och synkas löpande från molnet. *(Observera att fasta veckoscheman från Alternativ 1 i webbappen hanteras helt internt av molnet och visas inte i denna sensor).*

#### Steg 4: Din Automation (Start & Stopp för alla delblock)
Skapa en automation i Home Assistant per bil som lyssnar på `binary_sensor.optimizer_light_ev_car1_active` (respektive `car2_active`). Eftersom binärsensorn själv växlar mellan `on` och `off` vid exakt varje delblocks start och stopp slipper du krångliga tidsmallar och får automatiskt både **start och stopp** mellan nattens billigaste perioder.

> **Tips:** Gå till *Automationer -> Skapa ny automation -> Klicka på de tre prickarna uppe till höger och välj "Redigera som YAML"*. Klistra sedan in den variant nedan som passar din laddbox. (Du kan även bygga Variant A helt grafiskt utan YAML!)

##### Variant A: Enkel Av/På-laddbox eller bilstyrning (t.ex. GARO, MyŠkoda, Renault)
Kryssa först i **Endast Av/På – fast maxeffekt** för bilen under *Konfigurera*. Ingen `number.set_value` behövs:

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
          # Byt till din laddbox-switch eller bilens laddnings-switch
          # (t.ex. switch.<skoda>_charging, eller button.press för button.<renault>_start_charging)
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

##### Variant B: Laddbox med dynamisk effektstyrning (t.ex. Easee, Zaptec)
Lämna **Endast Av/På** urkryssad om din laddbox kan reglera laddeffekten steglöst. Automationen uppdaterar effekten automatiskt när `target_kw` ändras mellan blocken och stänger av i pauserna:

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
          # 1. Ställ in laddboxens effekt baserat på molnets optimering
          # (Om din box tar Ampere istället för kW på 3-fas: dela target_kw med 0.69)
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

*(För **Bil 2** skapar du en identisk automation men byter `binary_sensor.optimizer_light_ev_car1_active` mot `binary_sensor.optimizer_light_ev_car2_active` och pekar på din andra laddbox/bil.)*

> **Bakåtkompatibilitet (`sensor.optimizer_light_ev_schedule`):** Har du redan satt upp en automation enligt den tidigare modellen som läser `sensor.optimizer_light_ev_schedule` så **fortsätter den att fungera precis som förut** – sensorn och attributet `schedules` är helt oförändrade. Vi rekommenderar på sikt att byta till `binary_sensor.optimizer_light_ev_car1_active` / `car2_active` ovan eftersom den är enklare och sköter alla delblock automatiskt, men om du vill behålla din `ev_schedule`-baserade automation (eller parsa råschemat själv) finns en förbättrad variant nedan som nu även hanterar flera delblock, pauser och effektändringar.

<details>
<summary>Alternativ för befintliga / avancerade användare: Förbättrad automation via <code>sensor.optimizer_light_ev_schedule</code></summary>

Till skillnad från det äldre exemplet (som bara läste första blocket `schedules[car_name][0]`) loopar denna version över **alla** planerade delblock, stoppar laddningen automatiskt i pauser mellan block och uppdaterar `charge_kw` vid effektändringar:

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
          # 1. Ställ in laddboxens effekt baserat på aktuellt delblock (ta bort steget för ren Av/På-box)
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

#### Steg 5: Visa laddschemat som en tabell i Home Assistant Dashboard
För att se dina planerade laddtider direkt i Home Assistant kan du lägga till ett inbyggt **Markdown-kort** (kräver inga externa tillägg) i din Dashboard:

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
