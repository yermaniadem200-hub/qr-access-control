
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import sqlite3
import cv2
import qrcode
import re
import csv
from pathlib import Path
from PIL import Image, ImageTk
from datetime import datetime





BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "access.db"
QR_DIR = BASE_DIR / "QR_Codes"

DUREE_OUVERTURE = 5000
FRAMES_SANS_QR = 20


class Application:

    def __init__(self, root):
        self.root = root
        self.root.title("Controle d'acces par QR Code")
        self.root.geometry("1000x850")
        self.root.minsize(850, 700)


        self.conn = sqlite3.connect(DB_PATH)
        self.cursor = self.conn.cursor()


        self.camera = None
        self.detector = cv2.QRCodeDetector()
        self.running = False
        self.camera_job = None


        self.last_code = None
        self.frames_without_qr = 0


        self.door_job = None
        self.door_open = False





        tk.Label(
            root,
            text="SYSTEME DE CONTROLE D'ACCES PAR QR CODE",
            font=("Arial", 19, "bold")
        ).pack(pady=12)

        tk.Label(
            root,
            text="SIMULATION DE LA SERRURE",
            font=("Arial", 13, "bold")
        ).pack()

        self.door = tk.Canvas(
            root,
            width=260,
            height=155,
            bg="#eeeeee",
            highlightthickness=0
        )
        self.door.pack(pady=7)

        self.door_status = tk.Label(
            root,
            font=("Arial", 13, "bold")
        )
        self.door_status.pack()

        self.close_door()


        self.video = tk.Label(
            root,
            text="Camera inactive",
            bg="#eeeeee",
            width=75,
            height=18
        )
        self.video.pack(pady=8)


        self.result = tk.Label(
            root,
            text="En attente d'un QR Code",
            font=("Arial", 16, "bold")
        )
        self.result.pack(pady=6)


        buttons = tk.Frame(root)
        buttons.pack(pady=10)

        tk.Button(
            buttons,
            text="Demarrer camera",
            command=self.start_camera,
            width=19
        ).pack(side="left", padx=5)

        tk.Button(
            buttons,
            text="Arreter camera",
            command=self.stop_camera,
            width=19
        ).pack(side="left", padx=5)

        tk.Button(
            buttons,
            text="Voir historique",
            command=self.show_history,
            width=19
        ).pack(side="left", padx=5)

        tk.Button(
            buttons,
            text="Gestion utilisateurs",
            command=self.manage_users,
            width=20
        ).pack(side="left", padx=5)


        tk.Label(
            root,
            text="Ajouter un utilisateur",
            font=("Arial", 14, "bold")
        ).pack(pady=10)

        form = tk.Frame(root)
        form.pack(pady=5)

        tk.Label(
            form, text="Identifiant :"
        ).grid(row=0, column=0, padx=5)

        self.user_id = tk.Entry(form, width=18)
        self.user_id.grid(row=0, column=1, padx=5)

        tk.Label(
            form, text="Nom :"
        ).grid(row=0, column=2, padx=5)

        self.user_name = tk.Entry(form, width=22)
        self.user_name.grid(row=0, column=3, padx=5)

        tk.Button(
            root,
            text="Ajouter utilisateur + Generer QR",
            command=self.add_user,
            width=35,
            bg="#d9f2d9"
        ).pack(pady=12)

        self.root.protocol(
            "WM_DELETE_WINDOW", self.close
        )





    def close_door(self):
        self.door_job = None
        self.door_open = False
        self.door.delete("all")

        self.door.create_rectangle(
            75, 10, 185, 140,
            fill="#c0392b",
            outline="black",
            width=3
        )

        self.door.create_oval(
            164, 75, 174, 85,
            fill="yellow"
        )

        self.door_status.config(
            text="PORTE FERMEE",
            fg="red"
        )

    def open_door(self):
        if self.door_job is not None:
            self.root.after_cancel(self.door_job)
            self.door_job = None

        self.door_open = True
        self.door.delete("all")

        self.door.create_rectangle(
            75, 10, 185, 140,
            fill="#d5f5e3",
            outline="black",
            width=3
        )

        self.door.create_polygon(
            75, 10, 125, 30,
            125, 125, 75, 140,
            fill="#27ae60",
            outline="black",
            width=2
        )

        self.door_status.config(
            text="PORTE OUVERTE - 5 secondes",
            fg="green"
        )

        self.door_job = self.root.after(
            DUREE_OUVERTURE,
            self.close_door
        )





    def start_camera(self):
        if self.running:
            return

        self.camera = cv2.VideoCapture(0)

        if not self.camera.isOpened():
            messagebox.showerror(
                "Erreur",
                "Impossible d'ouvrir la camera"
            )
            self.camera.release()
            self.camera = None
            return

        self.running = True
        self.last_code = None
        self.frames_without_qr = 0

        self.update_camera()





    def update_camera(self):
        self.camera_job = None

        if not self.running:
            return

        ret, frame = self.camera.read()

        if ret:
            data, points, _ = (
                self.detector.detectAndDecode(frame)
            )

            if data:


                self.frames_without_qr = 0


                if self.last_code is None:
                    self.verify_user(data)
                    self.last_code = data


                if points is not None:
                    pts = points[0].astype(int)

                    for i in range(len(pts)):
                        p1 = tuple(pts[i])
                        p2 = tuple(
                            pts[(i + 1) % len(pts)]
                        )

                        cv2.line(
                            frame, p1, p2,
                            (0, 255, 0), 2
                        )

            else:

                self.frames_without_qr += 1



                if (
                    self.frames_without_qr
                    >= FRAMES_SANS_QR
                ):
                    self.last_code = None

            frame = cv2.resize(
                frame, (640, 360)
            )

            frame = cv2.cvtColor(
                frame, cv2.COLOR_BGR2RGB
            )

            image = ImageTk.PhotoImage(
                Image.fromarray(frame)
            )

            self.video.configure(
                image=image,
                text="",
                width=640,
                height=360
            )
            self.video.image = image

        if self.running:
            self.camera_job = self.root.after(
                30, self.update_camera
            )





    def verify_user(self, code):
        self.cursor.execute(
            """
            SELECT nom, autorise
            FROM users
            WHERE id = ?
            """,
            (code,)
        )

        user = self.cursor.fetchone()

        if user and user[1] == 1:
            name = user[0]
            status = "ACCESS AUTORISE"
            color = "green"

            self.open_door()

        else:
            name = user[0] if user else "Inconnu"
            status = "ACCESS REFUSE"
            color = "red"



            if not self.door_open:
                self.close_door()

        self.result.config(
            text=f"{name} - {status}",
            fg=color
        )

        date = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        self.cursor.execute(
            """
            INSERT INTO historique
            (user_id, date_heure, resultat)
            VALUES (?, ?, ?)
            """,
            (code, date, status)
        )
        self.conn.commit()

        print(
            f"{date} | {code} | "
            f"{name} | {status}"
        )





    def add_user(self):
        code = (
            self.user_id.get().strip().upper()
        )
        name = self.user_name.get().strip()

        if not code or not name:
            messagebox.showwarning(
                "Attention",
                "Remplissez tous les champs."
            )
            return

        if not re.fullmatch(
            r"[A-Z0-9_-]+", code
        ):
            messagebox.showwarning(
                "Erreur",
                "Identifiant invalide.\n"
                "Utilisez A-Z, 0-9, _ ou -."
            )
            return

        self.cursor.execute(
            "SELECT id FROM users WHERE id = ?",
            (code,)
        )

        if self.cursor.fetchone():
            messagebox.showerror(
                "Erreur",
                "Cet identifiant existe deja."
            )
            return

        QR_DIR.mkdir(exist_ok=True)
        qr_path = QR_DIR / f"{code}.png"

        if qr_path.exists():
            messagebox.showerror(
                "Erreur",
                "Un fichier QR existe deja "
                "avec cet identifiant."
            )
            return

        qr_created = False

        try:
            qr = qrcode.make(code)
            qr.save(qr_path)
            qr_created = True

            self.cursor.execute(
                """
                INSERT INTO users (id, nom, autorise)
                VALUES (?, ?, ?)
                """,
                (code, name, 1)
            )

            self.conn.commit()

        except Exception as error:
            self.conn.rollback()

            if qr_created and qr_path.exists():
                qr_path.unlink()

            messagebox.showerror(
                "Erreur",
                f"Impossible d'ajouter "
                f"l'utilisateur :\n{error}"
            )
            return

        messagebox.showinfo(
            "Succes",
            f"Utilisateur : {name}\n"
            f"Identifiant : {code}\n\n"
            f"QR Code genere :\n{qr_path}"
        )

        self.user_id.delete(0, tk.END)
        self.user_name.delete(0, tk.END)





    def show_history(self):
        window = tk.Toplevel(self.root)
        window.title("Historique des acces")
        window.geometry("850x470")

        table = ttk.Treeview(
            window,
            columns=("Date", "Code", "Resultat"),
            show="headings"
        )

        for column in (
            "Date", "Code", "Resultat"
        ):
            table.heading(column, text=column)
            table.column(column, width=250)

        table.pack(
            fill="both",
            expand=True,
            padx=10,
            pady=10
        )

        self.cursor.execute(
            """
            SELECT date_heure, user_id, resultat
            FROM historique
            ORDER BY id DESC
            LIMIT 100
            """
        )

        for row in self.cursor.fetchall():
            table.insert("", "end", values=row)

        tk.Button(
            window,
            text="Exporter l'historique en CSV",
            command=self.export_history,
            bg="#d9f2d9",
            width=30
        ).pack(pady=10)





    def export_history(self):
        file_path = filedialog.asksaveasfilename(
            title="Exporter l'historique",
            defaultextension=".csv",
            initialfile="historique_acces.csv",
            filetypes=[
                ("Fichier CSV", "*.csv")
            ],
            parent=self.root
        )

        if not file_path:
            return

        try:
            self.cursor.execute(
                """
                SELECT
                    h.date_heure,
                    h.user_id,
                    COALESCE(u.nom, 'Inconnu'),
                    h.resultat
                FROM historique h
                LEFT JOIN users u
                    ON h.user_id = u.id
                ORDER BY h.id DESC
                """
            )

            rows = self.cursor.fetchall()

            with open(
                file_path,
                "w",
                newline="",
                encoding="utf-8-sig"
            ) as file:

                writer = csv.writer(
                    file,
                    delimiter=";"
                )

                writer.writerow([
                    "Date et heure",
                    "Identifiant",
                    "Nom",
                    "Resultat"
                ])

                writer.writerows(rows)

            messagebox.showinfo(
                "Export reussi",
                f"{len(rows)} tentatives exportees.\n"
                f"Fichier : {file_path}"
            )

        except (OSError, sqlite3.Error) as error:
            messagebox.showerror(
                "Erreur",
                f"Export impossible :\n{error}"
            )





    def manage_users(self):
        window = tk.Toplevel(self.root)
        window.title("Gestion des utilisateurs")
        window.geometry("780x470")

        table = ttk.Treeview(
            window,
            columns=("ID", "Nom", "Statut"),
            show="headings",
            selectmode="browse"
        )

        table.heading("ID", text="Identifiant")
        table.heading("Nom", text="Nom")
        table.heading("Statut", text="Statut")

        for column in ("ID", "Nom", "Statut"):
            table.column(column, width=240)

        table.pack(
            fill="both",
            expand=True,
            padx=10,
            pady=10
        )

        def refresh():
            for item in table.get_children():
                table.delete(item)

            self.cursor.execute(
                """
                SELECT id, nom, autorise
                FROM users
                ORDER BY id
                """
            )

            for code, name, authorized in (
                self.cursor.fetchall()
            ):
                status = (
                    "Autorise"
                    if authorized == 1
                    else "Desactive"
                )

                table.insert(
                    "", "end",
                    values=(code, name, status)
                )

        def selected_user():
            selection = table.selection()

            if not selection:
                messagebox.showwarning(
                    "Attention",
                    "Selectionnez un utilisateur.",
                    parent=window
                )
                return None

            return table.item(
                selection[0]
            )["values"][0]

        def change_status(value):
            code = selected_user()

            if code is None:
                return

            self.cursor.execute(
                """
                UPDATE users
                SET autorise = ?
                WHERE id = ?
                """,
                (value, code)
            )

            self.conn.commit()
            refresh()

            messagebox.showinfo(
                "Succes",
                "Statut mis a jour.",
                parent=window
            )

        def delete_user():
            code = selected_user()

            if code is None:
                return

            confirmed = messagebox.askyesno(
                "Confirmation",
                f"Supprimer l'utilisateur {code} ?",
                parent=window
            )

            if not confirmed:
                return

            self.cursor.execute(
                """
                DELETE FROM users
                WHERE id = ?
                """,
                (code,)
            )

            self.conn.commit()
            refresh()

            messagebox.showinfo(
                "Succes",
                "Utilisateur supprime.",
                parent=window
            )

        actions = tk.Frame(window)
        actions.pack(pady=10)

        tk.Button(
            actions,
            text="Activer",
            command=lambda: change_status(1),
            width=15,
            bg="#d9f2d9"
        ).pack(side="left", padx=5)

        tk.Button(
            actions,
            text="Desactiver",
            command=lambda: change_status(0),
            width=15,
            bg="#ffe0b2"
        ).pack(side="left", padx=5)

        tk.Button(
            actions,
            text="Supprimer",
            command=delete_user,
            width=15,
            bg="#ffcccc"
        ).pack(side="left", padx=5)

        tk.Button(
            actions,
            text="Actualiser",
            command=refresh,
            width=15
        ).pack(side="left", padx=5)

        refresh()





    def stop_camera(self):
        self.running = False

        if self.camera_job is not None:
            self.root.after_cancel(
                self.camera_job
            )
            self.camera_job = None

        if self.camera is not None:
            self.camera.release()
            self.camera = None

        self.video.configure(
            image="",
            text="Camera inactive",
            width=75,
            height=18
        )
        self.video.image = None





    def close(self):
        self.stop_camera()

        if self.door_job is not None:
            self.root.after_cancel(
                self.door_job
            )
            self.door_job = None

        self.conn.close()
        self.root.destroy()






if __name__ == "__main__":
    root = tk.Tk()
    app = Application(root)
    root.mainloop()
