"""Level Down Launcher 3.0.0 - single-entry PyQt6 app.

Splash -> non-blocking update check -> main launcher, all in-process.
"""
import logging
import os
import subprocess
import sys

import requests
from PyQt6.QtCore import Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTabWidget,
    QVBoxLayout, QWidget,
)

import core

log = logging.getLogger("leveldown")


def setup_logging():
    handlers = [logging.StreamHandler()]
    try:
        handlers.append(logging.FileHandler(core.log_path(), encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s",
                        handlers=handlers)


# ---------------------------------------------------------------- workers
class FetchTextWorker(QThread):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, url):
        super().__init__()
        self.url = url

    def run(self):
        try:
            r = requests.get(self.url, timeout=10)
            r.raise_for_status()
            self.done.emit(r.text.strip())
        except Exception as e:  # noqa: BLE001 - report to UI
            self.failed.emit(str(e))


class UpdateCheckWorker(QThread):
    done = pyqtSignal(str)  # remote version or ""

    def run(self):
        try:
            r = requests.get(core.LAUNCHER_MANIFEST_URL, timeout=10)
            r.raise_for_status()
            self.done.emit(str(r.json().get("version", "")))
        except Exception as e:  # noqa: BLE001
            log.info("update check failed (continuing): %s", e)
            self.done.emit("")


class XIUpdateWorker(QThread):
    progress = pyqtSignal(int, str)
    finished = pyqtSignal(bool, str)

    def __init__(self, local_dir):
        super().__init__()
        self.local_dir = local_dir
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def run(self):
        try:
            r = requests.get(core.XI_MANIFEST_URL, timeout=15)
            r.raise_for_status()
            manifest = r.json()
        except Exception as e:  # noqa: BLE001
            self.finished.emit(False, f"Could not fetch update manifest: {e}")
            return
        entries = manifest.get("manifest", [])
        needed = []
        for i, entry in enumerate(entries):
            if self.cancelled:
                self.finished.emit(False, "Cancelled.")
                return
            try:
                local = core.safe_join(self.local_dir, entry.get("filename", ""))
            except ValueError:
                log.warning("skipping unsafe manifest path %r", entry.get("filename"))
                continue
            if not os.path.exists(local) or core.sha256_file(local) != entry.get("sha256"):
                needed.append((entry, local))
            if entries:
                self.progress.emit(int((i + 1) / len(entries) * 50),
                                   f"Checking files {i + 1}/{len(entries)}")
        failures = []
        for i, (entry, local) in enumerate(needed):
            if self.cancelled:
                self.finished.emit(False, "Cancelled.")
                return
            name = entry["filename"]
            url = core.XI_BASE_URL + name.replace("\\", "/")
            try:
                os.makedirs(os.path.dirname(local), exist_ok=True)
                tmp = local + ".part"
                with requests.get(url, stream=True, timeout=60) as resp:
                    resp.raise_for_status()
                    with open(tmp, "wb") as f:
                        for chunk in resp.iter_content(1024 * 256):
                            if self.cancelled:
                                f.close()
                                os.unlink(tmp)
                                self.finished.emit(False, "Cancelled.")
                                return
                            f.write(chunk)
                if core.sha256_file(tmp) != entry.get("sha256"):
                    os.unlink(tmp)
                    failures.append(f"{name}: hash mismatch after download")
                    continue
                os.replace(tmp, local)
            except Exception as e:  # noqa: BLE001
                failures.append(f"{name}: {e}")
            if needed:
                self.progress.emit(50 + int((i + 1) / len(needed) * 50),
                                   f"Downloaded {i + 1}/{len(needed)}")
        if failures:
            self.finished.emit(False, "Some files failed:\n" + "\n".join(failures[:10]))
        else:
            self.finished.emit(True, f"Up to date. {len(needed)} file(s) updated.")


