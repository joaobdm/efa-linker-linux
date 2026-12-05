#!/usr/bin/env python3
"""Desktop manager for EFA-Linker Simple cartridges and backups."""

import argparse
from pathlib import Path
import sys

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHeaderView, QHBoxLayout, QInputDialog,
    QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from efa import BOOT_ID, SRAM_CAPACITY
from efa_library import Demo, Image, dump_rom, dump_save, dump_sram, file_name, list_roms
from efa_usb import Cartridge, MANAGER_ID, discover, initialize


STYLE = """
QWidget { background: #151a21; color: #ecf2f8; font-size: 14px; }
QLabel#title { font-size: 29px; font-weight: 700; }
QLabel#subtitle, QLabel#muted, QLabel#status { color: #a9b8c9; }
QLabel#source { font-weight: 600; }
QLabel#indicator { color: #78e2bd; font-size: 15px; }
QLabel#indicator[active="false"] { color: #75859a; }
QFrame#sourcePanel { background: #1c2530; border: 1px solid #344357; border-radius: 9px; }
QFrame#sourcePanel QLabel { background: transparent; }
QPushButton { padding: 8px 13px; border: 1px solid #415063; border-radius: 6px;
              color: #f0f5fa; background: #25303e; }
QPushButton:hover { background: #34445a; }
QPushButton:pressed { background: #394b61; }
QPushButton:focus { border-color: #82e8c3; }
QPushButton:disabled { background: #1b232d; color: #8392a5; border-color: #2c3847; }
QPushButton#primary { background: #84e4c2; color: #10261f; border-color: #84e4c2; font-weight: 700; }
QPushButton#primary:hover { background: #a3f4d7; }
QPushButton#primary:disabled { background: #263934; color: #90a6a0; border-color: #344942; }
QTableWidget { border: 1px solid #344357; border-radius: 7px; background: #1b2530;
               alternate-background-color: #202c38; selection-background-color: #294a49;
               selection-color: #f7fffb; gridline-color: #344357; }
QTableWidget::item { padding: 5px 10px; }
QHeaderView::section { background: #253240; color: #bfcbd9; padding: 9px 10px;
                      font-size: 13px; font-weight: 600; border: 0; border-bottom: 1px solid #415063; }
QProgressBar { border: 1px solid #415063; border-radius: 4px; background: #202a35; }
QProgressBar::chunk { background: #84e4c2; border-radius: 3px; }
"""


def size_label(size):
    if size >= 1024**2:
        return f"{size / 1024**2:g} MiB"
    return f"{size / 1024:g} KiB"


def read_menu(source):
    with source.open() as reader:
        return list_roms(reader)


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
            self.error = str(error) or type(error).__name__


