# EFA Linker Manager

[![en](https://img.shields.io/badge/lang-en-red.svg)](README.md)
[![pt-BR](https://img.shields.io/badge/lang-pt--BR-green.svg)](README.pt-BR.md)

Manage games and saves on the EFA-Linker Simple 512 from Linux or Windows.
The Qt app can also open local flash images and SRAM backups.

- Upload, download, and remove games. Upload a `.gba` file or a ZIP containing one `.gba` file.
- Upload, download, and remove a game's save from its side panel.
- Back up data before changing flash or SRAM and verify writes by reading them back.
- Use **Advanced** to manage backups, open images, see the activity log, or recover the cartridge.

USB transfers were tested on a Simple 512 with the EFABoot GBA menu on
Fedora. An 8 MiB ROM and a 32 KiB SRAM save passed byte-for-byte upload
and download tests. Removing a game was also tested by verifying the next
game and its save after they were moved. USB on Windows still needs to
be tested with the physical cartridge.

## Run the app

Use Python 3.10 or later and a compatible version of PySide6. The
app opens in English by default. Choose **🇧🇷 Português** in the upper
right to switch languages. The app remembers your choice.

```sh
python -m pip install -r requirements.txt
python efa_manager.py
```

Run `python efa_manager.py --usb` to look for the cartridge at launch
or `python efa_manager.py --demo` to try the interface with sample data.
To open an existing flash backup and its saves, run the following command.

```sh
python efa_manager.py --image efa-flash.bin --sram efa-sram.bin
```

## Connect the cartridge

Connect the cartridge to the computer with the cartridge outside the GBA.
The Cypress chip first appears as `04b4:6473` and reappears as
`0548:1007` once the firmware has been loaded into RAM. Click **Connect**
and select the **EFA Simple 1.0** ZIP. The app verifies the original
driver from that ZIP before extracting the firmware. Keep the ZIP locally.
[EFA Simple 1.0 client mirror](https://giltesa.com/2010/12/29/efa-extreme-flash-advance-drivers-y-software)

### Linux

Install libusb 1.0. On Fedora, this udev rule lets the logged-in desktop
user access the cartridge.

```sh
sudo dnf install libusb1
sudo install -m 0644 70-efa-linker.rules /etc/udev/rules.d/70-efa-linker.rules
sudo udevadm control --reload-rules
```

Reconnect the cartridge to apply the rule and open the app from your
desktop session.

### Windows

1. Install Python and PySide6. Place the `libusb-1.0.dll` that matches
   your Python architecture next to `efa_manager.py`. [libusb releases](https://github.com/libusb/libusb/releases)
2. With the cartridge connected, use Zadig to install **WinUSB** for
   device `04b4:6473`. Check the VID/PID shown before installing.
   [Zadig](https://zadig.akeo.ie/) · [libusb on Windows](https://github.com/libusb/libusb/wiki/Windows)
3. In the app, select the Simple 1.0 ZIP and initialize the cartridge.
   When it reappears as `0548:1007`, check that ID in Zadig and install
   **WinUSB** for it as well. Click **Connect** to open the initialized
   cartridge.

## Transfer games and saves

In **Games**, click **Upload game…** or drag a `.gba` or `.zip` file onto
the window. New games appear at the end of the list. Select a game to
download or remove it and to open its save panel. The panel supports
uploading, downloading, and removing that game's save. You can also drag
a `.sav` or `.srm` file onto the window while the game is selected.

**Remove game…** also removes that game's save and frees space. The app
backs up the affected data, keeps the remaining games and saves in order,
and reclaims flash sectors as needed when uploading. Keep the cartridge
connected until the operation finishes.

In **Advanced**, you can open the backup folder, view the activity log,
back up all 512 KiB of SRAM, or open a local image for reading. **Fix
names on GBA** fills in blank names in the EFABoot V1.0 menu. Uploading
or removing games also updates the menu names.

The app supports games up to 32 MiB that use no save, SRAM, or identifiable
EEPROM saves. Games with Flash saves still need a compatibility patch.

## Recover the cartridge

These options are available in **Advanced** when the app can connect to
the cartridge over USB, even if it cannot read the game list.

- **Recover GBA menu…** reads an EFABoot V1.0 backup from this cartridge.
  The app checks the installed game headers and rebuilds the menu names,
  preserving the installed games and SRAM. If the game list is also
  damaged, recovery stops before writing.
- **Erase all and reinstall menu…** installs an empty menu from
  `EFABoot.bin` in the EFA Simple 1.0 ZIP. This erases all games and clears
  the SRAM. It may take several minutes.

Before writing, menu recovery backs up the menu sector and SRAM, and a
reset backs up the entire flash and SRAM. The app syncs those files to
disk and reads them back to verify their hashes. Click **Open backup
folder** to find the files. If the original menu was readable, open the
backup's `flash.bin` as a local image to extract games and attach the
matching `efa-sram.bin` to extract saves.

## Diagnostic CLI on Linux

```sh
python3 efa.py probe
sudo python3 efa.py verify efasimple.zip
sudo python3 efa.py list --port 5-4
sudo python3 efa.py export --port 5-4 ROMs
sudo python3 efa.py dump --port 5-4 efa-flash.bin
```

Use the port shown by `probe` or `verify`. To back up the SRAM, reconnect
the cable and run `sudo python3 efa.py sram efasimple.zip efa-sram.bin`.
To get diagnostics in Portuguese, put `--language pt-BR` before the
subcommand, for example `python3 efa.py --language pt-BR probe`.

The flash dump and SRAM backup are separate files. The CLI uses usbfs
and keeps the firmware's original USB revision. Reconnect the cartridge
when switching between the diagnostic CLI and the desktop app.

## Protocol notes

The EFA Simple, identified as `04b4:6473`, uses `efasinit.sys` from
the Simple 1.0 client. Client 2.6.2 uses different firmware for
`04b4:8613`. The loader sends the 4,522-byte image from the Simple ZIP
to Cypress RAM and verifies it before releasing the processor. The RAM
patch arms EP1 IN once the response is ready and limits reads to 16 KiB.
[EZ-USB technical reference](https://www.keil.com/dd/docs/datashts/cypress/fx2_trm.pdf#page=145)

The cartridge LED is green when idle and red while reading or writing
games, saves, or the menu. The RAM firmware preserves the selected LED
color while using the flash bus. If the cartridge was already connected
when you updated the app, reconnect it to load the new firmware.

ROM data is organized in logical 32 KiB blocks, reordered from four
8 KiB regions. The Simple 512 has 512 Mbit of flash and 512 KiB of SRAM.
The app marks its RAM firmware with USB revision `0101` to identify it
when the device reappears.

EFABoot V1.0 displays game names from a table at `0x7800` with 64
32-byte entries in game order. The app preserves existing names and
backs up the region before writing the table.

The Linux `test-write` command is for the original lab experiment.
The app checks for Intel flash ID `0089:8816` and verifies written
blocks by reading them back.
[Intel StrataFlash datasheet](https://datasheet.octopart.com/GE28F256L30B85-Intel-datasheet-180113508.pdf#page=74)

## Repository and tests

Legacy packages, ROMs, saves, and dumps are local files ignored by Git.
The demo generates its own sample data.

Run `python -m unittest discover -s tests` to test transfer and recovery
with an in-memory cartridge.

Public-domain flag icons from [Flagpedia](https://flagpedia.net/download/icons).
