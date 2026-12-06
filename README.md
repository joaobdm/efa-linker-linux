# EFA Linker Manager

[![en](https://img.shields.io/badge/lang-en-red.svg)](README.md)
[![pt-BR](https://img.shields.io/badge/lang-pt--BR-green.svg)](README.pt-BR.md)

Manage games and saves on the EFA-Linker Simple 512 from Linux or Windows.
The Qt app can also open local flash images and SRAM backups.

- Upload, download, and remove games. Upload a `.gba` file or a ZIP containing one `.gba` file.
- Upload, download, and remove a game's save from its side panel.
- Back up data before changing flash or SRAM and verify writes by reading them back.
- Use **Advanced** to manage backups, open images, see the activity log, or recover the cartridge.

The included USB firmware was tested on a Simple 512 on Fedora. The app
backed up the entire cartridge, verified writes to flash and SRAM, and
restored the test areas. The included menu was installed alongside the
existing games and saves. On a physical GBA, it displayed all five game
names and launched a game. USB on Windows still needs to be tested with
the physical cartridge.

## Download and run

Get the Linux AppImage or Windows portable executable from [GitHub Releases](https://github.com/joaobdm/efa-linker-linux/releases/latest). Both packages are for x86-64 and include the USB firmware and GBA menu.

- **Linux**. Make the `.AppImage` executable and open it. If FUSE is
  unavailable, run the AppImage with `--appimage-extract-and-run`. Install
  the release's `70-efa-linker.rules` once to enable USB access.
- **Windows**. Open the `.exe` directly. To use a physical cartridge,
  apply the WinUSB setup below. The portable executable stores its language
  setting and cartridge backups in `EFA Linker Manager Data` next to the
  executable.

## Run from source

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
`0548:1007` once the firmware has been loaded into RAM.

Click **Connect** to load the included firmware into the cartridge's RAM.
The USB firmware and GBA menu are built from the sources in [`firmware/`](firmware/).
The app uses those images directly for connection, menu recovery, and reset.

For troubleshooting, `--firmware` accepts the original EFA Simple 1.0 ZIP
or `efasinit.sys`, and `--boot-menu` accepts the original reset menu.

### Linux

Install libusb 1.0. On Fedora, this udev rule lets the logged-in desktop
user access the cartridge.

```sh
sudo dnf install libusb1
sudo install -m 0644 70-efa-linker.rules /etc/udev/rules.d/70-efa-linker.rules
sudo udevadm control --reload-rules
```

Install the current rule when updating from a version that used the legacy
firmware. Reconnect the cartridge to apply it and open the app from your
desktop session.

### Windows

1. When running from source, place the `libusb-1.0.dll` that matches
   your Python architecture next to `efa_manager.py`. The portable `.exe`
   includes libusb. [libusb releases](https://github.com/libusb/libusb/releases)
2. With the cartridge connected, use Zadig to install **WinUSB** for
   device `04b4:6473`. Check the VID/PID shown before installing.
   [Zadig](https://zadig.akeo.ie/) · [libusb on Windows](https://github.com/libusb/libusb/wiki/Windows)
3. Click **Connect** in the app to load the firmware into the cartridge.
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
names on GBA** fills in blank names in the original or included menu. Uploading
or removing games also updates the menu names.

The app supports games up to 32 MiB that use no save, SRAM, or identifiable
EEPROM saves. Games with Flash saves still need a compatibility patch.

## Install the project menu

This procedure is for the **EFA-Linker Simple 512**. Click **Connect** to load
the included USB firmware into the Cypress chip's RAM. The app does this
on each USB connection. In **Advanced**, select **Install GBA menu…** and
confirm to write the included menu to the cartridge's flash.

The app verifies a backup of the affected flash sector and SRAM, then
installs and verifies the menu. It keeps the installed games, their saves,
and existing names from supported menus. When installation finishes,
disconnect the USB cable and start the cartridge in the GBA.
Use **Install GBA menu…** again to update an earlier copy of the project menu.

The included menu reuses the GBA boot header from the cartridge. On an
erased cartridge, uploading the first game creates the menu using that
game's header.

## Recover the cartridge

These options are available in **Advanced** when the app can connect to
the cartridge over USB, even if it cannot read the game list.

- **Restore GBA menu from backup…** restores a menu backup and rebuilds the
  menu for the games and saves currently on the cartridge. If the game list
  is also damaged, recovery stops before writing.
- **Erase all and reinstall menu…** installs an empty copy of the included
  menu, erases the games, and clears the SRAM. It may take several minutes.

Before writing, menu recovery backs up the menu sector and SRAM, and a
reset backs up the entire flash and SRAM. The app syncs those files to
disk and reads them back to verify their hashes. Click **Open backup
folder** to find the files. If the original menu was readable, open the
backup's `flash.bin` as a local image to extract games and attach the
matching `efa-sram.bin` to extract saves.

## Diagnostic CLI on Linux

```sh
python3 efa.py probe
sudo python3 efa.py verify
sudo python3 efa.py list --port 5-4
sudo python3 efa.py export --port 5-4 ROMs
sudo python3 efa.py dump --port 5-4 efa-flash.bin
```

Use the port shown by `probe` or `verify`. To back up the SRAM, reconnect
the cable and run `sudo python3 efa.py sram efa-sram.bin`.
Both commands also accept a legacy firmware file as an optional argument.
To get diagnostics in Portuguese, put `--language pt-BR` before the
subcommand, for example `python3 efa.py --language pt-BR probe`.

The CLI uses usbfs and shares the included firmware with the desktop app.

## Protocol notes

The loader writes the included FX1 image to Cypress RAM and verifies it
before releasing the processor. The firmware arms EP1 IN when a response
is ready, limits reads to 16 KiB, and acknowledges completion of writes.
[EZ-USB technical reference](https://www.keil.com/dd/docs/datashts/cypress/fx2_trm.pdf#page=145)

The cartridge LED is green when idle and red while reading or writing
games, saves, or the menu. The RAM firmware preserves the selected LED
color while using the flash bus. If the cartridge was already connected
when you updated the app, reconnect it to load the new firmware.

ROM data is organized in logical 32 KiB blocks, reordered from four
8 KiB regions. The Simple 512 has 512 Mbit of flash and 512 KiB of SRAM.
The app marks its RAM firmware with USB revision `0102` to identify it
when the device reappears.

The GBA menus display game names from a table at `0x7800` with 64
32-byte entries in game order. The app preserves existing names and
backs up the region before writing the table.
The included menu maps each game's starting page while reading its header,
including games in the second 32 MiB of the cartridge.

The Linux `test-write` command is for the original lab experiment.
The app checks for Intel flash ID `0089:8816` and verifies written
blocks by reading them back.
[Intel StrataFlash datasheet](https://datasheet.octopart.com/GE28F256L30B85-Intel-datasheet-180113508.pdf#page=74)

## Repository and tests

The project code is [MIT licensed](LICENSE). The release packages include
[notices for bundled components](packaging/THIRD_PARTY.md).

`firmware-local/`, legacy packages, ROMs, saves, and dumps are ignored by Git.
The demo generates its own sample data.

To rebuild the included images, run `make -B -C firmware` with SDCC,
Clang, LLD, and llvm-objcopy installed. On Fedora, pass `SDCC=sdcc-sdcc`.
Users can run the included images without installing build tools.

Run `python -m unittest discover -s tests` to test transfer and recovery
with an in-memory cartridge.

To rebuild a release package on Ubuntu 22.04 or Windows x64, install the
system dependencies listed in the [packaging workflow](.github/workflows/package.yml),
then run the following commands with Python 3.12. Windows builds use 7-Zip.

```sh
python -m pip install -r packaging/requirements.txt
python packaging/build.py v0.1.0
```

The versioned files appear in `dist/release/`.

Public-domain flag icons from [Flagpedia](https://flagpedia.net/download/icons).