class Manager(QMainWindow):
    def __init__(self, firmware=None):
        super().__init__()
        self.setWindowTitle("EFA Linker Manager")
        self.resize(930, 580)
        self.setMinimumSize(685, 470)
        self.firmware = firmware
        self.source = None
        self.entries = []
        self.job = None
        self.destination = Path.home()

        window = QWidget()
        self.setCentralWidget(window)
        layout = QVBoxLayout(window)
        layout.setContentsMargins(26, 24, 26, 20)
        layout.setSpacing(15)

        masthead = QHBoxLayout()
        product = QVBoxLayout()
        product.setSpacing(2)
        product.addWidget(self.label("EFA Linker", "title"))
        product.addWidget(self.label("Gerenciador de cartuchos Game Boy Advance", "subtitle"))
        masthead.addLayout(product)
        masthead.addStretch()
        self.open_image = self.button("Abrir imagem…", self.pick_image)
        self.connect_usb = self.button("Conectar USB", self.pick_usb, primary=True)
        masthead.addWidget(self.open_image)
        masthead.addWidget(self.connect_usb)
        layout.addLayout(masthead)

        source_panel = QFrame()
        source_panel.setObjectName("sourcePanel")
        source_row = QHBoxLayout(source_panel)
        source_row.setContentsMargins(14, 10, 14, 10)
        self.indicator = self.label("●", "indicator")
        self.source_label = self.label("Nenhum cartucho ou imagem", "source")
        source_row.addWidget(self.indicator)
        source_row.addWidget(self.source_label, 1)
        self.link_sram = self.button("Vincular SRAM…", self.pick_sram)
        self.refresh = self.button("Atualizar", self.reload)
        source_row.addWidget(self.link_sram)
        source_row.addWidget(self.refresh)
        layout.addWidget(source_panel)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Título da ROM", "Código", "Tamanho", "Save"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeaderItem(0).setTextAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        for column in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, 112)
        self.table.itemSelectionChanged.connect(self.enable_actions)
        layout.addWidget(self.table, 1)

        actions = QHBoxLayout()
        self.summary = self.label("0 ROMs", "muted")
        actions.addWidget(self.summary, 1)
        self.save_rom = self.button("Exportar ROM…", self.export_rom)
        self.save_game = self.button("Exportar save…", self.export_save)
        self.save_sram = self.button("Backup da SRAM…", self.export_sram)
        for action in (self.save_rom, self.save_game, self.save_sram):
            actions.addWidget(action)
        layout.addLayout(actions)

        footer = QHBoxLayout()
        self.status = self.label("Conecte um EFA-Linker Simple ou abra uma imagem da flash.", "status")
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(140, 9)
        self.progress.hide()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.progress)
        layout.addLayout(footer)
        self.enable_actions()

    @staticmethod
    def label(text, name):
        widget = QLabel(text)
        widget.setObjectName(name)
        widget.setTextFormat(Qt.TextFormat.PlainText)
        return widget

    @staticmethod
    def button(text, action, primary=False):
        widget = QPushButton(text)
        widget.clicked.connect(action)
        if primary:
            widget.setObjectName("primary")
        return widget

    def selected(self):
        index = self.table.currentRow()
        return self.entries[index] if 0 <= index < len(self.entries) else None

    def enable_actions(self):
        idle = self.job is None
        entry = self.selected()
        can_use_sram = idle and self.source is not None and self.source.has_sram
        self.connect_usb.setEnabled(idle)
        self.open_image.setEnabled(idle)
        self.refresh.setEnabled(idle and self.source is not None)
        self.link_sram.setVisible(isinstance(self.source, Image))
        self.link_sram.setEnabled(idle and isinstance(self.source, Image))
        self.table.setEnabled(idle)
        self.save_rom.setEnabled(idle and entry is not None)
        self.save_game.setEnabled(bool(can_use_sram and entry and entry.save_size))
        self.save_sram.setEnabled(can_use_sram)
        self.indicator.setProperty("active", self.source is not None)
        self.indicator.style().unpolish(self.indicator)
        self.indicator.style().polish(self.indicator)

    def report(self, message, value=-1):
        self.status.setText(message)
        self.progress.setRange(0, 0 if value < 0 else 100)
        if value >= 0:
            self.progress.setValue(value)

    def run_task(self, message, action, on_success):
        task = Task(action, self)
        self.job = task
        self.report(message)
        self.progress.show()
        task.progress.connect(self.report)
        task.finished.connect(lambda: self.finish(task, on_success))
        self.enable_actions()
        task.start()

    def finish(self, task, on_success):
        self.job = None
        self.progress.hide()
        self.enable_actions()
        if task.error:
            self.status.setText(task.error)
            QMessageBox.warning(self, "Operação interrompida", task.error)
        else:
            on_success(task.result)
        task.deleteLater()

    def set_source(self, source, entries):
        self.source = source
        self.table.clearSelection()
        self.entries = entries
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            values = (entry.title or "(sem título)", entry.code or "—",
                      size_label(entry.size), size_label(entry.save_size) if entry.save_size else "—")
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)
        if entries:
            self.table.selectRow(0)
        self.source_label.setText(source.label)
        self.status.setToolTip("")
        self.summary.setText(f"{len(entries)} {'ROM' if len(entries) == 1 else 'ROMs'}"
                             f"  ·  {size_label(sum(entry.size for entry in entries))}")
        self.status.setText("Selecione uma ROM para exportar."
                            if entries else "O menu está vazio.")
        self.enable_actions()

    def load(self, source):
        self.run_task("Lendo o menu do EFA…", lambda report: read_menu(source),
                      lambda entries: self.set_source(source, entries))

    def reload(self):
        if self.source:
            self.load(self.source)

    def pick_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir imagem da flash", str(self.destination),
                                              "Imagens da flash (*.bin *.img);;Todos os arquivos (*)")
        if path:
            self.load(Image(Path(path)))

    def pick_sram(self):
        path, _ = QFileDialog.getOpenFileName(self, "Vincular SRAM de 512 KiB", str(self.destination),
                                              "Imagens da SRAM (*.bin *.sav);;Todos os arquivos (*)")
        if path:
            sram = Path(path)
            try:
                if sram.stat().st_size != SRAM_CAPACITY:
                    raise ValueError("Selecione o backup completo da SRAM de 512 KiB.")
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "SRAM indisponível", str(error))
                return
            self.load(Image(self.source.path, sram))

    def pick_usb(self):
        self.run_task("Procurando o EFA-Linker…", lambda report: discover(), self.choose_usb)

    def choose_usb(self, devices):
        if not devices:
            self.status.setText("Nenhum EFA-Linker compatível encontrado.")
            return
        if len(devices) == 1:
            device = devices[0]
        else:
            options = [
                f"Porta {device.port_name} · {device.identity[0]:04x}:{device.identity[1]:04x}"
                for device in devices
            ]
            choice, accepted = QInputDialog.getItem(self, "Selecionar o EFA", "Porta USB", options, 0, False)
            if not accepted:
                self.status.setText("Seleção do cartucho cancelada.")
                return
            device = devices[options.index(choice)]
        if device.identity == MANAGER_ID:
            self.load(Cartridge(device))
        elif device.identity == BOOT_ID:
            if self.firmware is None:
                path, _ = QFileDialog.getOpenFileName(self, "Selecionar EFA Simple 1.0", str(self.destination),
                                                      "Pacote EFA Simple 1.0 (*.zip)")
                if not path:
                    self.status.setText("Selecione o pacote EFA Simple 1.0 para inicializar o cartucho.")
                    return
                self.firmware = Path(path)
            archive = self.firmware

            def startup(report):
                source = Cartridge(initialize(device, archive))
                report("Lendo o menu do EFA…")
                return source, read_menu(source)

            self.run_task("Carregando o firmware do EFA na RAM…", startup,
                          lambda result: self.set_source(*result))
        else:
            self.status.setText("Reconecte o USB para iniciar o EFA com o firmware deste aplicativo.")

    def target(self, title, name, file_filter):
        path, _ = QFileDialog.getSaveFileName(
            self, title, str(self.destination / name), file_filter,
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if path:
            output = Path(path)
            self.destination = output.parent
            return output
        return None

    def export_rom(self):
        source, entry = self.source, self.selected()
        if entry and (target := self.target("Exportar ROM", file_name(entry, "gba"), "ROM GBA (*.gba)")):
            self.run_task("Exportando ROM…", lambda report: dump_rom(source, entry, target, report),
                          lambda path: self.status.setText(f"ROM salva em {path}"))

    def export_save(self):
        source, entry = self.source, self.selected()
        if entry and (target := self.target("Exportar save", file_name(entry, "sav"), "Save GBA (*.sav)")):
            self.run_task("Exportando save…", lambda report: dump_save(source, entry, target, report),
                          lambda path: self.status.setText(f"Save salvo em {path}"))

    def export_sram(self):
        source = self.source
        if target := self.target("Backup da SRAM", "efa-sram.bin", "Imagem da SRAM (*.bin)"):
            self.run_task("Lendo a SRAM…", lambda report: dump_sram(source, target, report),
                          lambda result: self.show_sram_backup(*result))

    def show_sram_backup(self, path, digest):
        self.status.setText(f"SRAM verificada e salva em {path}")
        self.status.setToolTip(f"SHA-256 {digest}")

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--demo", action="store_true", help="abrir com dados fictícios")
    sources.add_argument("--image", type=Path, help="abrir uma imagem da flash")
    parser.add_argument("--sram", type=Path, help="vincular o backup da SRAM à imagem")
    parser.add_argument("--firmware", type=Path, help="usar o ZIP EFA Simple 1.0")
    args = parser.parse_args(argv)
    if args.sram and not args.image:
        parser.error("--sram exige --image.")
    app = QApplication([sys.argv[0]])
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
    default_firmware = Path(__file__).with_name("efasimple.zip")
    window = Manager(args.firmware or (default_firmware if default_firmware.is_file() else None))
    window.show()
    if args.demo:
        window.load(Demo())
    elif args.image:
        window.load(Image(args.image, args.sram))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
