
import cv2
import sqlite3
from datetime import datetime
from pathlib import Path
import time


database_path = Path(__file__).resolve().with_name("access.db")
conn = sqlite3.connect(database_path)
cursor = conn.cursor()

cap = cv2.VideoCapture(0)
detector = cv2.QRCodeDetector()
window_name = "Controle d'acces QR"

if not cap.isOpened():
    print("Erreur camera")
    conn.close()
    raise SystemExit

cv2.namedWindow(window_name)


last_code = None
last_scan_time = 0
try:
    while True:
        ret, frame = cap.read()
        if not ret:
            break

        data, points, _ = detector.detectAndDecode(frame)

        if data:
            cursor.execute(
                "SELECT nom, autorise FROM users WHERE id = ?",
                (data,)
            )
            user = cursor.fetchone()

            if user and user[1] == 1:
                message = "ACCESS AUTORISE"
                color = (0, 255, 0)
                nom = user[0]
            else:
                message = "ACCESS REFUSE"
                color = (0, 0, 255)
                nom = user[0] if user else "Inconnu"


            cv2.putText(
                frame, message, (30, 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8, color, 2
            )

            cv2.putText(
                frame, nom, (30, 90),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8, color, 2
            )


            now = time.monotonic()

            if data != last_code or now - last_scan_time >= 3:
                date_heure = datetime.now().strftime(
                    "%Y-%m-%d %H:%M:%S"
                )

                cursor.execute("""
                    INSERT INTO historique
                    (user_id, date_heure, resultat)
                    VALUES (?, ?, ?)
                """, (data, date_heure, message))

                conn.commit()

                print(f"{date_heure} | {data} | {nom} | {message}")

                last_code = data
                last_scan_time = now

        cv2.imshow(window_name, frame)

        if cv2.waitKey(1) & 0xFF == 27:
            break

        if cv2.getWindowProperty(
            window_name, cv2.WND_PROP_VISIBLE
        ) < 1:
            break

finally:
    cap.release()
    cv2.destroyAllWindows()
    conn.close()