# ---------------------------------------------------------------- widgets
class Dashboard(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        header = QLabel("Server Updates")
        header.setStyleSheet("font-size:18pt;font-weight:bold;color:#fff;")
        layout.addWidget(header)
        self.feed = QPlainTextEdit(readOnly=True)
        self.feed.setStyleSheet(
            "background-color:rgba(0,0,0,70%);color:#fff;border:none;padding:5px;")
        layout.addWidget(self.feed)
        self.worker = None
        self.refresh()
        timer = QTimer(self)
        timer.timeout.connect(self.refresh)
        timer.start(60000)

    def refresh(self):
        if self.worker and self.worker.isRunning():
            return
        self.worker = FetchTextWorker(core.FEED_URL)
        self.worker.done.connect(self.feed.setPlainText)
        self.worker.failed.connect(
            lambda e: self.feed.setPlainText(f"Failed to fetch updates: {e}")
            if not self.feed.toPlainText() else None)
        self.worker.start()


class XIUpdaterTab(QWidget):
    def __init__(self, settings, save_cb):
        super().__init__()
        self.settings = settings
        self.save_cb = save_cb
        self.worker = None
        layout = QVBoxLayout(self)
        self.dir_label = QLabel()
        self.dir_label.setStyleSheet("color:#fff;font-size:14px;")
        layout.addWidget(self.dir_label)
        self.status = QLabel("Status: idle")
        layout.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.bar)
        choose = QPushButton("Choose FFXI Directory")
        choose.clicked.connect(self.choose_dir)
        layout.addWidget(choose)
        self.start_btn = QPushButton("Check for Updates")
        self.start_btn.clicked.connect(self.start)
        layout.addWidget(self.start_btn)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(lambda: self.worker and self.worker.cancel())
        layout.addWidget(self.cancel_btn)
        self._refresh()

    def _refresh(self):
        d = self.settings.get("ffxi_dir") or "None"
        self.dir_label.setText(f"Selected Directory: {d}")
        self.start_btn.setEnabled(bool(self.settings.get("ffxi_dir")))

    def choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Select FFXI Directory")
        if d:
            self.settings["ffxi_dir"] = d
            self.save_cb()
            self._refresh()

    def start(self):
        self.bar.setValue(0)
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.worker = XIUpdateWorker(self.settings["ffxi_dir"])
        self.worker.progress.connect(
            lambda pct, msg: (self.bar.setValue(pct), self.status.setText(msg)))
        self.worker.finished.connect(self._done)
        self.worker.start()

    def _done(self, ok, message):
        self.bar.setValue(100 if ok else 0)
        self.status.setText(message)
        self.cancel_btn.setEnabled(False)
        self._refresh()
        (QMessageBox.information if ok else QMessageBox.warning)(
            self, "XI Updater", message)


class SettingsTab(QWidget):
    def __init__(self, settings, save_cb):
        super().__init__()
        self.settings = settings
        self.save_cb = save_cb
        layout = QVBoxLayout(self)
        self.close_cb = QCheckBox("Close Launcher After Launch")
        self.close_cb.setChecked(bool(settings.get("close_after_launch")))
        self.close_cb.stateChanged.connect(self._close_changed)
        layout.addWidget(self.close_cb)
        self.labels = {}
        for key, label, is_dir in [
            ("ashita_exe", "Ashita Executable", False),
            ("windower_exe", "Windower Executable", False),
            ("ffxi_dir", "Final Fantasy XI Directory", True),
        ]:
            lbl = QLabel()
            self.labels[key] = (lbl, label)
            layout.addWidget(lbl)
            btn = QPushButton(f"Select {label}")
            btn.clicked.connect(lambda _=False, k=key, d=is_dir: self._pick(k, d))
            layout.addWidget(btn)
        self._refresh()

    def _refresh(self):
        for key, (lbl, label) in self.labels.items():
            lbl.setText(f"{label}: {self.settings.get(key) or 'Not Set'}")

    def _close_changed(self):
        self.settings["close_after_launch"] = self.close_cb.isChecked()
        self.save_cb()

    def _pick(self, key, is_dir):
        if is_dir:
            chosen = QFileDialog.getExistingDirectory(self, "Select Directory")
        else:
            chosen, _ = QFileDialog.getOpenFileName(
                self, "Select Executable", "", "Executable Files (*.exe);;All Files (*)")
        if chosen:
            self.settings[key] = chosen
            if key.endswith("_exe"):
                self.settings[key.replace("_exe", "_dir")] = os.path.dirname(chosen)
            self.save_cb()
            self._refresh()


