"""Interface moderne pour un prototype de controle d'acces par QR Code.

Python 3.12+, CustomTkinter, OpenCV, Pillow, qrcode, SQLite.
Conserve le schema existant des tables users et historique.
Le STM32 decide via USB CDC et pilote MG90S; la porte est egalement illustree dans l'interface.
Firmware requis : commandes CLEAR, ADD et CHECK testees precedemment.
Cette version est un prototype pedagogique, pas un dispositif de securite certifie.
Capture webcam et decodage QR dans deux threads distincts; interface Tk sur le thread principal.
"""

import csv
import os
import queue
import re
import sqlite3
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import cv2
import customtkinter as ctk
import qrcode
import serial
from PIL import Image, ImageTk


ROOT_DIR = Path(__file__).resolve().parent
DATABASE = ROOT_DIR / "access.db"
QR_FOLDER = ROOT_DIR / "QR_Codes"
OPEN_TIME_MS = 5000
STM32_PORT = os.environ.get("STM32_PORT", "")
STM32_BAUD = 115200
STM32_MAX_USERS = 20
STM32_ID_PATTERN = re.compile(r"[A-Z0-9_-]{1,15}\Z")

ABSENCE_DELAY_S = 1.2

QR_SCAN_INTERVAL_S = 0.18
CAMERA_DISPLAY_MS = 90
CAMERA_READ_WAIT_S = 0.025

BG = "#0B1220"
SIDE = "#101A2B"
CARD = "#152237"
CARD_2 = "#1B2B41"
BORDER = "#283B52"
WHITE = "#F0F5FF"
MUTED = "#9AABC2"
GREEN = "#34D6B6"
RED = "#FC7181"
BLUE = "#81A8FF"
AMBER = "#F4C66F"



