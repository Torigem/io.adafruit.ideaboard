import time
import gc
import board
import analogio
import digitalio
import socketpool
import wifi
import storage
import os
import adafruit_requests as requests
from ideasense import IdeaSense
from ideaboard import IdeaBoard

# Inicializar IdeaBoard e IdeaSense
ib = IdeaBoard()
idea = IdeaSense()

# --- CREDENCIALES Y ENDPOINTS ADAFRUIT IO ---
WIFI_SSID = ""
WIFI_PASSWORD = ""
AIO_USERNAME = ""
AIO_KEY = ""

AIO_URL_LIGHT = f"http://io.adafruit.com/api/v2/{username}/feeds/{feed_name}/data"
AIO_URL_TEMP = f"http://io.adafruit.com/api/v2/{username}/feeds/{feed_name}/data"
AIO_URL_SOIL = f"http://io.adafruit.com/api/v2/{username}/feeds/{feed_name}/data"
AIO_URL_RAM = f"http://io.adafruit.com/api/v2/{username}]/feeds/{feed_name}/data"

headers = {
    "X-AIO-Key": AIO_KEY,
    "Content-Type": "application/json",
    "Connection": "close"
}




# --- CONFIGURACIÓN DE HARDWARE ---

# 1. Sensor capacitivo de humedad de suelo en IO34 (ADC1 compatible con Wi-Fi)
soil_sensor = analogio.AnalogIn(board.IO34)
SOIL_DRY_VAL = 52000   # Ajustar con lectura en tierra/aire seco
SOIL_WET_VAL = 22000   # Ajustar con lectura en tierra saturada

# 2. Sensor flotador de nivel de agua (conectado entre IO26 y GND con Pull.UP)
float_switch = digitalio.DigitalInOut(board.IO5)
float_switch.direction = digitalio.Direction.INPUT
float_switch.pull = digitalio.Pull.UP

# 3. Bomba de agua sumergible en Motor 1 de IdeaBoard
ib.motor_1.throttle = 0.0

# --- FUNCIONES DE LECTURA Y CONTROL ---

# --- CONFIGURACIÓN DE CSV --- #

CSV_FILE = "/sensor_data_log.csv"

def log_data_to_csv(light_level, temp_level, soil_level, ram_space):
    gc.collect()  # Liberar bloque contiguo de ~8 KB para el búfer FAT antes de abrir
    try:
        # Verificar existencia sin crear listas en RAM (reemplaza os.listdir)
        try:
            os.stat(CSV_FILE)
            file_exists = True
        except OSError:
            file_exists = False

        with open(CSV_FILE, "a") as f:
            if not file_exists:
                f.write("Light Level,Temperature Level,Humidity Level,RAM Space\n")
            f.write(f"{light_level},{temp_level},{soil_level},{ram_space}\n")

    except Exception as e:
        print("CSV log error:", repr(e))
    finally:
        gc.collect()

def leer_humedad_suelo():
    """Convierte la lectura analógica (0-65535) a porcentaje calibrado (0-100%)."""
    raw = soil_sensor.value
    pct = (SOIL_DRY_VAL - raw) * 100.0 / (SOIL_DRY_VAL - SOIL_WET_VAL)
    return max(0.0, min(100.0, round(pct, 1)))

def hay_agua_en_reservorio():
    """True si hay agua (pin jalado a GND); False si el flotador abre el circuito."""
    return not float_switch.value

def medir_sensores():
    light_level = idea.light
    temp_level = idea.temp
    soil_level = leer_humedad_suelo()
    water_ok = hay_agua_en_reservorio()
    ram_space = gc.mem_free()
    return light_level, temp_level, soil_level, water_ok, ram_space

def nic_status():
    return wifi.radio.ipv4_address, wifi.radio.mac_address

def check_agua_bomba(light_level, soil_level, water_ok):
    if not water_ok:
        ib.pixel = (150, 100, 0)
        ib.motor_1.throttle = 0.0
        print("ALERTA: Reservorio vacío. Bomba bloqueada.")
        return

    if light_level < 300 and soil_level < 30.0:
        print("Condición cumplida: Bomba ENCENDIDA (Motor 1).")
        ib.pixel = (150, 0, 0)
        ib.motor_1.throttle = 1.0
        time.sleep(5.0)
        ib.motor_1.throttle = 0.0
        print("Bomba de agua APAGADA después de 5 segundos.")
    else:
        ib.pixel = (0, 155, 0)
        ib.motor_1.throttle = 0.0
        print("Condición no cumplida: Bomba APAGADA.")

def consola(light_level, temp_level, soil_level, water_ok):
    print("*********** MENSAJE ENTRANTE ***********")
    print(f"Light level is: {light_level}")
    print(f"Temp level is: {temp_level}")
    print(f"Humedad Suelo: {soil_level} % (Raw: {soil_sensor.value})")
    print(f"Nivel de agua OK: {water_ok}")
    print(f"Free RAM: {gc.mem_free()} bytes")
    print(f"My IP address: {wifi.radio.ipv4_address}")
    print(f"My MAC address: {wifi.radio.mac_address}")
    print("*********** FIN DEL MENSAJE ***********")

# --- CONEXIÓN WI-FI Y SESIÓN HTTP ---
socket = socketpool.SocketPool(wifi.radio)
https = requests.Session(socket, None)

print("Connecting to WiFi...")
wifi.radio.connect(WIFI_SSID, WIFI_PASSWORD)
print("Connected to WiFi!")


def enviar_post(url, valor, nombre):
    if valor is None:
        return
    resp = https.post(url, json={"value": valor}, headers=headers)
    print(f"{nombre} Response: {resp.status_code}")
    resp.close()
    del resp
    time.sleep(0.5)

# --- LOOP PRINCIPAL ---
while True:
    gc.collect()

    light_level, temp_level, soil_level, water_ok, ram_space = medir_sensores()
    IP_add, MAC_add = nic_status()
    log_data_to_csv(light_level, temp_level, soil_level, ram_space)

    try:
        enviar_post(AIO_URL_LIGHT, light_level, "Light")
        enviar_post(AIO_URL_TEMP, temp_level, "Temp")
        enviar_post(AIO_URL_SOIL, soil_level, "Soil Moisture")
        enviar_post(AIO_URL_RAM, ram_space, "Available RAM")

        consola(light_level, temp_level, soil_level, water_ok)
        check_agua_bomba(light_level, soil_level, water_ok)

    except Exception as e:
        print("Failed to send data:", repr(e))
        ib.motor_1.throttle = 0.0
        time.sleep(0.5)

    gc.collect()
    time.sleep(15.0)
