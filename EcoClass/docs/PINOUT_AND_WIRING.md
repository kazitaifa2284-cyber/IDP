# EcoClass: Smart Energy Saver — Raspberry Pi 4 Pinout & Wiring Guide

All GPIO numbers below use **BCM (Broadcom) numbering** matching `ecoclass/config.py`.

## 1. Master GPIO Pin Mapping Table

| Component (from Equipment List) | Signal / Role | BCM GPIO | Physical Pin (40-Pin Header) | Notes |
|---|---|---:|---:|---|
| **PIR Sensor (HC-SR501)** | `OUT` (Digital) | `GPIO 17` | Pin 11 | Power sensor from `5V` (Pin 2/4), `OUT` is 3.3V-safe |
| **LDR Module (Digital)** | `DO` (Daylight) | `GPIO 27` | Pin 13 | Power from `3.3V` (Pin 1); flip `LDR_BRIGHT_HIGH` if inverted |
| **DHT11 / DHT22** | `DATA` | `GPIO 4` | Pin 7 | Power from `3.3V`; add `10kΩ` pull-up resistor between DATA & 3.3V (if bare sensor) |
| **ADS1115 ADC (for MQ-135)** | `SDA` / `SCL` (I2C) | `GPIO 2` / `GPIO 3` | Pin 3 / Pin 5 | Power ADS1115 from `3.3V`, GND to Pi GND, ADDR to GND (`0x48`) |
| **Emergency Push Button** | Teacher Alert | `GPIO 22` | Pin 15 | Connect one leg to `GPIO 22`, other leg to `GND` (internal pull-up enabled) |
| **4-Ch Relay Module (CH1)** | Light Relay | `GPIO 23` | Pin 16 | Optocoupler 3.3V trigger (`RELAY_ACTIVE_LOW = True`) |
| **4-Ch Relay Module (CH2)** | Exhaust Fan Relay | `GPIO 24` | Pin 18 | Controls Small DC Exhaust Fan via 12V adapter |
| **4-Ch Relay Module (CH3/CH4)** | Spare Expansion | `GPIO 25` / `GPIO 5` | Pin 22 / Pin 29 | Reserved for future Zone 2 Light / Projector |
| **PWM Motor/Fan Driver** | `PWM / ENA` | `GPIO 18` | Pin 12 | Hardware PWM0 (`1000 Hz`) controlling Main DC Fan speed (0/40/70/100%) |
| **Emergency Buzzer** | Audio Alarm | `GPIO 26` | Pin 37 | Active 3.3V–5V buzzer (or via transistor if >15 mA) |
| **Emergency Red LED** | Visual Alert | `GPIO 16` | Pin 36 | Always wire in series with `220Ω–330Ω` current-limiting resistor to `GND` |

## 2. MQ-135 + 10kΩ / 20kΩ Voltage Divider + ADS1115 Schematic

**Why the voltage divider is mandatory:**  
The MQ-135 heater and analog output (`AO`) operate at `5V`, whereas the Raspberry Pi 4 I2C bus and ADS1115 (powered at `3.3V`) must **never** receive >`3.3V` on `A0`.

```text
MQ-135 VCC ---> 5V Rail
MQ-135 GND ---> Common GND

MQ-135 AO (0–5V) ----[ R1 = 10 kΩ ]----+----[ R2 = 20 kΩ ]----> GND
                                       |
                                       +----> ADS1115 Pin A0 (0–3.33V safe!)
```

- Formula implemented in `ecoclass/core/air_quality.py`:
  - $V_{\text{ADC}} = V_{\text{MQ135}} \times \frac{20}{10 + 20} = \frac{2}{3} V_{\text{MQ135}}$ (Max `3.33V` at `5.0V`)
  - Software reconstructs exact sensor voltage: $V_{\text{MQ135}} = V_{\text{ADC}} \times 1.5$
- **Before connecting to ADS1115**, measure the divider midpoint with your **multimeter** while MQ-135 is powered to verify it stays $\le 3.33\text{ V}$.

## 3. Power & Common Ground Safety Checklist

1. **Common Ground (`GND`)**: Tie the `GND` of the Raspberry Pi 4, breadboard, ADS1115, MQ-135, PWM Motor Driver, and 12V DC Fan power adapter together.
2. **Separate Load Power**: Power the Main DC Fan and Small DC Exhaust Fan from the external **12V DC Power Adapter** through the PWM Driver and Relay contacts — never draw motor current from the Pi's 5V pin.
3. **Low-Voltage DC Demo First**: Use the LED demo bulb + resistor and 12V DC fans for classroom/tabletop defense. Only connect 220V AC mains under qualified lab technician supervision inside a closed insulated enclosure.
