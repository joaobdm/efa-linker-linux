#!/usr/bin/env python3
"""Desktop manager for EFA-Linker Simple cartridges and backups."""

import argparse
from pathlib import Path
import sys

from PySide6.QtCore import QLibraryInfo, QLocale, QSettings, QSize, QStandardPaths, QThread, QTranslator, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget,
)

from efa import BOOT_ID, ROM_CAPACITY, SRAM_CAPACITY
from efa_i18n import LANGUAGES, set_language, tr
from efa_library import (
    BOOT_MENU_SIZE, MAX_GAME_NAME_LENGTH, Demo, Image, InvalidTransfer, dump_rom, dump_save, dump_sram,
    file_name, import_rom, list_roms, remove_rom, remove_save, rename_rom, repair_menu_names, restore_save,
)
from efa_recovery import recover_menu, reset_cartridge
from efa_usb import Cartridge, MANAGER_IDS, UsbError, discover, initialize
import efa_usb_setup

ASSETS = Path(__file__).with_name("assets")
FLAGS = ASSETS / "flags"
FILE_DIALOG_OPTIONS = QFileDialog.Option.DontUseNativeDialog


STYLE = """
QWidget { background: #151a21; color: #ecf2f8; font-size: 14px; }
QLabel#title { font-size: 27px; font-weight: 700; }
QLabel#muted, QLabel#status { color: #a9b8c9; }
QLabel#panelTitle { font-size: 18px; font-weight: 700; }
QLabel#gameTitle { color: #b8c5d4; font-weight: 600; }
QFrame#savePanel { background: #1c2530; border: 1px solid #344357; border-radius: 9px; }
QFrame#savePanel QLabel { background: transparent; }
QPushButton { padding: 8px 13px; border: 1px solid #415063; border-radius: 6px;
              color: #f0f5fa; background: #25303e; }
QPushButton:hover { background: #34445a; }
QPushButton:pressed { background: #394b61; }
QPushButton:focus { border-color: #82e8c3; }
QPushButton:disabled { background: #1b232d; color: #8392a5; border-color: #2c3847; }
QPushButton#primary { background: #84e4c2; color: #10261f; border-color: #84e4c2; font-weight: 700; }
QPushButton#primary:hover { background: #a3f4d7; }
QPushButton#primary:disabled { background: #263934; color: #90a6a0; border-color: #344942; }
QPushButton#remove { color: #f5b5ad; }
QPushButton#remove:disabled { color: #8392a5; }
QComboBox#language { padding: 5px 8px; border: 1px solid #415063; border-radius: 6px;
                     background: #25303e; color: #f0f5fa; min-width: 116px; }
QComboBox#language:focus { border-color: #82e8c3; }
QListWidget, QPlainTextEdit, QLabel#empty { border: 1px solid #344357; border-radius: 8px;
                                          background: #1b2530; }
QListWidget::item { padding: 11px 13px; border-bottom: 1px solid #2a3645; }
QListWidget::item:hover { background: #263647; }
QListWidget::item:selected { background: #294a49; color: #f7fffb; }
QListWidget::item:focus { outline: none; }
QLabel#empty { color: #a9b8c9; }
QTabWidget::pane { border: 0; border-top: 1px solid #344357; }
QTabBar::tab { color: #a9b8c9; padding: 9px 16px; background: #151a21;
              border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #edf8f4; border-bottom-color: #84e4c2; }
QTabBar::tab:focus { color: #84e4c2; }
QProgressBar { border: 1px solid #415063; border-radius: 4px; background: #202a35; }
QProgressBar::chunk { background: #84e4c2; border-radius: 3px; }
"""


def read_menu(source):
    with source.open() as reader:
        return list_roms(reader)


def portable_directory():
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "EFA Linker Manager Data"
    return None


def app_settings():
    if directory := portable_directory():
        return QSettings(str(directory / "settings.ini"), QSettings.Format.IniFormat)
    return QSettings("EFA Linker", "EFA Linker Manager")


