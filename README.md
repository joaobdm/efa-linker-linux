# EFA Linker Manager

[![US flag](assets/flags/us.png) English](README.md) · [![Bandeira do Brasil](assets/flags/br.png) Português](README.pt-BR.md)

Manage Game Boy Advance games and saves on the **EFA-Linker Simple 512** over USB. The desktop app runs on Linux and Windows and includes the USB firmware and the GBA game menu. You can also open a flash backup and extract games and saves without connecting a cartridge.

[Download the latest release](https://github.com/joaobdm/efa-linker-manager/releases/latest)

- [Requirements and installation](#requirements-and-installation)
- [Desktop interface](#desktop-interface)
- [Transfers and saves](#transfers-and-saves)
- [GBA menu and recovery](#gba-menu-and-recovery)
- [Troubleshooting](#troubleshooting)
- [Development and diagnostics](#development-and-diagnostics)

## Requirements and installation

The supported cartridge is the **EFA-Linker Simple 512**, with **512 Mbit (64 MiB) of flash** for games and **512 KiB of SRAM** for saves. USB setup and transfers were tested on Fedora, and the included menu was tested on a physical GBA. The Windows package and its bundled helper passed smoke tests in Wine. WinUSB installation and transfers on Windows still need testing with a physical cartridge.

<img src="docs/images/efa-linker-simple-512.jpg" width="360" alt="Translucent purple EFA-Linker Simple cartridge with a 512 Mb label for the GBA and GBA SP">

The [release assets](https://github.com/joaobdm/efa-linker-manager/releases/latest) include an x86-64 Linux AppImage, an x86-64 Windows portable executable, the Linux USB access rule, and a `SHA256SUMS` file for verifying downloads. Both packages include the project firmware and menu.

### Linux AppImage

1. Download the `.AppImage`, make it executable with `chmod +x EFA-Linker-Manager-*-linux-x86_64.AppImage`, and open it from your desktop session. If FUSE is unavailable, run the AppImage with `--appimage-extract-and-run`.
2. Connect the cartridge and click **Connect**. If the app offers **Set up USB**, approve the system's administrator prompt. The app installs the udev rule, applies it to matching USB devices, and retries the connection.

If the desktop has no polkit authentication agent, or you are using v0.1.0, download `70-efa-linker.rules` and install it from a terminal with the commands below. Reconnect the cartridge afterward.

```sh
sudo install -m 0644 70-efa-linker.rules /etc/udev/rules.d/70-efa-linker.rules
sudo udevadm control --reload-rules
```

### Windows portable executable

1. Download the Windows `.exe` and put it in a writable folder. Start it directly. The app keeps its language setting and automatic backups in `EFA Linker Manager Data` beside the executable.
2. Connect the cartridge and click **Connect**. If the app offers **Set up USB**, approve the Windows administrator prompt. The bundled helper configures WinUSB for startup (`04b4:6473`) and for the running firmware (`0548:1007`). The app retries the connection when setup finishes.

For v0.1.0 and when running directly from source, use Zadig to install **WinUSB** for `04b4:6473`. Click **Connect** to load the firmware, keep the cable connected, and set up WinUSB for the new ID `0548:1007`. Then click **Connect** again. [Zadig](https://zadig.akeo.ie/) · [libusb on Windows](https://github.com/libusb/libusb/wiki/Windows)

### First connection

Take the cartridge out of the GBA, plug it into the computer, and click **Connect**. If several compatible cartridges are detected, choose one by its USB port. The manager loads the included firmware into the Cypress chip's RAM when needed, then reads the game list. The LED is **green** while idle and **red** during game, save, or menu reads and writes.

## Desktop interface

![EFA Linker Manager showing the cartridge's game list, the selected game's save controls, and the storage bar](docs/images/efa-linker-manager.png)

### Top bar and status

| Control | What it does |
| --- | --- |
| **Connect** | Finds the USB cartridge and loads its game list. Once connected, use **Reconnect cartridge** in **Advanced** to search again. |
| **Cartridge connected** / **Read-only mode** | Shows whether you are managing a physical cartridge or browsing a local image or demo. |
| **🇺🇸 English / 🇧🇷 Português** | Switches the app language. English is the default, and the app remembers your choice. |
| Status and progress bar | Shows the current or most recent action. While a task is running, transfer controls are disabled. Wait for the result before unplugging the cartridge. |
| Storage bar | In the lower right, shows the used space, total flash capacity, and percentage used on the connected cartridge. This includes the space reserved for the GBA menu. |

### Games tab

The left side shows the games in cartridge order. Selecting a game opens its **Game save** panel on the right. Uploads and removals require a writable USB connection and a readable menu.

| Control | What it does |
| --- | --- |
| **Upload game…** | Sends a `.gba` file or a ZIP containing one `.gba`. The game is appended to the list. You can also drag the file onto the **Games** tab. |
| **Download game…** | Copies the selected game to your computer as a `.gba` file. Also works with a local flash image. |
| **Rename game…** | Changes the display name in the desktop app and on compatible GBA menus. The game and its save stay in place. Future game and save downloads suggest the new name. |
| **Remove game…** | Removes the selected game and its save after confirmation. The app backs up the affected data and keeps the remaining games and saves in order. Future uploads can reuse the freed space. |

Game names can use up to 31 characters with letters, numbers, spaces, hyphens, and periods. The app removes accents and uses uppercase for the GBA menu.

### Game save panel

The panel follows the selected game. A game with no allocated save space shows **This game has no save.** When you open a local flash image, attach its matching SRAM backup to enable save downloads.

| Control | What it does |
| --- | --- |
| **Download save…** | Copies only this game's saved progress to a `.sav` file. |
| **Upload save…** | Replaces the selected game's save with a `.sav` or `.srm` file after confirmation. You can also drag the save onto the **Games** tab while that game is selected. |
| **Remove save…** | Clears the selected game's saved progress after confirmation. The game remains installed. |

### Advanced tab

| Control | What it does |
| --- | --- |
| **Open flash image…** | Opens a local `.bin` or `.img` in read-only mode. If the image includes a readable menu and the listed games, you can download those games. |
| **Attach SRAM backup…** | Pairs the open flash image with its matching **512 KiB** SRAM backup (`.bin` or `.sav`) so you can download individual saves. |
| **Refresh list** | Reads the game list again from the active cartridge or image. |
| **Back up all saves…** | Saves all 512 KiB of SRAM to one `.bin` file. The app compares two readings and reports the file's SHA-256 hash in the log. |
| **Open backup folder** | Opens the folder where the app stores automatic backups for writes, recovery, and resets. |
| **Reconnect cartridge** | Searches for the cartridge again and reloads its game list. Use it after reconnecting the USB cable while the app still shows a cartridge. |
| **Set up USB…** | Opens the same one-time USB setup manually when available. The setup requests administrator approval and retries the connection. |
| **Install GBA menu…** | Installs or updates the project's on-console menu. The app checks the cartridge layout and keeps the current games and saves. |
| **Fix names on GBA** | Fills blank names in supported menus using the titles in the game's ROM headers. Existing names are kept. |
| **Restore GBA menu from backup…** | Uses a compatible backup menu and rebuilds its list from the games currently on the cartridge. |
| **Erase all and reinstall menu…** | Makes a full, verified backup, then erases every game and save and installs an empty menu. |
| Selection details | Shows the selected game's code, ROM size and flash offset, and save size and SRAM offset. |
| **Activity log** | Shows the latest stages, backup paths, verification results, and detailed errors. |

## Transfers and saves

To move a save from an emulator such as mGBA, upload the game first, select it, and use **Upload save…** with the save for that same game and version. To move a save back to the emulator, use **Download save…** from the same panel.

- **Games** can be up to 32 MiB each. The cart can hold up to 64 entries, subject to available flash and SRAM. The manager accepts ROMs with no detected save type, SRAM, or recognizable EEPROM. It rejects ROMs with a detected Flash save type.
- **Saves** normally need to match the size allocated to the selected game. The manager also accepts 512-byte saves for EEPROM entries and trims oversized files when the trailing bytes are uniform `00` or `FF` padding and the file fits within the SRAM capacity.
- **Free space** is reclaimed automatically on upload. If old data occupies sectors needed by a new game, the app backs up those sectors before reusing them and preserves adjacent game data.

## GBA menu and recovery

### Install and use the menu

The USB firmware and the GBA menu have separate roles. The USB firmware runs in Cypress RAM and is loaded again after the cartridge loses USB power. The GBA menu resides in flash and stays installed when you move the cartridge to the console. Both are built from the [firmware source directory](firmware/).

1. Connect to the cartridge and choose **Advanced** → **Install GBA menu…** to install or update the menu.
2. Confirm and wait for the completion message. The app backs up the affected flash sector and SRAM, then checks the written menu, neighboring flash data, and saves. It preserves names from supported menus.
3. Disconnect USB and power on the GBA with the cartridge inserted. Use **↑ / ↓** to move through the list, which scrolls after ten visible rows. Press **A** or **START** to launch the selected game. The menu can display and launch games in either half of the cartridge's flash.

On a blank cartridge, the first game upload can initialize the menu using the GBA boot header from that game. Uploading and removing games updates the name table on supported menus.

### Recover a menu or start over

If game names are blank on the GBA but the desktop list is intact, start with **Fix names on GBA**. If the GBA list from an earlier version of the project menu omits games stored in the second half of the flash, use **Install GBA menu…** to update it.

Menu recovery and reset are available when the USB connection works even if the game list cannot be opened. **Restore GBA menu from backup…** restores the boot menu from a supported menu or flash backup and checks the current game entries before writing. If those entries are damaged too, it stops before writing.

Use **Erase all and reinstall menu…** when you want an empty cartridge. The reset can take several minutes and creates a full backup before it starts erasing. The backup contains `flash.bin`, `efa-sram.bin`, and `SHA256SUMS`. A menu recovery backup contains the affected flash sector and full SRAM. Both kinds of backups are synced to disk and read back to verify their hashes.

To get files from a full backup with a readable menu, open its `flash.bin` with **Open flash image…**, attach the matching `efa-sram.bin`, and download the games and saves you want. This lets you restore individual files to the cartridge later.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The app cannot find the cartridge. | Check the [Linux](#linux-appimage) or [Windows](#windows-portable-executable) setup. Reconnect the cable, try a USB port directly on the computer, and search again. |
| The game list opens, but sending and removing files are disabled. | Check the source in the top bar. Local images and demo data open in read-only mode. On a USB cartridge, a damaged menu can also disable these controls. |
| The save panel shows that the game has no save. | Check the ROM's save type and whether it has an allocated save slot. With an image and a valid save slot, attach the matching SRAM backup in **Advanced**. |
| A transfer stopped after a disconnect or power loss. | Reconnect the cartridge, refresh the list, and check **Activity log** and **Open backup folder**. An interrupted write can leave an incomplete game, save, or menu. The app verifies writes and attempts rollback for some operations when the device is still reachable. Use the saved backups if recovery is needed. |

## Development and diagnostics

The Python code separates the desktop interface, USB communication, game and save management, and recovery. The firmware directory has the source and compiled images for the Cypress FX1 and the GBA menu. [Desktop UI](efa_manager.py) · [USB transport](efa_usb.py) · [Games and saves](efa_library.py) · [Recovery](efa_recovery.py) · [Firmware](firmware/)

### Run from source

Use Python 3.10 or later and libusb 1.0 for USB access. The desktop app uses PySide6. On Windows, place the architecture-matched `libusb-1.0.dll` next to `efa_manager.py`. [libusb downloads](https://github.com/libusb/libusb/releases)

```sh
python -m pip install -r requirements.txt
python efa_manager.py
```

| Launch option | What it does |
| --- | --- |
| `--usb` | Searches for the cartridge at startup. |
| `--demo` | Opens the interface with generated sample data for trying the layout and export controls. |
| `--image efa-flash.bin` | Opens a local flash image at startup. The image must be a multiple of 32 KiB and at most 64 MiB. |
| `--sram efa-sram.bin` | Attaches an SRAM backup at startup when used with `--image`. |
| `--firmware` | Accepts the original EFA Simple 1.0 ZIP or `efasinit.sys` as a USB firmware override for diagnostics. |
| `--boot-menu` | Accepts the original `EFABoot.bin` or EFA Simple 1.0 ZIP as the menu source for reset. |

### Linux diagnostic CLI

The CLI uses Linux usbfs and the same included USB firmware. Use the port printed by `probe` or `verify` in place of the example port below. For the standalone SRAM backup command, reconnect the cable before running `sram`.

```sh
python3 efa.py probe
sudo python3 efa.py verify
sudo python3 efa.py list --port 5-4
sudo python3 efa.py export --port 5-4 ROMs
sudo python3 efa.py dump --port 5-4 efa-flash.bin
sudo python3 efa.py sram efa-sram.bin
```

Run `python3 efa.py --help` to list commands. Put `--language pt-BR` before the subcommand for Portuguese output. The `test-write` subcommand is for the original hardware lab experiment.

### Protocol and builds

- The loader writes the included FX1 image to Cypress RAM and verifies it before releasing the processor. The project firmware reports USB revision `0102`, arms EP1 IN when a response is ready, limits USB reads to 16 KiB, and acknowledges completed writes. [EZ-USB technical reference](https://www.keil.com/dd/docs/datashts/cypress/fx2_trm.pdf#page=145)
- The app reconstructs each logical 32 KiB ROM block from four 8 KiB regions, checks the Intel flash ID `0089:8816`, and verifies programmed blocks by reading them back. [Intel StrataFlash datasheet](https://datasheet.octopart.com/GE28F256L30B85-Intel-datasheet-180113508.pdf#page=74)
- The menu name table starts at `0x7800` and holds 64 entries of 32 bytes each. The included GBA menu maps the correct ROM page before reading each game's header, including games in the second 32 MiB of flash.

To rebuild the firmware and menu, run `make -B -C firmware` with SDCC, Clang, LLD, and llvm-objcopy installed. On Fedora, pass `SDCC=sdcc-sdcc`. The runnable images are already included in the repository.

Run `python -m unittest discover -s tests` for automated tests, including transfers and recovery on an in-memory cartridge. To build release packages on Ubuntu 22.04 or Windows x64, install the system dependencies listed in the workflow and run the commands below with Python 3.12. The Windows build uses 7-Zip and MSBuild with the Visual Studio 2022 C++ tools. [Packaging workflow](.github/workflows/package.yml)

```sh
python -m pip install -r packaging/requirements.txt
python packaging/build.py v0.1.1
```

Versioned artifacts appear in `dist/release/`. Git ignores local legacy packages, ROMs, saves, and dumps.

## License

The project code uses the MIT license. Releases include notices for bundled components. [MIT license](LICENSE) · [Third-party notices](packaging/THIRD_PARTY.md)

The flag icons are in the public domain. [Flagpedia](https://flagpedia.net/download/icons)
