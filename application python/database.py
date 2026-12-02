
import sqlite3
from pathlib import Path


database_path = Path(__file__).resolve().with_name("access.db")
conn = sqlite3.connect(database_path)
cursor = conn.cursor()


cursor.execute("""
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    nom TEXT NOT NULL,
    autorise INTEGER NOT NULL DEFAULT 1
)
""")


cursor.execute("""
CREATE TABLE IF NOT EXISTS historique (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    date_heure TEXT,
    resultat TEXT
)
""")


users = [
    ("TEST001", "Test 1", 1),
    ("TEST002", "Test 2", 1),
    ("TEST003", "Test 3", 1),
    ("TEST004", "Test 4", 0)
]

cursor.executemany("""
INSERT OR IGNORE INTO users (id, nom, autorise)
VALUES (?, ?, ?)
""", users)

conn.commit()
conn.close()

print("Base de donnees creee avec succes !")
