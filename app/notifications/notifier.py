import asyncio
import logging
import smtplib
import threading
from email.message import EmailMessage
from typing import Any, Dict, Set

import httpx
from fastapi import WebSocket

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class WebSocketEventManager:
    """Manages authenticated dashboard WebSocket connections and thread-safe broadcasts."""

    def __init__(self) -> None:
        self._connections: Set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        with self._lock:
            self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        with self._lock:
            self._connections.discard(websocket)

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        with self._lock:
            targets = list(self._connections)
        if not targets:
            return
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        if dead:
            with self._lock:
                for ws in dead:
                    self._connections.discard(ws)

    def broadcast_threadsafe(self, payload: Dict[str, Any]) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), self._loop)
        except Exception as exc:
            logger.debug("WebSocket broadcast skipped: %s", exc)


ws_manager = WebSocketEventManager()


def send_optional_admin_notification(
    title: str,
    message: str,
    email_enabled: bool,
    notification_email: str | None,
    webhook_url: str | None,
    payload: Dict[str, Any],
) -> None:
    """Dispatch optional email/webhook notifications asynchronously without blocking video frames."""

    def _worker() -> None:
        settings = get_settings()

        if email_enabled and notification_email and settings.SMTP_HOST and settings.SMTP_FROM_EMAIL:
            try:
                msg = EmailMessage()
                msg["Subject"] = f"[SmartHome AI] {title}"
                msg["From"] = settings.SMTP_FROM_EMAIL
                msg["To"] = notification_email
                msg.set_content(message)

                with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
                    if settings.SMTP_USE_TLS:
                        smtp.starttls()
                    if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                        smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                    smtp.send_message(msg)
            except Exception as exc:
                logger.warning("Failed to send SMTP alert notification: %s", exc)

        if webhook_url:
            try:
                with httpx.Client(timeout=8.0) as client:
                    client.post(
                        webhook_url,
                        json={
                            "source": "SmartHome AI",
                            "title": title,
                            "message": message,
                            "data": payload,
                        },
                    )
            except Exception as exc:
                logger.warning("Failed to send webhook notification: %s", exc)

    threading.Thread(target=_worker, daemon=True).start()