class STM32Bridge:
    """Connexion USB CDC sur un seul thread; aucun acces a Tk/SQLite ici.

    Tout ordre CHECK provient uniquement du code QR valide, prefixe par
    l'application. Les commandes administratives viennent de la base SQLite.
    """

    def __init__(self, port, events):
        self.port = port
        self.events = events
        self.jobs = queue.Queue()
        self.link = None
        self.synced_revision = -1
        self.running = True
        self.worker = threading.Thread(target=self._run, daemon=True, name="stm32-usb")
        self.worker.start()

    def synchronize(self, identifiers, revision):
        self.jobs.put(("sync", list(identifiers), revision))

    def check(self, code, request_id, revision):
        self.jobs.put(("check", code, request_id, revision))

    def stop(self):
        self.running = False
        self.jobs.put(("stop",))

    def _disconnect(self):
        if self.link is not None:
            try:
                self.link.close()
            except (OSError, serial.SerialException):
                pass
        self.link = None
        self.synced_revision = -1

    def _connect(self):
        if self.link is None or not self.link.is_open:
            self.link = serial.Serial(
                self.port, STM32_BAUD, timeout=1.5, write_timeout=1.5
            )

            time.sleep(2.0)
            self.link.reset_input_buffer()

    def _command(self, command):
        self._connect()
        self.link.reset_input_buffer()
        self.link.write((command + "\n").encode("ascii"))
        self.link.flush()
        response = self.link.readline().decode("ascii", errors="replace").strip()
        if not response:
            raise TimeoutError("Aucune reponse du STM32 sur " + self.port)
        return response

    def _run(self):
        next_probe = time.monotonic() + 4
        while self.running:
            try:
                job = self.jobs.get(timeout=0.5)
            except queue.Empty:
                if self.synced_revision >= 0 and time.monotonic() >= next_probe:
                    try:
                        response = self._command("CHECK __UNREGISTERABLE_PING__")
                        if response not in ("ACCESS AUTORISE", "ACCESS REFUSE"):
                            raise RuntimeError("Reponse de liaison inattendue : " + response)
                    except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
                        self._disconnect()
                        self.events.put(("link_lost", str(exc)))
                    next_probe = time.monotonic() + 4
                continue

            if job[0] == "stop":
                break

            if job[0] == "sync":
                _, identifiers, revision = job
                self.synced_revision = -1
                try:
                    if self._command("CLEAR") != "OK CLEARED":
                        raise RuntimeError("Le STM32 n'a pas confirme CLEAR")
                    for identifier in identifiers:
                        response = self._command("ADD " + identifier)
                        if response != "OK ADDED":
                            raise RuntimeError(f"ADD {identifier} : {response}")



                    for identifier in identifiers:
                        response = self._command("ADD " + identifier)
                        if response != "OK EXISTS":
                            raise RuntimeError(f"Verification {identifier} : {response}")
                    self.synced_revision = revision
                    self.events.put(("synced", revision, len(identifiers)))
                    next_probe = time.monotonic() + 4
                except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
                    self._disconnect()
                    self.events.put(("sync_failed", revision, str(exc)))

            elif job[0] == "check":
                _, code, request_id, revision = job
                if revision != self.synced_revision:
                    self.events.put(("check_done", request_id, revision, None,
                                     "Synchronisation STM32 non disponible"))
                    continue
                try:
                    response = self._command("CHECK " + code)
                    if response not in ("ACCESS AUTORISE", "ACCESS REFUSE"):
                        raise RuntimeError("Reponse STM32 inattendue : " + response)
                    self.events.put(("check_done", request_id, revision, response, None))
                except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
                    self._disconnect()
                    self.events.put(("check_done", request_id, revision, None, str(exc)))
                    self.events.put(("link_lost", str(exc)))
        self._disconnect()


ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class AccessApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("QR Access | Controle d'acces")
        self.geometry("1190x790")
        self.minsize(980, 690)
        self.configure(fg_color=BG)


        self.db = sqlite3.connect(DATABASE)
        self.db.execute("PRAGMA busy_timeout = 3000")
        self.db.execute("""CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, nom TEXT NOT NULL, autorise INTEGER NOT NULL DEFAULT 1
        )""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS historique (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT, date_heure TEXT, resultat TEXT
        )""")
        self.db.commit()



        self.camera_running = False
        self.camera_job = None
        self.camera_thread = None
        self.camera_scan_thread = None
        self.camera_stop_event = None
        self.camera_scan_lock = threading.Lock()
        self.camera_scan_event = threading.Event()
        self.camera_scan_frame = None
        self.camera_scan_result = (0, "", None, 0)
        self.camera_scan_sequence = 0
        self.last_processed_scan_sequence = 0
        self.camera_generation = 0
        self.camera_restart_requested = False
        self.camera_events = queue.Queue()
        self.camera_lock = threading.Lock()
        self.camera_latest_frame = None
        self.camera_error = False


        self.camera_preview_photo = None
        self.camera_canvas_image_id = None
        self.camera_canvas_text_id = None
        self.camera_last_frame_at = 0.0
        self.camera_stalled = False
        self.scanned_code = None
        self.absent_since = None
        self.door_open = False
        self.door_job = None
        self.countdown_job = None
        self.door_close_at = 0.0
        self.last_result = ("EN ATTENTE", "Presentez un QR devant la webcam", MUTED)
        self.current_page = "dashboard"
        self.search_users = None
        self.search_history = None
        self.history_filter = None
        self.history_rows = []
        self.user_tree = None
        self.history_tree = None
        self.latest_tree = None

        self.bridge_events = queue.Queue()
        self.stm32 = STM32Bridge(STM32_PORT, self.bridge_events)
        self.stm32_ready = False
        self.sync_revision = 0
        self.pending_checks = {}
        self.next_check_id = 0
        self.bridge_job = None
        self.closing = False

        self._configure_tree_style()
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, fg_color=SIDE, width=222, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self._build_sidebar()

        self.stage = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.stage.grid(row=0, column=1, sticky="nsew")
        self.stage.grid_rowconfigure(1, weight=1)
        self.stage.grid_columnconfigure(0, weight=1)
        self._build_topbar()

        self.page_host = ctk.CTkFrame(self.stage, fg_color="transparent")
        self.page_host.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 17))
        self.page_host.grid_rowconfigure(0, weight=1)
        self.page_host.grid_columnconfigure(0, weight=1)

        self.show_page("dashboard")
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.bridge_job = self.after(80, self._poll_bridge_events)
        self._request_sync()

    def _configure_tree_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Dark.Treeview", background=CARD, foreground=WHITE,
                        fieldbackground=CARD, borderwidth=0, rowheight=35,
                        font=("Segoe UI", 10))
        style.configure("Dark.Treeview.Heading", background=CARD_2,
                        foreground=WHITE, relief="flat", borderwidth=0,
                        font=("Segoe UI", 10, "bold"), padding=(9, 10))
        style.map("Dark.Treeview", background=[("selected", "#274767")],
                  foreground=[("selected", WHITE)])
        style.map("Dark.Treeview.Heading", background=[("active", BORDER)])

    def _text(self, parent, value, size=13, color=WHITE, bold=False, **kwargs):
        return ctk.CTkLabel(parent, text=value, text_color=color,
                            font=("Segoe UI", size, "bold" if bold else "normal"),
                            **kwargs)

    def _button(self, parent, title, command, *, primary=False, width=140, color=None):
        fg = color or (GREEN if primary else CARD_2)
        hover = "#26B89D" if primary else "#29445D"
        return ctk.CTkButton(
            parent, text=title, command=command, width=width, height=39,
            corner_radius=10, fg_color=fg, hover_color=hover,
            text_color=BG if primary else WHITE,
            font=("Segoe UI", 12, "bold")
        )

    def _card(self, parent, **kwargs):
        return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=15,
                            border_width=1, border_color=BORDER, **kwargs)

    def _build_sidebar(self):
        brand = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand.pack(fill="x", padx=21, pady=(27, 24))
        self._text(brand, "◈  QR ACCESS", 20, WHITE, True).pack(anchor="w")
        self._text(brand, "CONTROLE D'ACCES LOCAL", 10, MUTED).pack(anchor="w", pady=(4, 0))
        ctk.CTkFrame(self.sidebar, fg_color=BORDER, height=1).pack(fill="x", padx=20)
        self._text(self.sidebar, "NAVIGATION", 10, MUTED, True).pack(
            anchor="w", padx=24, pady=(26, 11))
        self.nav_buttons = {}
        for key, label in [("dashboard", "▦   Tableau de bord"),
                           ("users", "♙   Utilisateurs"),
                           ("history", "◷   Historique des acces")]:
            button = ctk.CTkButton(
                self.sidebar, text=label, anchor="w", height=45,
                corner_radius=10, fg_color="transparent", hover_color=CARD_2,
                text_color=MUTED, font=("Segoe UI", 13),
                command=lambda k=key: self.show_page(k)
            )
            button.pack(fill="x", padx=13, pady=4)
            self.nav_buttons[key] = button

        bottom = ctk.CTkFrame(self.sidebar, fg_color=CARD, corner_radius=13)
        bottom.pack(side="bottom", fill="x", padx=15, pady=22)
        self._text(bottom, "●  MODE LOCAL", 11, GREEN, True).pack(
            anchor="w", padx=15, pady=(15, 6))
        self._text(bottom, "Python + OpenCV + SQLite", 10, MUTED).pack(
            anchor="w", padx=15)
        self._text(bottom, "Porte : simulation logicielle", 10, MUTED).pack(
            anchor="w", padx=15, pady=(4, 8))
        self.stm32_status = self._text(
            bottom, "● STM32 : initialisation", 10, AMBER, True, wraplength=188
        )
        self.stm32_status.pack(anchor="w", padx=15, pady=(0, 8))
        self._button(
            bottom, "↻ Synchroniser STM32", self._request_sync, width=175
        ).pack(padx=13, pady=(0, 14))

    def _build_topbar(self):
        top = ctk.CTkFrame(self.stage, fg_color="transparent", height=78)
        top.grid(row=0, column=0, sticky="ew", padx=22, pady=(12, 0))
        top.grid_propagate(False)
        top.grid_columnconfigure(0, weight=1)
        self.page_title = self._text(top, "Tableau de bord", 25, WHITE, True)
        self.page_title.grid(row=0, column=0, sticky="w", pady=15)
        self._text(top, "●  USB CDC + SQLite", 12, GREEN).grid(
            row=0, column=1, sticky="e", padx=12)

    def show_page(self, page):

        if page != "dashboard" and self.camera_running:
            self.stop_camera()
        self.current_page = page
        for key, btn in self.nav_buttons.items():
            selected = key == page
            btn.configure(fg_color=CARD_2 if selected else "transparent",
                          text_color=WHITE if selected else MUTED)
        for child in self.page_host.winfo_children():
            child.destroy()
        self.latest_tree = None
        self.user_tree = None
        self.history_tree = None

        titles = {"dashboard": "Tableau de bord", "users": "Gestion des utilisateurs",
                  "history": "Historique des acces"}
        self.page_title.configure(text=titles[page])
        if page == "dashboard":
            self._build_dashboard()
        elif page == "users":
            self._build_users()
        else:
            self._build_history()

    def _build_dashboard(self):
        view = ctk.CTkScrollableFrame(self.page_host, fg_color=BG)
        view.grid(row=0, column=0, sticky="nsew")
        view.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="stats")
        counts = self._stats()
        stats = [("UTILISATEURS", str(counts[0]), BLUE),
                 ("ACTIFS", str(counts[1]), GREEN),
                 ("LECTURES", str(counts[2]), WHITE),
                 ("REFUS", str(counts[3]), RED)]
        for i, (name, number, tint) in enumerate(stats):
            card = self._card(view)
            card.grid(row=0, column=i, sticky="ew", padx=5, pady=(0, 14))
            self._text(card, name, 10, MUTED, True).pack(anchor="w", padx=17, pady=(13, 1))
            self._text(card, number, 28, tint, True).pack(anchor="w", padx=17, pady=(0, 11))

        content = ctk.CTkFrame(view, fg_color="transparent")
        content.grid(row=1, column=0, columnspan=4, sticky="ew")
        content.grid_columnconfigure(0, weight=3)
        content.grid_columnconfigure(1, weight=2)

        cam = self._card(content)
        cam.grid(row=0, column=0, sticky="nsew", padx=(5, 8))
        row = ctk.CTkFrame(cam, fg_color="transparent")
        row.pack(fill="x", padx=17, pady=(15, 6))
        self._text(row, "◉  Camera en direct", 16, WHITE, True).pack(side="left")
        self.camera_status = self._text(row, "●  ARRETEE", 10, RED, True)
        self.camera_status.pack(side="right")


        self.camera_label = tk.Canvas(
            cam, bg="#0D192A", highlightthickness=0, bd=0,
            height=267, relief="flat"
        )
        self.camera_label.pack(fill="x", padx=17, pady=(5, 12))
        self.camera_canvas_image_id = None
        self.camera_preview_photo = None
        self._clear_camera_preview()
        row2 = ctk.CTkFrame(cam, fg_color="transparent")
        row2.pack(fill="x", padx=17, pady=(0, 16))
        self._button(row2, "▶  Demarrer", self.start_camera, primary=True, width=145).pack(side="left", padx=(0, 9))
        self._button(row2, "■  Arreter", self.stop_camera, width=128).pack(side="left")

        right = self._card(content)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 5))
        self._text(right, "◈  Porte virtuelle", 16, WHITE, True).pack(
            anchor="w", padx=17, pady=(15, 6))
        self.door_canvas = tk.Canvas(right, width=252, height=190, bg=CARD,
                                     highlightthickness=0)
        self.door_canvas.pack(pady=(0, 5))
        self.door_label = self._text(right, "PORTE FERMEE", 15, RED, True)
        self.door_label.pack(pady=(2, 12))
        self._text(right, "Ouverture automatique : 5 s", 11, MUTED).pack(pady=(0, 13))
        self._draw_door()

        result = self._card(view)
        result.grid(row=2, column=0, columnspan=4, sticky="ew", padx=5, pady=(14, 12))
        self._text(result, "DERNIER CONTROLE", 10, MUTED, True).pack(
            anchor="w", padx=19, pady=(13, 2))
        self.result_label = self._text(result, self.last_result[0], 20,
                                       self.last_result[2], True)
        self.result_label.pack(anchor="w", padx=19)
        self.result_details = self._text(result, self.last_result[1], 11, MUTED)
        self.result_details.pack(anchor="w", padx=19, pady=(1, 13))

        recent = self._card(view)
        recent.grid(row=3, column=0, columnspan=4, sticky="ew", padx=5, pady=(0, 6))
        self._text(recent, "Dernieres tentatives", 16, WHITE, True).pack(
            anchor="w", padx=18, pady=(15, 8))
        self.latest_tree = self._tree(recent,
            [("date", "Date et heure", 170), ("code", "Identifiant", 120),
             ("name", "Utilisateur", 170), ("result", "Resultat", 160)], rows=5)
        self.latest_tree.pack(fill="x", padx=16, pady=(0, 16))
        self._refresh_recent()

    def _stats(self):
        users = self.db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        active = self.db.execute("SELECT COUNT(*) FROM users WHERE autorise = 1").fetchone()[0]
        events = self.db.execute("SELECT COUNT(*) FROM historique").fetchone()[0]
        denied = self.db.execute("SELECT COUNT(*) FROM historique WHERE resultat LIKE '%REFUSE%'").fetchone()[0]
        return users, active, events, denied

    def _tree(self, parent, specs, rows=10):
        tree = ttk.Treeview(parent, columns=[item[0] for item in specs],
                            show="headings", selectmode="browse",
                            style="Dark.Treeview", height=rows)
        for key, label, width in specs:
            tree.heading(key, text=label)
            tree.column(key, width=width, minwidth=90, stretch=True)
        return tree

    def _access_query(self, limit=None):
        sql = """SELECT h.id, h.date_heure, h.user_id,
                        COALESCE(u.nom, 'Inconnu'), h.resultat
                 FROM historique h LEFT JOIN users u ON u.id = h.user_id
                 ORDER BY h.id DESC"""
        if limit is not None:
            return self.db.execute(sql + " LIMIT ?", (limit,)).fetchall()
        return self.db.execute(sql).fetchall()

    def _refresh_recent(self):
        if self.latest_tree is None or not self.latest_tree.winfo_exists():
            return
        for item in self.latest_tree.get_children():
            self.latest_tree.delete(item)
        for _id, date, code, name, result in self._access_query(limit=5):
            self.latest_tree.insert("", "end", values=(date, code, name, result))

    def _draw_door(self):
        if self.current_page != "dashboard":
            return
        if not hasattr(self, "door_canvas") or not self.door_canvas.winfo_exists():
            return
        canvas = self.door_canvas
        canvas.delete("all")
        canvas.create_rectangle(75, 8, 193, 175, fill="#41536C", outline="#536984", width=3)
        if self.door_open:
            canvas.create_rectangle(82, 15, 186, 168, fill="#0B2830", outline="")
            canvas.create_polygon(84, 15, 139, 36, 139, 148, 84, 168,
                                  fill="#2DCCA9", outline="#76F7DF", width=2)
            canvas.create_oval(128, 90, 136, 98, fill=AMBER, outline="")
            canvas.create_text(225, 90, text="✓", fill=GREEN,
                               font=("Segoe UI", 23, "bold"))
        else:
            canvas.create_rectangle(83, 16, 185, 167,
                                    fill="#C65A65", outline="#FB8991", width=2)
            canvas.create_rectangle(95, 28, 172, 156,
                                    outline="#DD7780", width=2)
            canvas.create_oval(165, 88, 175, 98, fill=AMBER, outline="")
            canvas.create_text(225, 90, text="●", fill=RED,
                               font=("Segoe UI", 19, "bold"))
        if hasattr(self, "door_label") and self.door_label.winfo_exists():
            self.door_label.configure(text="PORTE OUVERTE" if self.door_open else "PORTE FERMEE",
                                      text_color=GREEN if self.door_open else RED)

    def _open_door(self):
        if self.door_job is not None:
            self.after_cancel(self.door_job)
        if self.countdown_job is not None:
            self.after_cancel(self.countdown_job)
        self.door_open = True
        self.door_close_at = time.monotonic() + OPEN_TIME_MS / 1000
        self._draw_door()
        self.door_job = self.after(OPEN_TIME_MS, self._close_door)
        self._update_door_countdown()

    def _update_door_countdown(self):
        self.countdown_job = None
        if not self.door_open:
            return
        remaining = max(0, self.door_close_at - time.monotonic())
        if self.current_page == "dashboard" and self.door_label.winfo_exists():
            self.door_label.configure(text=f"PORTE OUVERTE  ·  {remaining:.1f} s")
        self.countdown_job = self.after(180, self._update_door_countdown)

    def _close_door(self):
        self.door_job = None
        if self.countdown_job is not None:
            self.after_cancel(self.countdown_job)
            self.countdown_job = None
        self.door_open = False
        self._draw_door()

    def _clear_camera_preview(self, message=None):
        """Retirer l'image avant de liberer sa reference, sur le thread Tk."""
        canvas = getattr(self, "camera_label", None)
        if (not self.closing and self.current_page == "dashboard"
                and canvas is not None and canvas.winfo_exists()):
            canvas.delete("all")
            self.camera_canvas_image_id = None
            width = max(320, canvas.winfo_width())
            height = max(267, canvas.winfo_height())
            self.camera_canvas_text_id = canvas.create_text(
                width // 2, height // 2,
                text=message or "Cliquez sur Demarrer pour activer la webcam",
                fill=MUTED, font=("Segoe UI", 12),
                justify="center", width=max(280, width-30)
            )
        self.camera_preview_photo = None

    def _schedule_camera_tick(self):
        if self.camera_job is None and not self.closing:
            self.camera_job = self.after(CAMERA_DISPLAY_MS, self._camera_ui_tick)

    def start_camera(self):
        if self.closing or self.current_page != "dashboard" or self.camera_running:
            return

        if ((self.camera_thread is not None and self.camera_thread.is_alive())
                or (self.camera_scan_thread is not None and self.camera_scan_thread.is_alive())):

            self.camera_restart_requested = True
            self.camera_status.configure(text="●  REDÉMARRAGE...", text_color=AMBER)
            self._schedule_camera_tick()
            return

        self.camera_restart_requested = False
        self.camera_generation += 1
        generation = self.camera_generation
        self.camera_stop_event = threading.Event()
        self.camera_running = True
        self.camera_error = False
        self.scanned_code = None
        self.absent_since = None
        with self.camera_lock:
            self.camera_latest_frame = None
        self.camera_last_frame_at = time.monotonic()
        self.camera_stalled = False
        with self.camera_scan_lock:
            self.camera_scan_frame = None
            self.camera_scan_result = (generation, "", None, 0)
            self.camera_scan_sequence = 0
        self.camera_scan_event.clear()
        self.last_processed_scan_sequence = 0
        self._clear_camera_preview("Ouverture de la webcam...")
        self.camera_status.configure(text="●  DEMARRAGE...", text_color=AMBER)
        self.camera_thread = threading.Thread(
            target=self._camera_worker_loop,
            args=(generation, self.camera_stop_event),
            daemon=True,
            name="qr-webcam",
        )
        self.camera_thread.start()
        self._schedule_camera_tick()

    def stop_camera(self):
        """Demande d'arret non bloquante: la webcam est liberee par son thread."""
        self.camera_running = False
        self.camera_restart_requested = False
        if self.camera_stop_event is not None:
            self.camera_stop_event.set()
        self.camera_scan_event.set()
        self.scanned_code = None
        self.absent_since = None
        with self.camera_lock:
            self.camera_latest_frame = None
        with self.camera_scan_lock:
            self.camera_scan_frame = None
        self._clear_camera_preview()
        if not self.closing:
            if self.current_page == "dashboard" and self.camera_status.winfo_exists():
                stopping = self.camera_thread is not None and self.camera_thread.is_alive()
                self.camera_status.configure(
                    text="●  FERMETURE..." if stopping else "●  ARRETEE",
                    text_color=AMBER if stopping else RED,
                )
            if ((self.camera_thread is not None and self.camera_thread.is_alive())
                    or (self.camera_scan_thread is not None and self.camera_scan_thread.is_alive())):
                self._schedule_camera_tick()

    @staticmethod
    def _decode_qr(frame, detector, clahe, attempts):
        """Essai naturel, puis amelioration de contraste si necessaire.

        Le decodage tourne hors du thread de capture pour garder la video fluide.
        """
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        data, points, _ = detector.detectAndDecode(gray)
        if data:
            return data.strip(), points

        if attempts % 2 == 0:
            improved = clahe.apply(gray)
            data, points, _ = detector.detectAndDecode(improved)
            if data:
                return data.strip(), points

        if attempts % 4 == 0 and gray.shape[1] <= 800:
            enlarged = cv2.resize(gray, None, fx=1.5, fy=1.5,
                                   interpolation=cv2.INTER_CUBIC)
            data, points, _ = detector.detectAndDecode(enlarged)
            if data:
                if points is not None:
                    points = points / 1.5
                return data.strip(), points
        return "", None

    def _camera_scan_worker_loop(self, generation, stop_event):
        """Thread QR independant, sans acces a Tkinter ni a SQLite."""
        detector = cv2.QRCodeDetector()
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        count = 0
        try:
            while not stop_event.is_set():
                if not self.camera_scan_event.wait(timeout=0.3):
                    continue
                self.camera_scan_event.clear()
                if stop_event.is_set():
                    break
                with self.camera_scan_lock:
                    frame = self.camera_scan_frame
                    self.camera_scan_frame = None
                if frame is None:
                    continue
                count += 1
                try:
                    data, points = self._decode_qr(frame, detector, clahe, count)
                except cv2.error as exc:
                    print("[CAMERA] Echec ponctuel de lecture QR :", exc)
                    data, points = "", None
                with self.camera_scan_lock:
                    self.camera_scan_sequence += 1
                    self.camera_scan_result = (
                        generation, data, points, self.camera_scan_sequence
                    )
                stop_event.wait(QR_SCAN_INTERVAL_S)
        except Exception as exc:
            if not stop_event.is_set():
                self.camera_events.put(("error", generation, "Decodeur QR : " + str(exc)))
                stop_event.set()
        finally:
            self.camera_events.put(("scan_stopped", generation, ""))

    def _camera_worker_loop(self, generation, stop_event):
        """Acquisition webcam uniquement: pas de detectAndDecode bloquant."""
        capture = None
        try:
            capture = cv2.VideoCapture(0, cv2.CAP_DSHOW)
            if not capture.isOpened():
                capture.release()
                capture = cv2.VideoCapture(0)
            if not capture.isOpened():
                raise RuntimeError("Impossible d'ouvrir la webcam (camera occupee ?)")
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            capture.set(cv2.CAP_PROP_FPS, 20)
            capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self.camera_scan_thread = threading.Thread(
                target=self._camera_scan_worker_loop,
                args=(generation, stop_event),
                daemon=True, name="qr-decode"
            )
            self.camera_scan_thread.start()
            self.camera_events.put(("ready", generation, ""))
            failed_reads = 0
            last_scan_frame_at = 0.0
            while not stop_event.is_set():
                ok, frame = capture.read()
                if not ok or frame is None or frame.size == 0:
                    failed_reads += 1
                    if failed_reads >= 12:
                        raise RuntimeError("La webcam ne fournit plus d'images")
                    stop_event.wait(0.08)
                    continue
                failed_reads = 0
                now = time.monotonic()

                if now - last_scan_frame_at >= QR_SCAN_INTERVAL_S:
                    with self.camera_scan_lock:
                        self.camera_scan_frame = frame
                    self.camera_scan_event.set()
                    last_scan_frame_at = now
                with self.camera_scan_lock:
                    scan_generation, data, points, scan_seq = self.camera_scan_result
                if scan_generation != generation:
                    data, points, scan_seq = "", None, 0

                with self.camera_lock:
                    self.camera_latest_frame = (
                        generation, frame, data, points, scan_seq
                    )
                stop_event.wait(CAMERA_READ_WAIT_S)
        except Exception as exc:
            if not stop_event.is_set():
                self.camera_events.put(("error", generation, str(exc)))
        finally:
            stop_event.set()
            self.camera_scan_event.set()
            if capture is not None:
                try:
                    capture.release()
                except Exception:
                    pass
            self.camera_events.put(("stopped", generation, ""))

    def _hardware_status(self, text, color):
        if self.closing:
            return
        self.stm32_status.configure(text="● STM32 : " + text, text_color=color)

    def _request_sync(self):
        """Actualiser toutes les autorisations. Ne modifie pas access.db."""
        if self.closing:
            return
        self.sync_revision += 1
        revision = self.sync_revision
        self.stm32_ready = False
        if self.door_open:
            self._close_door()

        try:
            identifiers = [row[0] for row in self.db.execute(
                "SELECT id FROM users WHERE autorise = 1 ORDER BY id"
            ).fetchall()]
        except sqlite3.Error as exc:
            self._hardware_status("base SQLite indisponible", RED)
            print("[STM32] Lecture SQL impossible :", exc)
            return

        invalid = [code for code in identifiers if not STM32_ID_PATTERN.fullmatch(code)]
        if len(identifiers) > STM32_MAX_USERS or invalid:
            self._hardware_status("donnees incompatibles", RED)
            print("[STM32] Synchronisation bloquee : max 20 utilisateurs, "
                  "identifiants de 1 a 15 caracteres A-Z, 0-9, _ ou -.", invalid)
            return

        self._hardware_status("synchronisation...", AMBER)
        self.stm32.synchronize(identifiers, revision)

    def _poll_bridge_events(self):
        self.bridge_job = None
        if self.closing:
            return
        try:
            while True:
                event = self.bridge_events.get_nowait()
                kind = event[0]
                if kind == "synced":
                    _, revision, count = event
                    if revision == self.sync_revision:
                        self.stm32_ready = True
                        self._hardware_status(f"connecte ({count} actifs)", GREEN)
                        print(f"[STM32] Synchronisation OK : {count} utilisateurs")
                elif kind == "sync_failed":
                    _, revision, error = event
                    if revision == self.sync_revision:
                        self._mark_link_offline(error)
                elif kind == "link_lost":
                    self._mark_link_offline(event[1])
                elif kind == "check_done":
                    _, request_id, revision, response, error = event
                    self._finish_check(request_id, revision, response, error)
        except queue.Empty:
            pass
        if not self.closing:
            self.bridge_job = self.after(80, self._poll_bridge_events)

    def _mark_link_offline(self, error):
        self.stm32_ready = False
        if self.door_open:
            self._close_door()
        self._hardware_status("hors ligne / erreur", RED)
        print("[STM32] Liaison indisponible :", error)

    def _set_result(self, status, details, color):
        self.last_result = (status, details, color)
        if self.current_page == "dashboard":
            self.result_label.configure(text=status, text_color=color)
            self.result_details.configure(text=details)

    def _record_access(self, code, name, status, allowed=False):
        date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            self.db.execute(
                "INSERT INTO historique (user_id, date_heure, resultat) VALUES (?, ?, ?)",
                (code[:128], date, status)
            )
            self.db.commit()
        except sqlite3.Error as exc:
            messagebox.showerror("Base SQLite", f"Enregistrement impossible : {exc}")
        if allowed:
            self._open_door()
        self._set_result(status, f"{name}  ·  {code[:45]}  ·  {date}",
                         GREEN if allowed else RED)
        self._refresh_recent()
        print(f"{date} | {code[:50]} | {name} | {status}")

    def _finish_check(self, request_id, revision, response, error):
        code = self.pending_checks.pop(request_id, None)
        if code is None:
            return
        if error:
            self._record_access(code, "STM32 indisponible", "ACCESS REFUSE - ERREUR STM32")
            return
        if revision != self.sync_revision or not self.stm32_ready:
            self._record_access(code, "Etat modifie", "ACCESS REFUSE - SYNCHRONISATION")
            return


        user = self.db.execute(
            "SELECT nom, autorise FROM users WHERE id = ?", (code,)
        ).fetchone()
        name = user[0] if user else "Utilisateur inconnu"
        locally_allowed = bool(user and user[1] == 1)
        if response == "ACCESS AUTORISE" and locally_allowed:
            self._record_access(code, name, "ACCESS AUTORISE", allowed=True)
        elif response == "ACCESS REFUSE" and not locally_allowed:
            self._record_access(code, name, "ACCESS REFUSE")
        else:
            self._record_access(code, name, "ACCESS REFUSE - DROITS DESYNCHRONISES")
            self._request_sync()

    def _camera_ui_tick(self):
        """Thread principal Tk: evenement webcam, verification QR et affichage."""
        self.camera_job = None
        if self.closing:
            return

        while True:
            try:
                kind, generation, details = self.camera_events.get_nowait()
            except queue.Empty:
                break
            if generation != self.camera_generation:
                continue
            if kind == "ready" and self.camera_running and self.current_page == "dashboard":
                self.camera_status.configure(text="●  ACTIVE", text_color=GREEN)
            elif kind == "error":
                self.camera_error = True
                self.camera_running = False
                if self.camera_stop_event is not None:
                    self.camera_stop_event.set()
                print("[CAMERA]", details)
                if self.current_page == "dashboard":
                    self.camera_status.configure(text="●  ERREUR", text_color=RED)
                    self._clear_camera_preview("Camera indisponible. Relancez Demarrer.")
            elif kind == "stopped":
                self.camera_running = False
                self.camera_thread = None
                if self.current_page == "dashboard" and not self.camera_error:
                    self.camera_status.configure(text="●  ARRETEE", text_color=RED)
            elif kind == "scan_stopped":
                self.camera_scan_thread = None


        capture_busy = self.camera_thread is not None and self.camera_thread.is_alive()
        decoder_busy = (self.camera_scan_thread is not None
                        and self.camera_scan_thread.is_alive())
        if self.camera_restart_requested and not capture_busy and not decoder_busy:
            self.camera_restart_requested = False
            if self.current_page == "dashboard" and not self.closing:
                self.start_camera()
                return

        with self.camera_lock:
            latest = self.camera_latest_frame
            self.camera_latest_frame = None

        if (latest is not None and latest[0] == self.camera_generation
                and self.camera_running and self.current_page == "dashboard"
                and hasattr(self, "camera_label")
                and self.camera_label.winfo_exists()):
            self.camera_last_frame_at = time.monotonic()
            self.camera_stalled = False
            _, frame, data, points, scan_seq = latest
            self._render_camera_frame(frame, data, points, scan_seq)
        elif (self.camera_running and not self.camera_stalled
              and time.monotonic() - self.camera_last_frame_at > 3.0):
            self.camera_stalled = True
            if self.current_page == "dashboard":
                self.camera_status.configure(text="●  SANS IMAGE", text_color=AMBER)
                self._clear_camera_preview(
                    "Flux video temporairement indisponible.\n"
                    "Appuyez sur Arreter puis Demarrer."
                )

        if (self.camera_running
                or (self.camera_thread is not None and self.camera_thread.is_alive())
                or (self.camera_scan_thread is not None and self.camera_scan_thread.is_alive())
                or self.camera_restart_requested):
            self._schedule_camera_tick()

    def _render_camera_frame(self, frame, data, points, scan_seq):
        """Afficher chaque frame mais traiter chaque resultat QR une seule fois."""
        now = time.monotonic()
        if scan_seq and scan_seq != self.last_processed_scan_sequence:
            self.last_processed_scan_sequence = scan_seq
            if data:
                self.absent_since = None


                if data != self.scanned_code:
                    self.scanned_code = data
                    self._check_access(data)
            else:
                if self.absent_since is None:
                    self.absent_since = now
                elif now - self.absent_since >= ABSENCE_DELAY_S:
                    self.scanned_code = None

        if points is not None and data:
            try:
                polygon = points[0].astype(int)
                color = (80, 214, 130) if self.last_result[2] == GREEN else (90, 100, 240)
                cv2.polylines(frame, [polygon], True, color, 2)
            except (cv2.error, IndexError, ValueError):
                pass

        canvas = self.camera_label
        canvas_width = max(300, canvas.winfo_width())
        canvas_height = max(200, canvas.winfo_height())
        width = min(520, max(280, canvas_width - 12))
        height = min(canvas_height - 8, max(150, round(width * frame.shape[0] / frame.shape[1])))
        width = max(2, width)
        height = max(2, height)
        frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb)



        if (self.camera_preview_photo is None
                or self.camera_preview_photo.width() != width
                or self.camera_preview_photo.height() != height):
            photo = ImageTk.PhotoImage(image, master=self)
            self.camera_preview_photo = photo
            if self.camera_canvas_image_id is None:
                canvas.delete("all")
                self.camera_canvas_image_id = canvas.create_image(
                    canvas_width // 2, canvas_height // 2,
                    image=photo, anchor="center"
                )
            else:
                canvas.itemconfigure(self.camera_canvas_image_id, image=photo)
        else:
            self.camera_preview_photo.paste(image)

    def _check_access(self, code):


        if not STM32_ID_PATTERN.fullmatch(code):
            self._record_access(code, "QR invalide", "ACCESS REFUSE - FORMAT QR INVALIDE")
            return
        if not self.stm32_ready:
            self._record_access(code, "STM32 indisponible", "ACCESS REFUSE - STM32 HORS LIGNE")
            return
        if self.pending_checks:
            self._record_access(code, "Verification en cours", "ACCESS REFUSE - CONTROLE OCCUPE")
            return

        self.next_check_id += 1
        request_id = self.next_check_id
        self.pending_checks[request_id] = code
        self._set_result("VERIFICATION STM32...", f"QR detecte : {code}", AMBER)
        self.stm32.check(code, request_id, self.sync_revision)

    def _build_users(self):
        area = ctk.CTkScrollableFrame(self.page_host, fg_color=BG)
        area.grid(row=0, column=0, sticky="nsew")
        add = self._card(area)
        add.pack(fill="x", padx=5, pady=(0, 15))
        self._text(add, "Ajouter un utilisateur et creer son QR Code", 17, WHITE, True).pack(
            anchor="w", padx=20, pady=(17, 11))
        form = ctk.CTkFrame(add, fg_color="transparent")
        form.pack(fill="x", padx=20, pady=(0, 18))
        form.grid_columnconfigure((0, 1), weight=1)
        self.user_code = ctk.CTkEntry(form, height=40, placeholder_text="Identifiant (ex. USER010)",
                                       fg_color=BG, border_color=BORDER)
        self.user_code.grid(row=0, column=0, sticky="ew", padx=(0, 9))
        self.user_name = ctk.CTkEntry(form, height=40, placeholder_text="Nom et prenom",
                                       fg_color=BG, border_color=BORDER)
        self.user_name.grid(row=0, column=1, sticky="ew", padx=(0, 9))
        self._button(form, "+ Ajouter et generer QR", self.add_user,
                     primary=True, width=210).grid(row=0, column=2)

        section = self._card(area)
        section.pack(fill="both", expand=True, padx=5)
        head = ctk.CTkFrame(section, fg_color="transparent")
        head.pack(fill="x", padx=17, pady=(18, 10))
        self._text(head, "Liste des utilisateurs", 17, WHITE, True).pack(side="left")
        self.search_users = ctk.StringVar(value="")
        search = ctk.CTkEntry(head, textvariable=self.search_users, width=230,
                              placeholder_text="Rechercher...", height=35,
                              fg_color=BG, border_color=BORDER)
        search.pack(side="right")
        self.search_users.trace_add("write", lambda *_: self._refresh_users())
        self.user_tree = self._tree(section,
            [("code", "Identifiant", 180), ("name", "Nom", 300), ("status", "Statut", 180)], 10)
        self.user_tree.pack(fill="both", expand=True, padx=17, pady=(0, 12))
        actions = ctk.CTkFrame(section, fg_color="transparent")
        actions.pack(fill="x", padx=17, pady=(0, 17))
        self._button(actions, "✓ Activer", lambda: self._set_authorization(1), width=125).pack(side="left", padx=(0, 8))
        self._button(actions, "⊘ Desactiver", lambda: self._set_authorization(0), width=145).pack(side="left", padx=(0, 8))
        self._button(actions, "Supprimer", self._delete_user, width=120, color="#713242").pack(side="left", padx=(0, 8))
        self._button(actions, "Voir QR Code", self._open_selected_qr, width=145).pack(side="left")
        self._refresh_users()

    def add_user(self):
        code = self.user_code.get().strip().upper()
        name = self.user_name.get().strip()
        if not code or not name:
            messagebox.showwarning("Formulaire", "Renseignez l'identifiant et le nom.")
            return
        if not STM32_ID_PATTERN.fullmatch(code):
            messagebox.showwarning("Identifiant", "Utilisez 1 a 15 caracteres : A-Z, 0-9, _ ou -. (limite STM32)")
            return
        if self.db.execute("SELECT 1 FROM users WHERE id = ?", (code,)).fetchone():
            messagebox.showerror("Identifiant", "Cet identifiant existe deja.")
            return
        QR_FOLDER.mkdir(parents=True, exist_ok=True)
        path = QR_FOLDER / f"{code}.png"
        if path.exists():
            messagebox.showerror("QR Code", "Ce QR Code existe deja. Il ne sera pas remplace.")
            return
        created = False
        try:
            img = qrcode.make(code)
            img.save(path)
            created = True
            self.db.execute("INSERT INTO users (id, nom, autorise) VALUES (?, ?, ?)",
                            (code, name, 1))
            self.db.commit()
        except (OSError, sqlite3.Error, ValueError) as exc:
            self.db.rollback()
            if created:
                path.unlink(missing_ok=True)
            messagebox.showerror("Ajout impossible", str(exc))
            return
        self.user_code.delete(0, "end")
        self.user_name.delete(0, "end")
        self._refresh_users()
        self._request_sync()
        messagebox.showinfo("Utilisateur ajoute", f"{name} ajoute dans SQLite.\n"
                            f"Synchronisation STM32 en cours.\nQR Code : {path}")

    def _refresh_users(self):
        if self.user_tree is None or not self.user_tree.winfo_exists():
            return
        text = self.search_users.get().strip().lower() if self.search_users else ""
        for item in self.user_tree.get_children():
            self.user_tree.delete(item)
        for code, name, authorized in self.db.execute(
            "SELECT id, nom, autorise FROM users ORDER BY id").fetchall():
            if text and text not in (code + " " + name).lower():
                continue
            self.user_tree.insert("", "end", values=(code, name,
                "Autorise" if authorized else "Desactive"))

    def _selected_user_id(self):
        if self.user_tree is None:
            return None
        selected = self.user_tree.selection()
        if not selected:
            messagebox.showwarning("Selection", "Selectionnez un utilisateur dans le tableau.")
            return None
        return str(self.user_tree.item(selected[0], "values")[0])

    def _set_authorization(self, value):
        code = self._selected_user_id()
        if code is None:
            return
        self.db.execute("UPDATE users SET autorise = ? WHERE id = ?", (value, code))
        self.db.commit()
        self._refresh_users()
        self._request_sync()
        messagebox.showinfo("Statut actualise", f"{code} : {'autorise' if value else 'desactive'}.\n"
                            "Synchronisation STM32 en cours.")

    def _delete_user(self):
        code = self._selected_user_id()
        if code is None:
            return
        if not messagebox.askyesno("Confirmation", f"Supprimer {code} ?\nL'historique sera conserve."):
            return
        self.db.execute("DELETE FROM users WHERE id = ?", (code,))
        self.db.commit()
        self._refresh_users()
        self._request_sync()
        messagebox.showinfo("Suppression", "Utilisateur supprime de SQLite.\n"
                            "Synchronisation STM32 en cours.\nLe fichier QR est conserve.")

    def _open_selected_qr(self):
        code = self._selected_user_id()
        if code is None:
            return
        path = QR_FOLDER / f"{code}.png"
        if not path.exists():
            messagebox.showwarning("QR absent", "Le fichier QR est introuvable.\n" + str(path))
            return
        preview = ctk.CTkToplevel(self)
        preview.title(f"QR Code - {code}")
        preview.geometry("365x435")
        preview.configure(fg_color=BG)
        preview.transient(self)
        self._text(preview, code, 21, WHITE, True).pack(pady=(22, 14))
        with Image.open(path) as img:
            pil = img.convert("RGB")
        preview.qr_image = ctk.CTkImage(light_image=pil, dark_image=pil, size=(285, 285))
        ctk.CTkLabel(preview, text="", image=preview.qr_image).pack(pady=5)
        self._text(preview, "QR Code de demonstration", 11, MUTED).pack(pady=8)

    def _build_history(self):
        area = self._card(self.page_host)
        area.grid(row=0, column=0, sticky="nsew", padx=5)
        self._text(area, "Journal des tentatives d'acces", 17, WHITE, True).pack(
            anchor="w", padx=18, pady=(20, 14))
        bar = ctk.CTkFrame(area, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(0, 15))
        self.search_history = ctk.StringVar(value="")
        self.history_filter = ctk.StringVar(value="Tous")
        ctk.CTkEntry(bar, textvariable=self.search_history, width=250, height=40,
                     placeholder_text="Rechercher nom ou identifiant",
                     fg_color=BG, border_color=BORDER).pack(side="left", padx=(0, 10))
        ctk.CTkOptionMenu(bar, variable=self.history_filter, height=40, width=155,
                          values=["Tous", "Autorises", "Refuses"],
                          fg_color=CARD_2, button_color="#29445D",
                          button_hover_color="#375670").pack(side="left", padx=(0, 10))
        self._button(bar, "Exporter CSV", self.export_csv, primary=True, width=145).pack(side="right")
        self.history_tree = self._tree(area,
            [("date", "Date et heure", 175), ("code", "Identifiant", 160),
             ("name", "Utilisateur", 190), ("result", "Decision", 180)], 14)
        self.history_tree.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        self.search_history.trace_add("write", lambda *_: self._refresh_history())
        self.history_filter.trace_add("write", lambda *_: self._refresh_history())
        self._refresh_history()
        self._text(area, "Les filtres s'appliquent egalement a l'export CSV.", 11, MUTED).pack(
            anchor="w", padx=18, pady=(0, 17))

    def _refresh_history(self):
        if self.history_tree is None or not self.history_tree.winfo_exists():
            return
        search = self.search_history.get().strip().lower()
        mode = self.history_filter.get()
        self.history_rows = []
        for _id, date, code, name, result in self._access_query():
            if search and search not in f"{code} {name}".lower():
                continue
            if mode == "Autorises" and "AUTORISE" not in result:
                continue
            if mode == "Refuses" and "REFUSE" not in result:
                continue
            self.history_rows.append((date, code, name, result))
        for item in self.history_tree.get_children():
            self.history_tree.delete(item)
        for row in self.history_rows:
            self.history_tree.insert("", "end", values=row)

    @staticmethod
    def _safe_csv_cell(value):

        text = str(value) if value is not None else ""
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text

    def export_csv(self):
        path = filedialog.asksaveasfilename(
            title="Exporter le journal", defaultextension=".csv",
            initialfile="historique_acces.csv", filetypes=[("Fichier CSV", "*.csv")],
            parent=self)
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f, delimiter=";")
                writer.writerow(["Date et heure", "Identifiant", "Nom", "Resultat"])
                for row in self.history_rows:
                    writer.writerow([self._safe_csv_cell(value) for value in row])
            messagebox.showinfo("Export termine", f"{len(self.history_rows)} ligne(s) exportee(s).\n{path}")
        except OSError as exc:
            messagebox.showerror("Export impossible", str(exc))

    def close_app(self):
        if self.closing:
            return
        self.closing = True
        if self.bridge_job is not None:
            self.after_cancel(self.bridge_job)
            self.bridge_job = None
        if self.camera_job is not None:
            self.after_cancel(self.camera_job)
            self.camera_job = None

        self.stm32.stop()
        self.stop_camera()
        if self.door_job is not None:
            self.after_cancel(self.door_job)
            self.door_job = None
        if self.countdown_job is not None:
            self.after_cancel(self.countdown_job)
            self.countdown_job = None
        self.db.close()
        self.destroy()


if __name__ == "__main__":
    app = AccessApp()
    app.mainloop()