class Sidebar(QWidget):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setFixedWidth(150)
        layout = QVBoxLayout(self)
        for img, txt, cb in [
            ("ashita.png", "ashitatxt.png", lambda: self._launch("ashita")),
            ("windower.png", "windowertxt.png", lambda: self._launch("windower")),
            ("wiki.png", "wikitxt.png",
             lambda: QDesktopServices.openUrl(QUrl(core.WIKI_URL))),
        ]:
            btn = QPushButton()
            btn.setFixedSize(120, 150)
            btn.setStyleSheet(
                "QPushButton{background:transparent;border:none;}"
                "QPushButton:hover{background:rgba(0,255,0,50%);}")
            inner = QVBoxLayout(btn)
            for name, w, h in [(img, 100, 100), (txt, 100, 40)]:
                lbl = QLabel()
                pix = QPixmap(core.resource_path(f"assets/images/{name}"))
                if not pix.isNull():
                    lbl.setPixmap(pix.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))
                else:
                    lbl.setText(name)
                inner.addWidget(lbl, alignment=Qt.AlignmentFlag.AlignCenter)
            btn.clicked.connect(cb)
            layout.addWidget(btn)
        layout.addStretch()

    def _launch(self, name):
        exe = self.settings.get(f"{name}_exe") or ""
        if not exe or not os.path.exists(exe):
            QMessageBox.warning(self, "Not configured",
                                f"{name.title()} executable is not set. "
                                "Set it in the Settings tab.")
            return
        cwd = self.settings.get(f"{name}_dir") or os.path.dirname(exe)
        try:
            subprocess.Popen([exe], cwd=cwd if os.path.isdir(cwd) else None)
        except OSError as e:
            QMessageBox.warning(self, "Launch failed", f"Failed to launch {exe}: {e}")
            return
        if self.settings.get("close_after_launch"):
            QApplication.quit()


class Launcher(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle(f"Level Down Launcher {core.VERSION}")
        self.setGeometry(100, 100, 1100, 760)
        self.wallpaper = core.resource_path("assets/images/wallpaper3.png")
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(Sidebar(settings, self))
        tabs = QTabWidget()
        tabs.addTab(Dashboard(), "Dashboard")
        tabs.addTab(XIUpdaterTab(settings, self.save), "XI Updater")
        tabs.addTab(SettingsTab(settings, self.save), "Settings")
        layout.addWidget(tabs)
        self.setCentralWidget(central)

    def save(self):
        self.settings = core.save_settings(self.settings)

    def paintEvent(self, event):  # noqa: N802 - Qt API
        pix = QPixmap(self.wallpaper)
        if not pix.isNull():
            painter = QPainter(self)
            painter.drawPixmap(0, 0, pix.scaled(
                self.size(), Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        super().paintEvent(event)


class Splash(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle("Level Down Launcher - Updating")
        self.setGeometry(100, 100, 600, 400)
        bg = QLabel(self)
        pix = QPixmap(core.resource_path("assets/images/test6.png"))
        if not pix.isNull():
            bg.setPixmap(pix)
            bg.setScaledContents(True)
        bg.setGeometry(0, 0, 600, 400)
        overlay = QWidget(self)
        overlay.setGeometry(50, 250, 500, 100)
        layout = QVBoxLayout(overlay)
        self.status = QLabel("Checking for updates...")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet("color:white;font-size:14px;")
        layout.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        layout.addWidget(self.bar)
        self.worker = UpdateCheckWorker()
        self.worker.done.connect(self._checked)
        self.worker.start()
        # Never trap the user on the splash if the network hangs.
        QTimer.singleShot(8000, lambda: self._checked(""))

    def _checked(self, remote_version):
        if getattr(self, "_launched", False):
            return
        self._launched = True
        self.bar.setValue(100)
        self.launcher = Launcher(self.settings)
        self.launcher.show()
        self.close()
        if remote_version and core.is_newer(remote_version):
            box = QMessageBox(self.launcher)
            box.setWindowTitle("Update available")
            box.setText(f"Level Down Launcher {remote_version} is available "
                        f"(you have {core.VERSION}).")
            open_btn = box.addButton("Download update", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is open_btn:
                QDesktopServices.openUrl(QUrl(core.RELEASES_URL))


def selftest():
    setup_logging()
    settings = core.load_settings()
    assert isinstance(settings, dict) and "ffxi_dir" in settings
    for name in ["ashita.png", "windower.png", "wiki.png", "test6.png",
                 "wallpaper3.png", "test6.ico"]:
        path = core.resource_path(f"assets/images/{name}")
        assert os.path.exists(path), f"missing asset {path}"
    assert core.is_newer("3.0.1") and not core.is_newer(core.VERSION)
    print(f"SELFTEST OK version={core.VERSION} settings={core.settings_path()}")
    return 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    setup_logging()
    app = QApplication(sys.argv)
    qss = core.resource_path("assets/styles/dark_theme.qss")
    if os.path.exists(qss):
        with open(qss, encoding="utf-8") as f:
            app.setStyleSheet(f.read())
    splash = Splash(core.load_settings())
    splash.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
