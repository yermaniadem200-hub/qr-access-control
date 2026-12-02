
import sqlite3
import serial
import time
import re
from pathlib import Path

import os

PORT = os.environ.get("STM32_PORT", "")
DB_PATH = Path(__file__).with_name("access.db")
MAX_USERS = 20


with sqlite3.connect(DB_PATH) as conn:
    users = conn.execute(
        "SELECT id, nom, autorise FROM users ORDER BY id"
    ).fetchall()

authorized = [
    user_id for user_id, nom, autorise in users
    if autorise == 1
]


if len(authorized) > MAX_USERS:
    raise ValueError("Nombre maximal de 20 utilisateurs depasse")

for user_id, nom, autorise in users:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,15}", user_id):
        raise ValueError(f"Identifiant invalide : {user_id!r}")

print("=== SYNCHRONISATION SQLITE -> STM32 ===")
print("Utilisateurs autorises :", authorized)


def send_command(stm32, command, expected):
    stm32.write((command + "\n").encode("ascii"))
    stm32.flush()

    response = stm32.readline().decode(
        "utf-8", errors="replace"
    ).strip()

    print(f"{command} -> {response or 'AUCUNE REPONSE'}")

    if response != expected:
        raise RuntimeError(
            f"Echec de {command}: attendu {expected!r}"
        )


try:
    with serial.Serial(
        PORT, 115200, timeout=3, write_timeout=3
    ) as stm32:

        time.sleep(2)
        stm32.reset_input_buffer()


        send_command(stm32, "CLEAR", "OK CLEARED")


        for user_id in authorized:
            send_command(
                stm32,
                f"ADD {user_id}",
                "OK ADDED"
            )

        print("\n=== VERIFICATION DES ACCES ===")


        for user_id, nom, autorise in users:
            expected = (
                "ACCESS AUTORISE"
                if autorise == 1
                else "ACCESS REFUSE"
            )

            send_command(
                stm32,
                f"CHECK {user_id}",
                expected
            )

        print("\nSYNCHRONISATION REUSSIE !")

except (serial.SerialException, RuntimeError) as error:
    print("\nERREUR :", error)
    print("La synchronisation doit etre relancee.")
