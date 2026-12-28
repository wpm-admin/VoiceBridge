from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_INSTANCE_KEY = "voicebridge-desktop-single-instance"


class SingleInstanceGuard(QObject):
    """Ensures only one VoiceBridge process runs at a time.

    - Second launch connects to the first instance, sends `SHOW`, and exits cleanly.
    - First instance receives `SHOW` and brings its existing window to the foreground.
    """

    def __init__(
        self,
        key: str = DEFAULT_INSTANCE_KEY,
        *,
        on_activate: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(None)
        self.key = key
        self._on_activate = on_activate
        self._server: QLocalServer | None = None

    def try_notify_existing(self, timeout_ms: int = 250) -> bool:
        """Return True if an existing instance accepted the SHOW message."""
        sock = QLocalSocket(self)
        sock.connectToServer(self.key)
        if not sock.waitForConnected(timeout_ms):
            return False
        try:
            sock.write(b"SHOW\n")
            sock.flush()
            sock.waitForBytesWritten(timeout_ms)
        finally:
            sock.disconnectFromServer()
        return True

    def listen(self) -> bool:
        """Start listening as the primary instance (restricted to the current OS user)."""
        QLocalServer.removeServer(self.key)
        server = QLocalServer(self)
        if hasattr(QLocalServer, "SocketOption") and hasattr(QLocalServer.SocketOption, "UserAccessOption"):
            server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(self.key):
            return False
        server.newConnection.connect(self._handle_connection)
        self._server = server
        return True

    def _handle_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            if conn is None:
                continue
            conn.waitForReadyRead(100)
            payload = bytes(conn.readAll().data()).decode("utf-8", errors="ignore").strip().upper()
            conn.disconnectFromServer()
            conn.deleteLater()
            if payload in ("", "SHOW") and self._on_activate is not None:
                self._on_activate()

    def close(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
                QLocalServer.removeServer(self.key)
            except Exception:
                pass
            self._server = None
