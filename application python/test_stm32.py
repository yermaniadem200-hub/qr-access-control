
import serial
import time
import os

PORT = os.environ.get("STM32_PORT", "")

try:
    with serial.Serial(PORT, 115200, timeout=2) as stm32:
        time.sleep(2)

        stm32.write(b"TEST001\n")
        print("Message envoye : TEST001")

        response = stm32.readline().decode(
            "utf-8", errors="replace"
        ).strip()

        if response:
            print("Reponse STM32 :", response)
        else:
            print("Aucune reponse recue")

except serial.SerialException as error:
    print("Erreur de connexion :", error)
