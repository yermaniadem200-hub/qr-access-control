import qrcode
import os


users = [
    "TEST001",
    "TEST002",
    "TEST003",
    "TEST004",
    "TEST999"
]


os.makedirs("QR_Codes", exist_ok=True)


for user in users:
    qr = qrcode.make(user)
    qr.save(f"QR_Codes/{user}.png")
    print(f"QR Code cree : {user}")

print("Tous les QR codes ont ete generes !")