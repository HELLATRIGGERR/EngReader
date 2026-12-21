from __future__ import annotations

import ctypes
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn
from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QIcon,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import DATA_DIR, ROOT_DIR
from app.main import app as fastapi_app

WINDOW_STATE_PATH = DATA_DIR / "window_state.json"
WEB_PROFILE_DIR = DATA_DIR / "qt_web_profile"
LOG_PATH = DATA_DIR / "desktop.log"
APP_BG_HEX = "#0f1117"


def _ensure_stdio() -> None:
    """When launched via pythonw.exe on Windows, sys.stdout/sys.stderr are None."""
    if sys.stdout is None or sys.stderr is None:
        log_file = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


def _find_free_port(preferred: int = 8765) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return int(sock.getsockname()[1])
            except OSError:
                continue
    return 8765


class _EmbeddedServer:
    """Runs the FastAPI backend in-process on a background thread."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8765) -> None:
        self.host = host
        self.port = port
        self._config = uvicorn.Config(
            fastapi_app,
            host=host,
            port=port,
            log_level="warning",
            log_config=None,
            access_log=False,
        )
        self._server = uvicorn.Server(self._config)
        self._server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        self._thread = threading.Thread(target=self._server.run, name="EngReaderServer", daemon=True)

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> None:
        self._thread.start()

    def is_ready(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.url}/api/health", timeout=0.25) as resp:
                return resp.status == 200
        except Exception:
            return False

    def stop(self) -> None:
        self._server.should_exit = True
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)


def _set_windows_dark_titlebar(window: QMainWindow) -> None:
    """Enable native Windows 10/11 dark title bar so frame matches dark theme."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
        value = ctypes.c_int(1)
        dwmapi = ctypes.windll.dwmapi
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win11 / Win10 20H1+), fallback 19
        res = dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        if res != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EngReader.Desktop.App.1")
    except Exception:
        pass


