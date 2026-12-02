
import serial
import time
import os

PORT = os.environ.get("STM32_PORT", "")

commands = [
    "CHECK TEST001",
    "CHECK TEST002",
    "ADD TEST002",
    "CHECK TEST002",
    "DEL TEST002",
    "CHECK TEST002"
]

try:
    with serial.Serial(PORT, 115200, timeout=3) as stm32:
        time.sleep(2)
        stm32.reset_input_buffer()

        for command in commands:
            stm32.write((command + "\n").encode("utf-8"))

            response = stm32.readline().decode(
                "utf-8", errors="replace"
            ).strip()

            print(f"{command} -> {response or 'AUCUNE REPONSE'}")

            if not response:
                print("Test interrompu : aucune reponse STM32")
                break

            time.sleep(0.3)

except serial.SerialException as error:
    print("Erreur de connexion :", error)
