# QR Access Control

A local QR-code access-control prototype for a PC and STM32 Blue Pill.

The application reads QR codes with the computer webcam, manages users in
SQLite, records access attempts, and sends authorization checks to an
STM32F103C8T6 over USB CDC. The STM32 decides whether to accept an identifier
and controls an MG90S servo motor.

This project was created as part of my education in embedded systems and
robotics. It is free to use under the [MIT License](LICENSE), including for
commercial purposes. The educational prototype is provided without warranty.

## Project overview

![System architecture](photos%20de%20projet/architecture.png)

The PC handles camera capture, QR decoding, user administration, and history.
The STM32 receives synchronized authorized identifiers, makes the access
decision, and drives the servo when access is granted.

| Desktop interface | Prototype components |
|---|---|
| ![QR Access dashboard](photos%20de%20projet/tableau%20de%20bord.png) | ![STM32, servo, and ST-Link](photos%20de%20projet/materiels.png) |

## Features

- Live QR-code capture with OpenCV
- CustomTkinter desktop interface
- Local SQLite user and access-history databases
- USB CDC communication with STM32 at 115200 baud
- Dynamic synchronization of authorized users
- MG90S PWM control with an automatic five-second open period
- CSV export of access history
- Test data and test QR-code generation

## Repository layout

```text
.
|-- application python/
|   |-- interface_pro_stm32_camera_amelioree.py
|   |-- database.py
|   |-- create_qr.py
|   |-- sync_db_stm32.py
|   |-- test_*.py
|   |-- requirements.txt
|   `-- QR_Codes/
|-- QR_Access_STM32/
|   |-- Core/
|   |-- USB_DEVICE/
|   `-- QR_Access_STM32.ioc
|-- photos de projet/
`-- .env.example
```

The academic report, presentation, and unreviewed screenshots are kept out of
the public repository because they contain personal or machine-specific details.

## Hardware

- STM32F103C8T6 Blue Pill
- MG90S servo motor
- ST-Link V2 for firmware flashing
- USB cable for CDC communication
- Computer webcam
- External 5 V supply for the servo, sharing ground with the STM32

Do not power the MG90S directly from a STM32 GPIO or the 3.3 V rail.

## Software requirements

- Windows 10 or 11
- Python 3.12
- STM32CubeIDE
- Webcam accessible as camera 0

## Installation

From the repository root:

```powershell
cd ".\application python"
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Initialize the local database and test users:

```powershell
python database.py
python create_qr.py
```

## STM32 configuration

1. Open `QR_Access_STM32\QR_Access_STM32.ioc` in STM32CubeIDE.
2. Build and flash the firmware from `QR_Access_STM32\Core\Src\main.c`.
3. Connect the board over USB.
4. Find the CDC serial port in Windows Device Manager.
5. Set the environment variable before starting the application.

PowerShell:

```powershell
$env:STM32_PORT = "COM3"
```

Replace `COM3` with the port assigned to the STM32 on your computer.
You can copy `.env.example` to `.env` as a reminder of the required setting.
The Python scripts do not automatically load `.env`.

## Run the application

```powershell
cd ".\application python"
python interface_pro_stm32_camera_amelioree.py
```

In the interface:

1. Start the webcam.
2. Synchronize the STM32 with the authorized SQLite users.
3. Present a test QR code.
4. Confirm the result in the dashboard and access history.

## USB CDC protocol

| Command | Purpose |
|---|---|
| `CLEAR` | Remove all users currently stored in STM32 RAM |
| `ADD TEST001` | Add an authorized identifier |
| `DEL TEST001` | Remove an identifier |
| `CHECK TEST001` | Check an identifier and open the servo if authorized |

The STM32 RAM authorization list supports at most 20 identifiers.
It is rebuilt after synchronization and is lost after a power cycle.

## Test scripts

Run these only while the STM32 and its CDC port are connected:

```powershell
$env:STM32_PORT = "COM3"
python test_reception.py
python test_stm32.py
python test_users_stm32.py
python test_camera.py
```

`test_camera.py` is an OpenCV-only access test and does not control the
STM32 or the physical servo.

## Security and limits

This repository is an educational prototype, not a production access-control
system. The QR identifier is not a cryptographically signed credential.

Current limitations:

- Authorization data is stored in STM32 RAM, not Flash.
- The servo controls a prototype model, not a complete mechanical lock.
- QR codes contain plain identifiers.
- The STM32 USB port must be configured locally.
- The SQLite database and access history are ignored by Git.

## License

Original project materials are licensed under the [MIT License](LICENSE).
Bundled STM32, CMSIS, and other third-party components remain under their
respective upstream licenses; see the license files included with those
components.