def _build_app_icon() -> QIcon:
    """Draw a crisp vector icon for EngReader (open book with EN/UA accent gradient)."""
    icon = QIcon()
    for size in (32, 64, 128):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Rounded dark slate background
        margin = size * 0.06
        rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
        bg_path = QPainterPath()
        bg_path.addRoundedRect(rect, size * 0.22, size * 0.22)

        bg_grad = QLinearGradient(0, 0, size, size)
        bg_grad.setColorAt(0.0, QColor("#1e293b"))
        bg_grad.setColorAt(1.0, QColor("#0f172a"))
        p.fillPath(bg_path, bg_grad)

        p.setPen(QPen(QColor("#334155"), max(1.0, size * 0.025)))
        p.drawPath(bg_path)

        # Open book pages (left blue, right emerald)
        cx = size * 0.50
        top_y = size * 0.28
        bot_y = size * 0.72
        left_x = size * 0.20
        right_x = size * 0.80

        left_page = QPainterPath()
        left_page.moveTo(cx - size * 0.02, top_y + size * 0.04)
        left_page.lineTo(left_x, top_y)
        left_page.lineTo(left_x, bot_y)
        left_page.lineTo(cx - size * 0.02, bot_y + size * 0.04)
        left_page.closeSubpath()

        right_page = QPainterPath()
        right_page.moveTo(cx + size * 0.02, top_y + size * 0.04)
        right_page.lineTo(right_x, top_y)
        right_page.lineTo(right_x, bot_y)
        right_page.lineTo(cx + size * 0.02, bot_y + size * 0.04)
        right_page.closeSubpath()

        p.fillPath(left_page, QColor("#60a5fa"))
        p.fillPath(right_page, QColor("#34d399"))

        # Subtle text lines on pages
        line_pen = QPen(QColor("#0f172a"), max(1.0, size * 0.032), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(line_pen)
        for frac in (0.41, 0.51, 0.61):
            y = size * frac
            p.drawLine(int(left_x + size * 0.06), int(y), int(cx - size * 0.07), int(y + size * 0.02))
            p.drawLine(int(cx + size * 0.07), int(y + size * 0.02), int(right_x - size * 0.06), int(y))

        p.end()
        icon.addPixmap(pm)
    return icon


class _ReaderWebPage(QWebEnginePage):
    """Custom page that opens external links in system browser."""

    def __init__(self, profile: QWebEngineProfile, base_origin: str, parent=None) -> None:
        super().__init__(profile, parent)
        self._base_origin = base_origin
        self.setBackgroundColor(QColor(APP_BG_HEX))

    def acceptNavigationRequest(self, url: QUrl, nav_type: QWebEnginePage.NavigationType, is_main_frame: bool) -> bool:
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            url_str = url.toString()
            if not url_str.startswith(self._base_origin) and url.scheme() in ("http", "https"):
                webbrowser.open(url_str)
                return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def createWindow(self, win_type: QWebEnginePage.WebWindowType) -> QWebEnginePage | None:
        return None


class _LoadingWidget(QWidget):
    """Minimal dark splash screen shown for ~300ms while backend boots."""

    def __init__(self) -> None:
        super().__init__()
        self.setStyleSheet(f"background-color: {APP_BG_HEX}; color: #e6ebf5;")
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(10)

        title = QLabel("EngReader")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 26px; font-weight: 700; color: #e6ebf5; letter-spacing: 0.5px;")

        subtitle = QLabel("Паралельний PDF / Markdown читач (EN ↔ UA)")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("font-size: 13px; color: #93a0b8;")

        layout.addWidget(title)
        layout.addWidget(subtitle)


class EngReaderWindow(QMainWindow):
    def __init__(self, server: _EmbeddedServer) -> None:
        super().__init__()
        self._server = server
        self._loaded = False

        self.setWindowTitle("EngReader — Parallel PDF & Markdown Reader")
        self.setMinimumSize(QSize(1024, 680))
        self.setStyleSheet(f"QMainWindow {{ background-color: {APP_BG_HEX}; }}")
        self._restore_window_state()

        # Persistent WebEngine profile (keeps theme & cache)
        WEB_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        self._profile = QWebEngineProfile("EngReaderProfile", self)
        self._profile.setPersistentStoragePath(str(WEB_PROFILE_DIR / "storage"))
        self._profile.setCachePath(str(WEB_PROFILE_DIR / "cache"))
        self._profile.downloadRequested.connect(self._handle_download)

        self._page = _ReaderWebPage(self._profile, self._server.url, self)
        settings = self._page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, True)

        self._view = QWebEngineView(self)
        self._view.setPage(self._page)
        self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self._view.loadFinished.connect(self._on_load_finished)

        self._stack = QStackedWidget(self)
        self._loading = _LoadingWidget()
        self._stack.addWidget(self._loading)
        self._stack.addWidget(self._view)
        self._stack.setCurrentWidget(self._loading)
        self.setCentralWidget(self._stack)

        # Native desktop shortcuts
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)

        # Poll embedded server until ready, then open UI
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(40)
        self._poll_timer.timeout.connect(self._check_server_ready)
        self._poll_timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _set_windows_dark_titlebar(self)

    def _check_server_ready(self) -> None:
        if self._server.is_ready():
            self._poll_timer.stop()
            self._view.setUrl(QUrl(self._server.url))

    def _on_load_finished(self, ok: bool) -> None:
        if ok and not self._loaded:
            self._loaded = True
            self._stack.setCurrentWidget(self._view)

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _handle_download(self, download: QWebEngineDownloadRequest) -> None:
        suggested = download.downloadFileName() or "export.txt"
        default_dir = str(ROOT_DIR)
        target_path, _ = QFileDialog.getSaveFileName(
            self,
            "Зберегти файл",
            str(Path(default_dir) / suggested),
        )
        if not target_path:
            download.cancel()
            return
        dest = Path(target_path)
        download.setDownloadDirectory(str(dest.parent))
        download.setDownloadFileName(dest.name)
        download.accept()

    def _restore_window_state(self) -> None:
        if WINDOW_STATE_PATH.exists():
            try:
                data = json.loads(WINDOW_STATE_PATH.read_text(encoding="utf-8"))
                w = int(data.get("width", 1400))
                h = int(data.get("height", 900))
                x = data.get("x")
                y = data.get("y")
                self.resize(max(1024, w), max(680, h))
                if isinstance(x, int) and isinstance(y, int):
                    self.move(QPoint(x, y))
                if data.get("maximized"):
                    self.setWindowState(Qt.WindowState.WindowMaximized)
                return
            except Exception:
                pass
        self.resize(1400, 900)

    def _save_window_state(self) -> None:
        try:
            is_max = self.isMaximized()
            geom: QRect = self.normalGeometry() if is_max else self.geometry()
            payload = {
                "x": geom.x(),
                "y": geom.y(),
                "width": geom.width(),
                "height": geom.height(),
                "maximized": is_max,
            }
            WINDOW_STATE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass

    def closeEvent(self, event) -> None:
        self._poll_timer.stop()
        self._save_window_state()
        self._server.stop()
        super().closeEvent(event)


def launch_desktop(port: int | None = None) -> int:
    _ensure_stdio()
    _set_windows_app_id()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("EngReader")
    qt_app.setOrganizationName("EngReader")

    icon = _build_app_icon()
    qt_app.setWindowIcon(icon)

    server: _EmbeddedServer | None = None
    try:
        chosen_port = port or _find_free_port(8765)
        server = _EmbeddedServer(host="127.0.0.1", port=chosen_port)
        server.start()

        window = EngReaderWindow(server)
        window.setWindowIcon(icon)
        window.show()

        code = qt_app.exec()
        server.stop()
        return code
    except Exception:
        err = traceback.format_exc()
        try:
            LOG_PATH.write_text(err, encoding="utf-8")
        except Exception:
            pass
        if server is not None:
            server.stop()
        QMessageBox.critical(None, "EngReader — Помилка запуску", err)
        return 1


if __name__ == "__main__":
    raise SystemExit(launch_desktop())
