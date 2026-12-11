# galaxy-flash

A Linux desktop app that updates a Samsung phone's firmware and keeps your data. It finds the
latest official build through Bifrost, downloads and checks it, puts the phone in Download mode
and flashes it with `odin4`.

> **Warning.** Flashing firmware can leave a phone unusable or erase its data. Back up first
> and use this at your own risk; the software comes with no warranty (see `LICENSE`).
> This project is not affiliated with or endorsed by Samsung. It has been tried on very few
> phone models, so treat every other model as untested.

| Tools check | Update found | Flashing |
|---|---|---|
| ![Step 1: all tools found](docs/screenshots/tools.png) | ![Step 3: an update was found](docs/screenshots/phone.png) | ![Step 7: flashing in progress](docs/screenshots/flash.png) |

The pictures use a made-up phone and made-up build numbers.

## Requirements

galaxy-flash does not include any of these, and they are not part of this project. Install
them from their own sources and follow their own licences:

- Python 3 with PySide6 (Qt 6)
- `adb` (Android platform tools)
- `odin4`, a command-line flashing tool for Samsung phones
- Java (a JDK with `javac`) and Bifrost (`bifrost-bin` 2.1.4), the firmware downloader whose
  engine the app drives
- a udev rule that lets your user reach Samsung USB devices (vendor `04e8`)

Step 1 of the app checks all of them and prints a fix command for anything missing. Those
commands (and the Bifrost check, which asks `pacman`) are written for Arch Linux; on other
distributions install the same tools by hand.

## Install and run

```sh
./install.sh          # links ~/.local/bin/galaxy-flash and adds "Galaxy Flash" to the app launcher
galaxy-flash          # or start it from the app launcher
```

`install.sh` needs no root and can be run again. To run without installing: `bin/galaxy-flash`.
On the phone, turn on USB debugging and charge it to at least 50 %.

## The eight steps

1. **Tools**: checks adb, odin4, Java, Bifrost and the udev rule.
2. **Phone**: reads model, region, build and battery over adb (or you type them in).
3. **Update check**: asks Samsung's servers, through Bifrost, for the latest build.
   Samsung's servers expect a phone identity number (IMEI) with the request. The app never
   reads or sends your phone's own: Bifrost supplies a generated one that fits the model.
4. **Download**: fetches and decrypts the firmware, or you pick a zip you already have.
5. **Verify**: checks the files and every safety rule below.
6. **Download mode**: reboots the phone into Download mode.
7. **Flash**: runs `odin4` and shows its progress.
8. **Boot**: waits for the phone to start on the new build.

Each step explains what it found and stops when something is wrong.

## Safety behaviour

- Blocked, the app refuses: firmware for another model, a lower bootloader revision, an older
  build, or another CSC family.
- Warnings that need your yes: battery below 50 % or unknown, a build that is not the latest,
  the build the phone already runs, or an unknown CSC family (a phone entered by hand).
- Only `HOME_CSC` is flashed, never plain `CSC`, so data is kept.
- A newer bootloader revision is one-way; the flash screen says so when it applies.
- Flashing starts only after you hold the button for 2 seconds, and only with the files that
  were verified. If any changed since, you are asked to verify again.
- The window refuses to close while flashing. `odin4` keeps running if the app is stopped or
  killed, and only one copy of the app runs at a time.
- Free disk space is checked before downloading. The app never stops `odin4` itself.

## Download mode and Maintenance mode

On recent Samsung firmware, Download mode opens only from Maintenance mode. If `adb reboot
download` just restarts Android, the app notices and guides you: open Maintenance mode (the
app can open its screen, but you switch it on), power off, hold Vol Up + Vol Down while
plugging in the cable, then press Vol Up. After the update the phone may come back in
Maintenance mode, where USB debugging is off; exit it in Settings so the app can see the boot.

## Files and space

- Logs: `~/.local/state/galaxy-flash/` (override with `GALAXY_FLASH_STATE`).
- Downloads: `~/Downloads/galaxy-flash/` (override with `GALAXY_FLASH_DOWNLOADS`). A full
  firmware is large (tens of GB, about twice that once unpacked); the app checks first.

## Known limits

- Tried on very few models. Samsung can change firmware or server behaviour at any time.
- The bridge is written against Bifrost 2.1.4; other versions may not work, and step 1
  says so.
- Linux only; the install hints assume Arch.
- If a flash fails, do not unplug the phone: press **Try again**. To leave Download mode
  without flashing, hold Vol Down + Power for about 7 seconds.
- Tools outside `PATH` can be pointed to with the `ADB`, `ODIN` and `BRIDGE` environment
  variables.

## Tests

```sh
QSG_RENDER_LOOP=basic QT_QPA_PLATFORM=offscreen python -m pytest -q
python -m pytest -m network -q   # contacts Samsung's servers through Bifrost
```

The normal run is offline and uses fake `adb`, `odin4` and bridge programs; it never touches
a phone. The model, region and build strings in the tests are made up.

## Credits and licence

The app is under the MIT licence (`LICENSE`). The fonts Cormorant and Manrope are bundled in
`galaxy_flash/assets/fonts/` under the SIL Open Font License 1.1 (`OFL.txt` there):
Copyright 2015 The Cormorant Project Authors, Copyright 2018 The Manrope Project Authors.
`bridge/BifrostBridge.java` only calls Bifrost's classes; Bifrost, `odin4` and the other
tools keep their own licences.
