
import serial
import time
import os

PORT = os.environ.get("STM32_PORT", "")

with serial.Serial(PORT, 115200, timeout=1) as stm32:
    print("Connexion ouverte sur", PORT)

    debut = time.monotonic()

    while time.monotonic() - debut < 12:
        message = stm32.readline().decode(
            "utf-8", errors="replace"
        ).strip()

        if message:
            print("STM32 :", message)

print("Fin du test")
