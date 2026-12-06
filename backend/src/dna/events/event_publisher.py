"""In-memory event publisher for broadcasting events."""

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Coroutine, Optional

from fastapi import WebSocket

from dna.events.event_types import EventType

logger = logging.getLogger(__name__)

EventCallback = Callable[[EventType, dict[str, Any]], Coroutine[Any, Any, None]]

# Decides whether a connection may receive events for a playlist id.
PlaylistFilter = Callable[[str], Awaitable[bool]]


def _event_playlist_id(message: dict[str, Any]) -> Optional[str]:
    """The playlist an event concerns: flat (transcripts) or in ``payload``."""
    playlist_id = message.get("playlist_id")
    if playlist_id is None and isinstance(message.get("payload"), dict):
        playlist_id = message["payload"].get("playlist_id")
    return None if playlist_id is None else str(playlist_id)


_publisher: "EventPublisher | None" = None


class WebSocketManager:
    """Manages WebSocket connections for broadcasting events."""

    def __init__(self):
        # Each connection maps to the filter deciding which playlists' events
        # it may receive; None means every event (authentication disabled).
        self._connections: dict[WebSocket, Optional[PlaylistFilter]] = {}
        self._lock = asyncio.Lock()

    async def connect(
        self,
        websocket: WebSocket,
        accept: bool = True,
        can_see_playlist: Optional[PlaylistFilter] = None,
    ) -> None:
        """Register a WebSocket connection, accepting it unless already accepted.

        With ``can_see_playlist``, events tied to a playlist are sent to this
        connection only when it returns True for that playlist id.
        """
        if accept:
            await websocket.accept()
        async with self._lock:
            self._connections[websocket] = can_see_playlist
        logger.info(
            "WebSocket client connected. Total connections: %d", len(self._connections)
        )

    async def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket connection."""
        async with self._lock:
            self._connections.pop(websocket, None)
        logger.info(
            "WebSocket client disconnected. Total connections: %d",
            len(self._connections),
        )

    async def broadcast(self, message: dict[str, Any]) -> None:
        """Broadcast a message to all connected WebSocket clients."""
        if not self._connections:
            return

        message_json = json.dumps(message)
        playlist_id = _event_playlist_id(message)
        disconnected: list[WebSocket] = []

        async with self._lock:
            connections = list(self._connections.items())

        for websocket, can_see_playlist in connections:
            if can_see_playlist is not None:
                # Without a playlist there is nothing to check a user's
                # access against, so no signed-in user gets the event.
                if playlist_id is None:
                    continue
                try:
                    allowed = await can_see_playlist(playlist_id)
                except Exception:
                    # Fail closed: if access cannot be confirmed, do not send.
                    logger.warning("Playlist access check failed for an event")
                    allowed = False
                if not allowed:
                    continue
            try:
                await websocket.send_text(message_json)
            except Exception as e:
                logger.warning("Failed to send to WebSocket client: %s", e)
                disconnected.append(websocket)

        if disconnected:
            async with self._lock:
                for ws in disconnected:
                    self._connections.pop(ws, None)
            logger.info(
                "Removed %d disconnected clients. Total connections: %d",
                len(disconnected),
                len(self._connections),
            )

    @property
    def connection_count(self) -> int:
        """Get the number of active connections."""
        return len(self._connections)


class EventPublisher:
    """In-memory event publisher that broadcasts to registered subscribers and WebSocket clients."""

    def __init__(self):
        self._subscribers: dict[EventType, list[EventCallback]] = {}
        self._global_subscribers: list[EventCallback] = []
        self._ws_manager = WebSocketManager()

    @property
    def ws_manager(self) -> WebSocketManager:
        """Get the WebSocket manager."""
        return self._ws_manager

    async def connect(self) -> None:
        """No-op for compatibility. In-memory publisher doesn't need connection."""
        pass

    def subscribe(
        self, event_type: EventType, callback: EventCallback
    ) -> Callable[[], None]:
        """Subscribe to a specific event type.

        Returns an unsubscribe function.
        """
        if event_type not in self._subscribers:
            self._subscribers[event_type] = []
        self._subscribers[event_type].append(callback)
        logger.debug("Subscribed to event type: %s", event_type.value)

        def unsubscribe() -> None:
            if (
                event_type in self._subscribers
                and callback in self._subscribers[event_type]
            ):
                self._subscribers[event_type].remove(callback)
                logger.debug("Unsubscribed from event type: %s", event_type.value)

        return unsubscribe

    def subscribe_all(self, callback: EventCallback) -> Callable[[], None]:
        """Subscribe to all event types.

        Returns an unsubscribe function.
        """
        self._global_subscribers.append(callback)
        logger.debug("Subscribed to all events")

        def unsubscribe() -> None:
            if callback in self._global_subscribers:
                self._global_subscribers.remove(callback)
                logger.debug("Unsubscribed from all events")

        return unsubscribe

    async def publish(self, event_type: EventType, payload: dict[str, Any]) -> None:
        """Publish an event to all subscribers and WebSocket clients."""
        logger.info("Publishing event: %s", event_type.value)

        callbacks_to_call: list[EventCallback] = []

        if event_type in self._subscribers:
            callbacks_to_call.extend(self._subscribers[event_type])

        callbacks_to_call.extend(self._global_subscribers)

        for callback in callbacks_to_call:
            try:
                await callback(event_type, payload)
            except Exception as e:
                logger.exception("Error in event subscriber callback: %s", e)

        await self._ws_manager.broadcast(
            {
                "type": event_type.value,
                "payload": payload,
            }
        )

    async def close(self) -> None:
        """Clear all subscribers."""
        self._subscribers.clear()
        self._global_subscribers.clear()
        logger.info("Event publisher closed, all subscribers cleared")


def get_event_publisher() -> EventPublisher:
    """Get the singleton EventPublisher instance."""
    global _publisher
    if _publisher is None:
        _publisher = EventPublisher()
    return _publisher


def reset_event_publisher() -> None:
    """Reset the singleton for testing purposes."""
    global _publisher
    _publisher = None
