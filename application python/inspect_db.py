
import sqlite3
from pathlib import Path

db_path = Path(__file__).with_name("access.db")

with sqlite3.connect(db_path) as conn:
    cursor = conn.cursor()

    print("=== STRUCTURE DE LA TABLE USERS ===")
    cursor.execute("PRAGMA table_info(users)")

    for column in cursor.fetchall():
        print(column)

    print("\n=== UTILISATEURS ===")
    cursor.execute(
        "SELECT id, nom, autorise FROM users LIMIT 20"
    )

    for user in cursor.fetchall():
        print(user)