class Task(QThread):
    progress = Signal(str, int)

    def __init__(self, action, parent):
        super().__init__(parent)
        self.action = action
        self.result = None
        self.error = None
        self.last_progress = None

    def report(self, message, value=-1):
        update = message, value
        if update != self.last_progress:
            self.last_progress = update
            self.progress.emit(*update)

    def run(self):
        try:
            self.result = self.action(self.report)
        except Exception as error:
            self.error = error


class Manager(QMainWindow):
    def __init__(self, firmware=None, boot_menu=None):
        super().__init__()
        self.setWindowTitle("EFA Linker Manager")
        self.resize(880, 560)
        self.setMinimumSize(690, 420)
        self.setAcceptDrops(True)
        self.firmware = firmware
        self.boot_menu = boot_menu
        self.source = None
        self.entries = []
        self.menu_readable = False
        self.job = None
        self.last_stage = None
        self.status_message = ""
        self.translatable_widgets = []
        self.language_settings = app_settings()
        self.qt_translator = QTranslator(self)
        language = self.language_settings.value("language", "en", type=str)
        if language not in LANGUAGES:
            language = "en"
        self.apply_language(language)
        self.destination = Path.home()
        directory = portable_directory() or Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation,
        ))
        self.backups = directory / "Backups"

        window = QWidget()
        self.setCentralWidget(window)
        layout = QVBoxLayout(window)
        layout.setContentsMargins(24, 20, 24, 17)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.addWidget(self.label("EFA Linker", "title"))
        header.addStretch()
        self.connection = self.label("", "muted")
        header.addWidget(self.connection)
        self.connect_usb = self.button("Connect", self.pick_usb)
        header.addWidget(self.connect_usb)
        self.language_picker = QComboBox()
        self.language_picker.setObjectName("language")
        self.language_picker.setIconSize(QSize(20, 15))
        self.language_picker.addItem(QIcon(str(FLAGS / "us.png")), "English", "en")
        self.language_picker.addItem(QIcon(str(FLAGS / "br.png")), "Português", "pt-BR")
        self.language_picker.setCurrentIndex(self.language_picker.findData(language))
        self.language_picker.currentIndexChanged.connect(self.change_language)
        header.addWidget(self.language_picker)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.games_page(), tr("Games"))
        self.tabs.addTab(self.advanced_page(), tr("Advanced"))
        layout.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        transfer = QVBoxLayout()
        transfer.setSpacing(4)
        self.status = self.label("", "status")
        self.status.setWordWrap(True)
        transfer.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(140, 9)
        self.progress.hide()
        transfer.addWidget(self.progress)
        footer.addLayout(transfer, 1)

        self.storage = QWidget()
        self.storage.setMinimumWidth(220)
        storage_layout = QVBoxLayout(self.storage)
        storage_layout.setContentsMargins(0, 0, 0, 0)
        storage_layout.setSpacing(4)
        self.storage_label = self.label("", "muted")
        self.storage_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        storage_layout.addWidget(self.storage_label)
        self.storage_bar = QProgressBar()
        self.storage_bar.setRange(0, ROM_CAPACITY)
        self.storage_bar.setTextVisible(False)
        self.storage_bar.setFixedHeight(9)
        storage_layout.addWidget(self.storage_bar)
        footer.addWidget(self.storage)
        layout.addLayout(footer)
        self.retranslate()

    def apply_language(self, language):
        set_language(language)
        app = QApplication.instance()
        app.removeTranslator(self.qt_translator)
        if language == "pt-BR":
            directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
            if self.qt_translator.load("qtbase_pt_BR", directory):
                app.installTranslator(self.qt_translator)

    def change_language(self, index):
        language = self.language_picker.itemData(index)
        if language in LANGUAGES:
            self.apply_language(language)
            self.language_settings.setValue("language", language)
            self.language_settings.sync()
            self.retranslate()

    def retranslate(self):
        for setter, message in self.translatable_widgets:
            setter(tr(message))
        self.tabs.setTabText(0, tr("Games"))
        self.tabs.setTabText(1, tr("Advanced"))
        self.language_picker.setAccessibleName(tr("Application language"))
        self.language_picker.setToolTip(tr("Application language"))
        self.game_list.setAccessibleName(tr("Games on the cartridge"))
        self.log.setAccessibleName(tr("Activity log"))
        for row, entry in enumerate(self.entries):
            if not entry.display_title:
                self.game_list.item(row).setText(tr("Untitled game"))
        self.status.setText(tr(self.status_message))
        self.update_storage()
        self.enable_actions()

    def update_storage(self):
        available = isinstance(self.source, Cartridge) and self.menu_readable
        self.storage.setVisible(available)
        if not available:
            return

        used = max((entry.offset + entry.size for entry in self.entries), default=BOOT_MENU_SIZE)
        locale = QLocale(self.language_picker.currentData())
        mib = 1024**2
        usage = tr("{0} of {1} MiB used · {2}%",
                   locale.toString(used / mib, "f", 2),
                   locale.toString(ROM_CAPACITY // mib),
                   locale.toString(100 * used / ROM_CAPACITY, "f", 2))
        self.storage_label.setText(usage)
        self.storage_bar.setValue(used)
        self.storage_bar.setAccessibleName(tr("Cartridge storage"))
        self.storage_bar.setAccessibleDescription(usage)
        self.storage.setToolTip(tr("Includes space reserved for the GBA menu."))

    def games_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(12)

        actions = QHBoxLayout()
        self.add_rom = self.button("Upload game…", self.pick_rom_import, primary=True)
        self.save_rom = self.button("Download game…", self.export_rom)
        self.rename_game = self.button("Rename game…", self.request_rom_rename)
        self.delete_rom = self.button("Remove game…", self.request_rom_removal, danger=True)
        for action in (self.add_rom, self.save_rom, self.rename_game, self.delete_rom):
            actions.addWidget(action)
        actions.addStretch()
        layout.addLayout(actions)

        content = QHBoxLayout()
        content.setSpacing(12)
        self.game_list = QListWidget()
        self.game_list.setUniformItemSizes(True)
        self.game_list.itemSelectionChanged.connect(self.enable_actions)
        self.empty_games = self.label("", "empty")
        self.empty_games.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_games.setWordWrap(True)
        self.game_stack = QStackedWidget()
        self.game_stack.addWidget(self.game_list)
        self.game_stack.addWidget(self.empty_games)
        content.addWidget(self.game_stack, 1)

        self.save_panel = QFrame()
        self.save_panel.setObjectName("savePanel")
        self.save_panel.setMinimumWidth(218)
        self.save_panel.setMaximumWidth(262)
        save_layout = QVBoxLayout(self.save_panel)
        save_layout.setContentsMargins(15, 15, 15, 15)
        save_layout.setSpacing(10)
        save_layout.addWidget(self.label("Game save", "panelTitle"))
        self.save_title = self.label("", "gameTitle")
        self.save_title.setWordWrap(True)
        save_layout.addWidget(self.save_title)
        self.save_hint = self.label("", "muted")
        self.save_hint.setWordWrap(True)
        save_layout.addWidget(self.save_hint)
        self.save_game = self.button("Download save…", self.export_save)
        self.add_save = self.button("Upload save…", self.pick_save_import)
        self.delete_save = self.button("Remove save…", self.request_save_removal, danger=True)
        for action in (self.save_game, self.add_save, self.delete_save):
            save_layout.addWidget(action)
        save_layout.addStretch()
        content.addWidget(self.save_panel)
        layout.addLayout(content, 1)
        return page

    def advanced_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(10)
        self.source_label = self.label("", "muted")
        self.source_label.setWordWrap(True)
        layout.addWidget(self.source_label)

        files = QHBoxLayout()
        self.open_image = self.button("Open flash image…", self.pick_image)
        self.link_sram = self.button("Attach SRAM backup…", self.pick_sram)
        self.refresh = self.button("Refresh list", self.reload)
        for action in (self.open_image, self.link_sram, self.refresh):
            files.addWidget(action)
        files.addStretch()
        layout.addLayout(files)

        backups = QHBoxLayout()
        self.save_sram = self.button("Back up all saves…", self.export_sram)
        self.open_backups = self.button("Open backup folder", self.show_backup_folder)
        self.reconnect_usb = self.button("Reconnect cartridge", self.pick_usb)
        self.configure_usb = self.button("Set up USB…", self.setup_usb)
        backups.addWidget(self.save_sram)
        backups.addWidget(self.open_backups)
        backups.addWidget(self.reconnect_usb)
        backups.addWidget(self.configure_usb)
        backups.addStretch()
        layout.addLayout(backups)
        menu_actions = QHBoxLayout()
        self.install_menu = self.button("Install GBA menu…", self.install_cartridge_menu)
        self.repair_names = self.button("Fix names on GBA", self.fix_menu_names)
        menu_actions.addWidget(self.install_menu)
        menu_actions.addWidget(self.repair_names)
        menu_actions.addStretch()
        layout.addLayout(menu_actions)
        recovery = QHBoxLayout()
        self.recover_menu = self.button("Restore GBA menu from backup…", self.recover_cartridge_menu)
        self.reset_cartridge = self.button("Erase all and reinstall menu…",
                                           self.request_cartridge_reset, danger=True)
        recovery.addWidget(self.recover_menu)
        recovery.addWidget(self.reset_cartridge)
        recovery.addStretch()
        layout.addLayout(recovery)
        self.selection_info = self.label("", "muted")
        self.selection_info.setWordWrap(True)
        layout.addWidget(self.selection_info)
        layout.addWidget(self.label("Activity log", "panelTitle"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(250)
        layout.addWidget(self.log, 1)
        return page

    def label(self, text, name):
        widget = QLabel()
        widget.setObjectName(name)
        widget.setTextFormat(Qt.TextFormat.PlainText)
        if text:
            self.translatable_widgets.append((widget.setText, text))
        return widget

    def button(self, text, action, *, primary=False, danger=False):
        widget = QPushButton()
        self.translatable_widgets.append((widget.setText, text))
        widget.clicked.connect(action)
        if primary:
            widget.setObjectName("primary")
        elif danger:
            widget.setObjectName("remove")
        return widget

    def selected(self):
        indexes = self.game_list.selectedIndexes()
        return self.entries[indexes[0].row()] if indexes else None

    def enable_actions(self):
        idle = self.job is None
        entry = self.selected()
        cartridge = isinstance(self.source, Cartridge)
        has_sram = self.source is not None and self.source.has_sram
        can_recover = idle and cartridge
        can_write = can_recover and self.menu_readable
        has_save = entry is not None and entry.save_size > 0

        self.connection.setText(tr("Cartridge connected") if cartridge else tr("Read-only mode") if self.source else "")
        self.language_picker.setEnabled(idle)
        self.connect_usb.setVisible(not cartridge)
        self.connect_usb.setEnabled(idle)
        self.reconnect_usb.setEnabled(idle and cartridge)
        self.configure_usb.setVisible(efa_usb_setup.available())
        self.configure_usb.setEnabled(idle)
        self.open_image.setEnabled(idle)
        self.link_sram.setEnabled(idle and isinstance(self.source, Image))
        self.refresh.setEnabled(idle and self.source is not None)
        self.save_sram.setEnabled(idle and has_sram)
        self.repair_names.setEnabled(can_write)
        self.install_menu.setEnabled(can_recover)
        self.recover_menu.setEnabled(can_recover)
        self.reset_cartridge.setEnabled(can_recover)
        self.game_list.setEnabled(idle)
        self.game_stack.setCurrentWidget(self.game_list if self.entries else self.empty_games)
        if not self.source:
            self.empty_games.setText(tr("Connect the cartridge to see its games."))
        elif cartridge and not self.menu_readable:
            self.empty_games.setText(tr("Menu unavailable. Recovery options are in Advanced."))
        else:
            self.empty_games.setText(tr("No games on the cartridge." if cartridge else "No games in this image."))

        self.add_rom.setEnabled(can_write)
        self.save_rom.setEnabled(idle and entry is not None)
        self.rename_game.setEnabled(can_write and entry is not None)
        self.delete_rom.setEnabled(can_write and entry is not None)
        self.save_panel.setVisible(entry is not None)
        self.save_title.setText((entry.display_title or tr("Untitled game")) if entry else "")
        self.save_hint.setVisible(entry is not None and (not has_save or not has_sram))
        self.save_hint.setText(tr("This game has no save." if not has_save else "Attach a backup in Advanced."))
        for action in (self.save_game, self.add_save, self.delete_save):
            action.setVisible(has_save)
        self.save_game.setEnabled(idle and has_sram and has_save)
        self.add_save.setEnabled(can_write and has_save)
        self.delete_save.setEnabled(can_write and has_save)
        self.source_label.setText(self.source.label if self.source else tr("No cartridge or image is open."))
        if entry:
            self.selection_info.setText(tr(
                "{0} · ROM {1:,} bytes at 0x{2:08x} · SRAM {3:,} bytes at 0x{4:05x}",
                entry.code or tr("No code"), entry.size, entry.offset, entry.save_size, entry.save_offset,
            ))
        self.selection_info.setVisible(entry is not None)

    def completed(self, message, *details):
        self.set_status(message)
        self.log.appendPlainText(tr(message))
        for detail in details:
            if detail:
                self.log.appendPlainText(str(detail))

    def task_progress(self, message, value):
        if message != self.last_stage:
            self.log.appendPlainText(message)
            self.last_stage = message
        self.progress.setRange(0, 0 if value < 0 else 100)
        if value >= 0:
            self.progress.setValue(value)

    def set_status(self, message):
        self.status_message = message
        self.status.setText(tr(message))

    def run_task(self, message, action, on_success, *,
                 error_message="Could not complete the operation. See Advanced for details.", offer_setup=False):
        task = Task(action, self)
        self.job = task
        self.last_stage = tr(message)
        self.set_status(message)
        self.log.appendPlainText(self.last_stage)
        self.progress.setRange(0, 0)
        self.progress.show()
        task.progress.connect(self.task_progress)
        task.finished.connect(lambda: self.finish(task, on_success, error_message, offer_setup))
        self.enable_actions()
        task.start()

    def finish(self, task, on_success, error_message, offer_setup):
        self.job = None
        self.progress.hide()
        self.enable_actions()
        if task.error is None:
            on_success(task.result)
        else:
            self.log.appendPlainText(f"{type(task.error).__name__}: {task.error}")
            message = error_message
            if offer_setup and efa_usb_setup.can_install(task.error):
                self.setup_usb()
                task.deleteLater()
                return
            if isinstance(task.error, InvalidTransfer):
                message = str(task.error)
            elif isinstance(task.error, FileExistsError):
                message = "A file with this name already exists. Choose a different name."
            elif isinstance(task.error, FileNotFoundError):
                message = "The selected file or folder is no longer available."
            elif isinstance(task.error, UsbError) and task.error.code == -4:
                message = "The cartridge disconnected. Reconnect it and try again."
                if isinstance(self.source, Cartridge):
                    self.set_source(None, [])
            self.set_status(message)
            if isinstance(task.error, InvalidTransfer):
                self.status_message = "Operation interrupted. See Advanced for details."
            self.notice(message)
        task.deleteLater()

    def notice(self, message):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(tr("Operation interrupted"))
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(tr(message))
        dialog.addButton(tr("Close"), QMessageBox.ButtonRole.AcceptRole)
        dialog.exec()

    def confirm(self, title, message, action):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(tr(title))
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(tr(message))
        accept = dialog.addButton(tr(action), QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        return dialog.clickedButton() is accept

    def set_source(self, source, entries, *, menu_readable=True):
        self.source = source
        self.entries = entries
        self.menu_readable = source is not None and menu_readable
        self.game_list.blockSignals(True)
        self.game_list.clear()
        self.game_list.addItems([entry.display_title or tr("Untitled game") for entry in entries])
        self.game_list.blockSignals(False)
        self.update_storage()
        self.enable_actions()

    def show_source(self, source, entries):
        self.set_source(source, entries)
        self.completed("Cartridge ready." if isinstance(source, Cartridge) else "Game list opened.", source.label)

    def load(self, source, *, offer_setup=False):
        if isinstance(source, Cartridge):
            self.set_source(source, [], menu_readable=False)
        self.run_task("Loading games…", lambda report: read_menu(source),
                      lambda entries: self.show_source(source, entries),
                      error_message="Could not read the menu. See Advanced for recovery options."
                      if isinstance(source, Cartridge) else "Could not open the game list.", offer_setup=offer_setup)

    def reload(self):
        if self.source:
            self.load(self.source)

    def open_file(self, title, file_filter, folder=None):
        path, _ = QFileDialog.getOpenFileName(self, tr(title), str(folder or self.destination),
                                              tr(file_filter), options=FILE_DIALOG_OPTIONS)
        return path

    def pick_image(self):
        path = self.open_file("Open flash image", "Flash images (*.bin *.img);;All files (*)")
        if path:
            self.load(Image(Path(path)))

    def pick_sram(self):
        path = self.open_file("Attach SRAM backup", "SRAM images (*.bin *.sav);;All files (*)")
        if path:
            sram = Path(path)
            try:
                if sram.stat().st_size != SRAM_CAPACITY:
                    raise ValueError(tr("Select a full 512 KiB SRAM backup."))
            except (OSError, ValueError) as error:
                self.notice(str(error))
                return
            self.load(Image(self.source.path, sram))

    def pick_usb(self):
        self.find_usb(offer_setup=True)

    def find_usb(self, *, offer_setup):
        self.run_task("Looking for the cartridge…", lambda report: discover(),
                      lambda devices: self.choose_usb(devices, offer_setup),
                      error_message="Could not search for the cartridge. See Advanced for details.")

    def choose_usb(self, devices, offer_setup):
        if not devices:
            if isinstance(self.source, Cartridge):
                self.set_source(None, [])
            if offer_setup and efa_usb_setup.available() and efa_usb_setup.windows_cartridge_present():
                self.setup_usb()
                return
            self.completed("No cartridge found.")
            return
        if len(devices) == 1:
            device = devices[0]
        else:
            options = [tr("EFA Linker · port {0}", device.port_name) for device in devices]
            choice, accepted = QInputDialog.getItem(self, tr("Cartridges found"), tr("Cartridge"), options, 0, False)
            if not accepted:
                self.completed("Connection canceled.")
                return
            device = devices[options.index(choice)]
        if device.identity in MANAGER_IDS:
            self.load(Cartridge(device), offer_setup=offer_setup)
        elif device.identity == BOOT_ID:
            self.run_task("Connecting the cartridge…",
                          lambda report: Cartridge(initialize(device, self.firmware)),
                          lambda source: self.load(source, offer_setup=offer_setup),
                          error_message="Could not connect to the cartridge. See Advanced for details.",
                          offer_setup=offer_setup)
        else:
            self.completed("Disconnect and reconnect the cartridge to continue.")

    def setup_usb(self):
        if self.job is not None or not efa_usb_setup.available():
            return
        message = ("Allow the app to configure USB access for the EFA-Linker on this computer? "
                   "Your operating system will ask for administrator approval.")
        if not self.confirm("Set up USB", message, "Set up USB"):
            self.completed("USB setup canceled.")
            return

        def done(installed):
            if installed:
                self.completed("USB setup complete.")
                self.find_usb(offer_setup=False)
            else:
                self.completed("USB setup canceled.")

        self.run_task("Setting up USB…", lambda report: efa_usb_setup.install(), done,
                      error_message="Could not set up USB. See Advanced for details.")

    def target(self, title, name, file_filter):
        path, _ = QFileDialog.getSaveFileName(
            self, tr(title), str(self.destination / name), tr(file_filter),
            options=FILE_DIALOG_OPTIONS | QFileDialog.Option.DontConfirmOverwrite,
        )
        if path:
            output = Path(path)
            self.destination = output.parent
            return output
        return None

    def export_rom(self):
        source, entry = self.source, self.selected()
        if entry and (target := self.target("Download game", file_name(entry, "gba"), "GBA game (*.gba)")):
            self.run_task("Downloading game…", lambda report: dump_rom(source, entry, target, report),
                          lambda path: self.completed("Game downloaded.", path))

    def export_save(self):
        source, entry = self.source, self.selected()
        if entry and (target := self.target("Download save", file_name(entry, "sav"), "GBA save (*.sav)")):
            self.run_task("Downloading save…", lambda report: dump_save(source, entry, target, report),
                          lambda path: self.completed("Save downloaded.", path))

    def export_sram(self):
        source = self.source
        if target := self.target("Back up all saves", "efa-sram.bin", "SRAM image (*.bin)"):
            self.run_task("Saving backup…", lambda report: dump_sram(source, target, report),
                          lambda result: self.completed("Backup saved.", result[0], f"SHA-256 {result[1]}"))

    def show_backup_folder(self):
        self.backups.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.backups)))

    def fix_menu_names(self):
        source = self.source
        self.run_task("Fixing game names on GBA…",
                      lambda report: repair_menu_names(source, self.backups, report),
                      lambda backup: self.completed("GBA names updated." if backup
                                                    else "The game names are already up to date.", backup))

    def install_cartridge_menu(self):
        source = self.source
        if not isinstance(source, Cartridge) or self.job is not None:
            return
        message = ("Install the project's menu on the cartridge? Your games and saves will be kept. "
                   "The app will verify a backup of the current menu and saves before writing.")
        if self.confirm("Install GBA menu", message, "Install menu"):
            self.update_cartridge_menu(source, None)

    def recover_cartridge_menu(self):
        source = self.source
        if not isinstance(source, Cartridge) or self.job is not None:
            return
        path = self.open_file("Select a GBA menu backup",
                              "Cartridge backups (*.bin *.img);;All files (*)", self.backups)
        if not path or not self.confirm("Restore GBA menu", "Replace the menu and keep the current games and saves?",
                                        "Restore menu"):
            return
        self.update_cartridge_menu(source, Path(path))

    def update_cartridge_menu(self, source, backup_path):
        installing = backup_path is None

        def done(result):
            entries, backup = result
            self.set_source(source, entries)
            installed = "GBA menu installed." if installing else "Menu recovered."
            self.completed(installed if backup else "The menu already matches.", backup)

        self.set_source(source, [], menu_readable=False)
        progress = "Installing the GBA menu…" if installing else "Recovering the menu…"
        self.run_task(progress, lambda report: recover_menu(source, backup_path, self.backups, report), done,
                      error_message="Could not update the menu. See Advanced for details.")

    def request_cartridge_reset(self):
        source = self.source
        if not isinstance(source, Cartridge) or self.job is not None:
            return
        message = ("Erase every game and save on the cartridge and install an empty menu? "
                   "The app will verify a full backup before erasing. This may take several minutes.")
        if not self.confirm("Erase all and reinstall menu", message, "Erase all"):
            return

        def done(backup):
            self.set_source(source, [])
            self.completed("Cartridge reset. Empty menu installed.", backup)

        self.set_source(source, [], menu_readable=False)
        self.run_task("Resetting the cartridge…",
                      lambda report: reset_cartridge(source, self.boot_menu, self.backups, report), done,
                      error_message="Could not complete the reset. See Advanced for details.")

    def pick_rom_import(self):
        path = self.open_file("Upload game", "GBA games (*.gba *.zip)")
        if path:
            self.start_rom_import(Path(path))

    def pick_save_import(self):
        path = self.open_file("Upload save", "GBA saves (*.sav *.srm)")
        if path:
            self.start_save_import(Path(path))

    def start_rom_import(self, path):
        source = self.source
        if not isinstance(source, Cartridge) or self.job is not None or not self.menu_readable:
            return

        def done(result):
            entries, backup = result
            self.set_source(source, entries)
            self.completed("Game uploaded.", backup)

        self.run_task("Uploading game…",
                      lambda report: import_rom(source, path, self.backups, report, allow_erase=True),
                      done, error_message="Could not upload the game. See Advanced for details.")

    def start_save_import(self, path):
        entry, source = self.selected(), self.source
        if not isinstance(source, Cartridge) or self.job is not None or not entry or not entry.save_size:
            return
        if self.confirm("Upload save", tr("Replace the save for {0} with the selected file?", entry.display_title),
                        "Replace"):
            self.run_task("Uploading save…",
                          lambda report: restore_save(source, entry, path, self.backups, report),
                          lambda backup: self.completed("Save uploaded." if backup else "The save already matches.", backup))

    def request_save_removal(self):
        entry, source = self.selected(), self.source
        if not isinstance(source, Cartridge) or self.job is not None or not entry or not entry.save_size:
            return
        if self.confirm("Remove save", tr("Remove the saved progress for {0}?", entry.display_title), "Remove save"):
            self.run_task("Removing save…",
                          lambda report: remove_save(source, entry, self.backups, report),
                          lambda backup: self.completed("Save removed." if backup else "The save is already empty.", backup))

    def request_rom_rename(self):
        source, entry = self.source, self.selected()
        if not self.rename_game.isEnabled():
            return

        row = self.game_list.currentRow()
        name, accepted = QInputDialog.getText(
            self, tr("Rename game"),
            tr("Use up to {0} characters with letters, numbers, spaces, hyphens, or periods.", MAX_GAME_NAME_LENGTH),
            text=entry.display_title,
        )
        if not accepted or name == entry.display_title:
            return

        def done(result):
            entries, backup = result
            self.set_source(source, entries)
            self.game_list.setCurrentRow(row)
            self.completed("Game renamed." if backup else "The game name already matches.", backup)

        self.run_task("Renaming game…",
                      lambda report: rename_rom(source, entry, name, self.backups, report),
                      done, error_message="Could not rename the game. See Advanced for details.")

    def request_rom_removal(self):
        entry, source = self.selected(), self.source
        if not isinstance(source, Cartridge) or self.job is not None or not entry:
            return

        def done(result):
            entries, backups = result
            self.set_source(source, entries)
            self.completed("Game removed.", *backups)

        save_note = tr(" Its save will also be removed.") if entry.save_size else ""
        if self.confirm("Remove game", tr("Remove {0} from the cartridge?{1}", entry.display_title, save_note),
                        "Remove game"):
            self.run_task("Removing game…",
                          lambda report: remove_rom(source, entry, self.backups, report),
                          done, error_message="Could not remove the game. See Advanced for details.")

    def dropped_file(self, event):
        mime = event.mimeData()
        if (self.job is not None or not self.menu_readable or self.tabs.currentIndex() != 0
                or not isinstance(self.source, Cartridge) or not mime.hasUrls()):
            return None
        urls = mime.urls()
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = Path(urls[0].toLocalFile())
        suffix = path.suffix.lower()
        if suffix in (".gba", ".zip") or (suffix in (".sav", ".srm") and self.add_save.isEnabled()):
            return path
        return None

    def dragEnterEvent(self, event):
        if self.dropped_file(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if path := self.dropped_file(event):
            event.acceptProposedAction()
            if path.suffix.lower() in (".gba", ".zip"):
                self.start_rom_import(path)
            else:
                self.start_save_import(path)

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


def main(argv=None):
    settings = app_settings()
    set_language(settings.value("language", "en", type=str))
    parser = argparse.ArgumentParser(description=tr(__doc__))
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--demo", action="store_true", help=tr("open with sample data"))
    sources.add_argument("--usb", action="store_true", help=tr("connect to the cartridge on launch"))
    sources.add_argument("--image", type=Path, help=tr("open a flash image"))
    parser.add_argument("--sram", type=Path, help=tr("attach an SRAM backup to the flash image"))
    parser.add_argument("--firmware", type=Path, help=tr("EFA Simple 1.0 ZIP or efasinit.sys"))
    parser.add_argument("--boot-menu", type=Path, help=tr("original EFABoot.bin or EFA Simple 1.0 ZIP for reset"))
    parser.add_argument("--self-test", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.sram and not args.image:
        parser.error(tr("--sram requires --image."))
    app = QApplication([sys.argv[0]])
    app.setApplicationName("EFA Linker Manager")
    app.setWindowIcon(QIcon(str(ASSETS / "efa-linker.png")))
    app.setStyle("Fusion")
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#151a21"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#ecf2f8"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#1b2530"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#ecf2f8"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#ecf2f8"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#315c57"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#f7fffb"))
    app.setPalette(palette)
    app.setFont(QFont("Segoe UI" if sys.platform == "win32" else "DejaVu Sans", 10))
    app.setStyleSheet(STYLE)
    window = Manager(args.firmware, args.boot_menu)
    window.show()
    if args.self_test:
        from packaging_check import check
        return check(window, args.self_test)
    elif args.demo:
        window.load(Demo())
    elif args.usb:
        window.pick_usb()
    elif args.image:
        window.load(Image(args.image, args.sram))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
