"""Small-screen window placement in Qt logical pixels; no production actions."""
from PySide6.QtCore import QObject, QEvent, QTimer, QRect
from PySide6.QtWidgets import QApplication


def available_work_area(window):
    screen = window.screen() or QApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else QRect(0, 0, 1024, 720)


def fit_window(window, preferred=(820, 580), available=None):
    """Leave room for the native title bar, taskbar and a small outer margin."""
    area = available if available is not None else available_work_area(window)
    frame = window.frameGeometry()
    frame_width = max(0, frame.width() - window.width())
    frame_height = max(30, frame.height() - window.height())
    width = min(preferred[0], max(1, area.width() - frame_width - 24))
    height = min(preferred[1], max(1, area.height() - frame_height - 24))
    window.resize(width, height)
    frame = window.frameGeometry()
    frame.moveCenter(area.center())
    window.move(frame.topLeft())


class _WindowFit(QObject):
    def __init__(self, window, preferred):
        super().__init__(window)
        self.window = window
        self.preferred = preferred
        self.handle = None
        self.screen = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.apply)
        window.installEventFilter(self)

    def eventFilter(self, watched, event):
        # Qt can deliver destruction events while Python attributes are being
        # cleared at interpreter shutdown. Do not access torn-down state.
        if event.type() == QEvent.Type.Show and watched is getattr(self, 'window', None):
            timer = getattr(self, 'timer', None)
            if timer is not None:
                timer.start(0)
        return False

    def screen_changed(self, *_):
        self.timer.start(0)

    def apply(self):
        if not self.window.isVisible():
            return
        handle = self.window.windowHandle()
        if handle is not None and handle is not self.handle:
            self.handle = handle
            handle.screenChanged.connect(self.screen_changed)
        screen = self.window.screen()
        if screen is not self.screen:
            if self.screen is not None:
                try:
                    self.screen.availableGeometryChanged.disconnect(self.screen_changed)
                except (RuntimeError, TypeError):
                    pass
            self.screen = screen
            if screen is not None:
                screen.availableGeometryChanged.connect(self.screen_changed)
        if not self.window.isMaximized() and not self.window.isFullScreen():
            fit_window(self.window, self.preferred)


def enable_compact_window(window, preferred=(820, 580)):
    """Fit on open/display changes, while allowing ordinary manual resizing."""
    if not hasattr(window, '_lifemoney_window_fit'):
        window._lifemoney_window_fit = _WindowFit(window, preferred)
    else:
        window._lifemoney_window_fit.preferred = preferred
    fit_window(window, preferred)
