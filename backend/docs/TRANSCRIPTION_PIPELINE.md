# Transcription Pipeline Documentation

How DNA transcribes a review in real time. There are two routes:

- **Video conference:** a bot joins the call and Vexa transcribes it, or the DNA browser extension captures the call's tab audio and a WhisperLive service transcribes it.
- **In-room:** everyone is in one room, the DNA web app records a microphone, and the backend transcribes it with WhisperLiveKit.

Both end the same way: segments stored in MongoDB and events pushed to the UI. Most of this document describes the Vexa route, which came first. The other two have their own sections: [Browser Extension Transcription Route](#browser-extension-transcription-route-alternative-to-vexa) and [Meeting Modes and In-Room Transcription](#meeting-modes-and-in-room-transcription).

## Table of Contents

1. [Overview](#overview)
2. [System Architecture](#system-architecture)
3. [Layer-by-Layer Breakdown](#layer-by-layer-breakdown)
4. [Bot Lifecycle Management](#bot-lifecycle-management)
5. [Event System](#event-system)
6. [Data Flow](#data-flow)
7. [Pause and Resume](#pause-and-resume)
8. [Recovery Mechanisms](#recovery-mechanisms)
9. [Data Models](#data-models)
10. [API Reference](#api-reference)
11. [Configuration](#configuration)
12. [Testing](#testing)
13. [Troubleshooting](#troubleshooting)
14. [Architecture Decision Records](#architecture-decision-records)
15. [Publishing to the Production Tracking System](#publishing-to-the-production-tracking-system)
16. [Browser Extension Transcription Route](#browser-extension-transcription-route-alternative-to-vexa)
17. [Meeting Modes and In-Room Transcription](#meeting-modes-and-in-room-transcription)
18. [Writing a Transcription Provider](#writing-a-transcription-provider)

---

## Overview

This overview, and every section up to the Architecture Decision Records, follows the video-conference route with Vexa. For a microphone in a room, see [In-room data flow](#in-room-data-flow); storing segments, events and pause/resume work the same way there.

What the pipeline does:

1. Sends a bot to join a meeting on Google Meet, Microsoft Teams or Zoom
2. Receives the transcript from Vexa over a WebSocket as people speak
3. Stores segments in MongoDB under IDs hashed from their content, so the same moment always gets the same ID
4. Broadcasts events to connected frontend clients over a WebSocket
5. Can pause and resume storing segments without the bot leaving the meeting
6. Resubscribes to active meetings after a backend restart

```
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│    Frontend     │◀───▶│    DNA API      │────▶│     MongoDB     │
│     (React)     │ WS   │    (FastAPI)    │      │    (segments)   │
└─────────────────┘      └────────┬────────┘      └─────────────────┘
                                 │
                                 │ WebSocket
                                 ▼
                         ┌─────────────────┐
                         │      Vexa       │────▶ Google Meet / Teams / Zoom
                         │  (transcribe)   │
                         └─────────────────┘
```

---

## System Architecture

### High-Level Architecture

```mermaid
graph TB
    subgraph Frontend
        UI[React App]
        EC[DNAEventClient - WebSocket]
        AH[apiHandler - REST]
    end

    subgraph DNA_Backend[DNA Backend - FastAPI]
        API[REST Endpoints]
        WSE[WebSocket Endpoint /ws]
        TS[TranscriptionService]
        EP[EventPublisher]
        WSM[WebSocketManager]
        SP[StorageProvider - MongoDB]
    end

    subgraph Vexa_Service[Vexa Service - External]
        VAPI[Vexa REST API]
        VWS[Vexa WebSocket]
        VTP[VexaTranscriptionProvider]
    end

    subgraph Meeting_Platforms[Meeting Platforms]
        GM[Google Meet]
        Teams[MS Teams]
        Zoom[Zoom]
    end

    UI -->|dispatchBot / stopBot| AH
    AH -->|POST/DELETE| API
    EC <-->|events| WSE

    API -->|dispatch_bot| VTP
    VTP -->|POST /bots| VAPI
    API -->|subscribe_to_meeting| TS
    TS -->|subscribe WebSocket| VTP
    VTP <-->|transcript.mutable, meeting.status| VWS

    VAPI -->|join meeting| GM
    VAPI -->|join meeting| Teams
    VAPI -->|join meeting| Zoom

    TS -->|upsert_segment| SP
    TS -->|publish events| EP
    EP -->|broadcast| WSM
    WSM -->|JSON events| WSE
```

### Layer Interaction Summary

There are six layers. This table shows what each one talks to and how:

| Layer | Component | Communicates With | Protocol |
|-------|-----------|-------------------|----------|
| **Frontend UI** | React components, hooks | DNA API, WebSocket Manager | REST + WebSocket |
| **API** | FastAPI endpoints | TranscriptionService, Vexa Provider, Storage Provider | Function calls |
| **Service** | TranscriptionService | Vexa Provider, Storage Provider, EventPublisher | Function calls, callbacks |
| **Provider** | VexaTranscriptionProvider | Vexa external service | HTTP REST + WebSocket |
| **Storage** | MongoDBStorageProvider | MongoDB | Database driver |
| **Event** | EventPublisher + WebSocketManager | Frontend clients | In-memory pub/sub + WebSocket |

---

## Layer-by-Layer Breakdown

### Layer 1: Frontend (React)

The frontend never captures audio directly. It dispatches bots to meetings and receives transcription results via events.

**Key Files:**
- `frontend/packages/core/src/eventClient.ts`: `DNAEventClient` WebSocket client
- `frontend/packages/core/src/apiHandler.ts`: REST API client
- `frontend/packages/core/src/interfaces.ts`: Shared TypeScript types
- `frontend/packages/app/src/hooks/useTranscription.ts`: Bot lifecycle hook (`sessionId` + optional `playlistId`)
- `frontend/packages/app/src/transcription/meetingPlatforms.ts`: Per-platform URL parsing and passcode rules
- `frontend/packages/app/src/hooks/useSegments.ts`: Segment data hook
- `frontend/packages/app/src/hooks/useDNAEvents.ts`: Event subscription hooks
- `frontend/packages/app/src/hooks/useSessions.ts`: DNA session queries/mutations
- `frontend/packages/app/src/hooks/useSessionInReview.ts`: Session in-review mutations + `session.in_review_changed`
- `frontend/packages/app/src/hooks/usePlaylistMetadata.ts`: Slim playlist metadata (`has_scratch`)
- `frontend/packages/app/src/components/TranscriptionMenu.tsx`: Bot dispatch/stop UI
- `frontend/packages/app/src/components/TranscriptPanel.tsx`: Segment display UI
- `frontend/packages/app/src/contexts/EventContext.tsx`: WebSocket connection provider

**How it works:**

1. The `EventProvider` context creates a `DNAEventClient` and connects to the backend WebSocket at `/ws` on mount.
2. The app resolves a DNA `sessionId` (explicit session UI, or `POST /sessions/ensure-for-playlist` when sessions are disabled).
3. The `useTranscription({ sessionId, playlistId })` hook manages bot state. When the user enters a meeting URL:
   - `parseMeetingUrl()` extracts the `platform`, `meetingId` and any passcode embedded in the link (Zoom `?pwd=`), using the per-platform descriptors in `MEETING_PLATFORMS`
   - `dispatchBot()` sends a `POST /sessions/{session_id}/transcription/bot` via `apiHandler`
   - An optimistic local bot session is created with `status: "joining"`
   - On success the bot session is updated with the server response and the DNA session cache is invalidated
4. The hook subscribes to `bot.status_changed` events via `eventClient.subscribe()` and updates React state on each status change.
5. The `useSegments` hook subscribes to `segment.created` and `segment.updated` events, filtering by `playlistId` and `versionId`, and updates the React Query cache.
6. When the user stops transcription, `stopBot()` calls `DELETE /sessions/{session_id}/transcription/bot`.

**State management:**
- **React Query (TanStack Query)** for server state (DNA session, bot status, segments, playlist metadata)
- **Local state** (`useState`) for the current `BotSession`
- **WebSocket events** update the React Query cache in real time

### Layer 2: API (FastAPI)

The API layer exposes REST endpoints and the WebSocket endpoint. It orchestrates the dispatch flow but delegates transcription processing to the service layer.

**Key File:** `backend/src/main.py`

**Endpoints:**

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/sessions/{session_id}/transcription/bot` | Dispatch a bot for a DNA session |
| `DELETE` | `/sessions/{session_id}/transcription/bot` | Stop the session's bot |
| `GET` | `/sessions/{session_id}/transcription/bot/status` | Get current bot status |
| `PUT` | `/sessions/{session_id}/transcription` | Pause/resume or clear meeting fields on the session |
| `GET` | `/transcription/transcript/{platform}/{meeting_id}` | Get full transcript |
| `GET` | `/transcription/segments/{playlist_id}/{version_id}` | Get stored segments |
| `WS` | `/ws` | Real-time event streaming |

**Dispatch flow in the API layer:**
1. Validate the `DispatchBotRequest` and load the DNA session
2. Call `transcription_provider.dispatch_bot()` → Vexa REST API
3. Receive `BotSession` with `vexa_meeting_id`
4. Update the DNA session in MongoDB with `vexa_meeting_id`, `meeting_id`, `platform`
5. Call `transcription_service.subscribe_to_meeting(platform, meeting_id, session_id)` to start receiving WebSocket events
6. Publish `bot.status_changed` event with status `"joining"`
7. Return `BotSession` (HTTP 201)

**WebSocket endpoint:**
The `/ws` endpoint accepts WebSocket connections, registers them with the `WebSocketManager`, and keeps them alive. The server sends events to clients but does not currently process incoming client messages (the connection is kept alive with `receive_text()` in a loop).

### Layer 3: Service (TranscriptionService)

This is where transcription logic lives. It takes what the Vexa provider sends, stores it, and publishes events.

**Key File:** `backend/src/dna/transcription_service.py`

**Responsibilities:**
- Manage the set of subscribed meetings (`_subscribed_meetings`)
- Maintain the mapping from `platform:meeting_id` to DNA session id (`_meeting_to_session`)
- Route segments to the session's current `in_review_playlist_id` / `in_review_version_id`
- Process raw Vexa events into stored segments
- Enforce pause/resume filtering from the session document
- Publish domain events
- Recover subscriptions on startup

**Internal state:**
```
_subscribed_meetings: set[str]               # e.g. {"google_meet:abc-def-ghi"}
_meeting_to_session: dict[str, str]          # e.g. {"google_meet:abc-def-ghi": "67f0…"}
```

**Key methods:**

| Method | Purpose |
|--------|---------|
| `init_providers()` | Lazy-initialize the transcription provider, storage provider, and event publisher |
| `subscribe_to_meeting(platform, meeting_id, session_id)` | Register a meeting subscription bound to a DNA session and connect to the Vexa WebSocket |
| `_on_vexa_event(event_type, payload)` | Callback invoked by the Vexa provider for every WebSocket message. Routes to `on_transcription_updated()` or publishes status/completion events |
| `on_transcription_updated(payload)` | Look up the DNA session by `meeting_id`; if not paused and in-review is set, store + broadcast |
| `on_transcription_completed(payload)` | Clean up subscription state and unsubscribe from Vexa |
| `resubscribe_to_active_meetings()` | Recovery on startup: query Vexa for active bots, restore session mappings, resubscribe |
| `close()` | Tear down provider connections and clear state |

### Layer 4: Transcription Provider (VexaTranscriptionProvider)

This layer is whichever provider the meeting mode selects. Described here is the Vexa provider, which handles both REST API calls and the persistent WebSocket connection. The in-room provider, `WhisperLiveKitTranscriptionProvider`, is covered in [In-room data flow](#in-room-data-flow), and [Writing a Transcription Provider](#writing-a-transcription-provider) explains what the two share.

**Key Files:**
- `backend/src/dna/transcription_providers/transcription_provider_base.py`: Abstract base class
- `backend/src/dna/transcription_providers/vexa.py`: Vexa implementation

Zoom bots use Vexa's web-client join path (the default since Vexa v0.10.4), so
the Vexa deployment needs no Zoom SDK credentials. See `_zoom_join_url()` in
`vexa.py` for how the join link and passcode are sent.

**REST operations (via `httpx.AsyncClient`):**

| Vexa Endpoint | Provider Method | Description |
|---------------|-----------------|-------------|
| `POST /bots` | `dispatch_bot()` | Send a bot to join a meeting |
| `DELETE /bots/{platform}/{meeting_id}` | `stop_bot()` | Remove a bot from a meeting |
| `GET /meetings` | `get_bot_status()` | Poll for bot status |
| `GET /transcripts/{platform}/{meeting_id}` | `get_transcript()` | Fetch the full transcript |
| `GET /bots/status` | `get_active_bots()` | List running bots (for recovery) |

**WebSocket operations (via `websockets`):**

The provider maintains a single persistent WebSocket connection to Vexa at `wss://{vexa_host}/ws?api_key={key}`. All meeting subscriptions are multiplexed over this one connection.

**Outgoing messages:**
```json
{"action": "subscribe", "meetings": [{"platform": "google_meet", "native_id": "abc-def-ghi"}]}
{"action": "unsubscribe", "meetings": [{"platform": "google_meet", "native_id": "abc-def-ghi"}]}
```

**Incoming messages and handling:**

| Vexa Message Type | Handler Action |
|-------------------|----------------|
| `subscribed` | Map Vexa internal meeting IDs to `platform:native_id` keys via `_meeting_id_to_key`. Clear pending subscriptions. |
| `transcript.mutable` | Look up the `platform:native_id` from the internal meeting ID, invoke the `on_event` callback with `"transcript.updated"` and the segment data. |
| `meeting.status` | Map the Vexa status string to an internal status via `VEXA_STATUS_MAP`, invoke the callback with `"bot.status_changed"`. |
| `error` | Log the error. |
| `pong` | Ignored (keep-alive response). |

**Vexa Status Mapping:**

| Vexa Status | Internal Status |
|-------------|-----------------|
| `requested` | `joining` |
| `joining` | `joining` |
| `awaiting_admission` | `waiting_room` |
| `active` | `in_call` |
| `in_call` | `in_call` |
| `transcribing` | `transcribing` |
| `recording` | `transcribing` |
| `failed` | `failed` |
| `stopped` | `stopped` |
| `completed` | `completed` |
| `ended` | `completed` |

**Internal ID mapping:**

Vexa uses numeric internal meeting IDs in WebSocket messages, but DNA uses `platform:native_meeting_id` as the canonical key. The provider maintains `_meeting_id_to_key: dict[int, str]` which is populated from:
1. The `subscribed` response (maps returned IDs to pending subscription keys)
2. The `meeting.status` events (extracts platform and native_id from the meeting info)
3. Explicit registration via `register_meeting_id_mapping()` during recovery

### Layer 5: Storage (MongoDBStorageProvider)

Handles all persistence for DNA sessions, slim playlist metadata, and transcript segments.

**Key Files:**
- `backend/src/dna/storage_providers/storage_provider_base.py`: Abstract base class
- `backend/src/dna/storage_providers/mongodb.py`: MongoDB implementation

**Collections:**

| Collection | Purpose | Key Operations |
|------------|---------|----------------|
| `sessions` | DNA session source of truth for playlist links, in-review, and meeting/transcription state | `get_session()`, `get_session_by_meeting_id()`, `create_session()`, `update_session()` |
| `playlist_metadata` | Playlist-local flags only (`has_scratch`) | `get_playlist_metadata()`, `upsert_playlist_metadata()` |
| `segments` | Stores transcript segments | `upsert_segment()`, `get_segments()` |

**`upsert_segment()` behavior:**
- Uses `segment_id` as the unique key
- If a segment with the same `segment_id` exists, updates `text`, `speaker`, `absolute_end_time`, `vexa_updated_at`, and `updated_at`
- Returns `(StoredSegment, is_new: bool)` so the caller knows whether to emit `segment.created` or `segment.updated`

### Layer 6: Event System (EventPublisher + WebSocketManager)

The glue that connects backend processing to the frontend in real time.

**Key File:** `backend/src/dna/events/event_publisher.py`

```
┌────────────────────────────────────────────────────────────────┐
│                         EventPublisher                         │
├────────────────────────────────────────────────────────────────┤
│  subscribe(event_type, callback)  → unsubscribe function       │
│  subscribe_all(callback)          → unsubscribe function       │
│  publish(event_type, payload)     → broadcasts to:             │
│     ├── Internal subscribers (in-memory callbacks)             │
│     └── WebSocket clients (via WebSocketManager)               │
├────────────────────────────────────────────────────────────────┤
│                       WebSocketManager                         │
├────────────────────────────────────────────────────────────────┤
│  connect(websocket)     → Accept and register client           │
│  disconnect(websocket)  → Remove client from registry          │
│  broadcast(message)     → Send JSON to all connected clients   │
│  connection_count       → Number of active connections         │
└────────────────────────────────────────────────────────────────┘
```

**Broadcast flow:**
1. `publish()` is called with an `EventType` and a payload dict
2. All registered in-memory callbacks for that event type are invoked sequentially
3. All global subscribers (registered via `subscribe_all()`) are invoked
4. The `WebSocketManager` serializes `{"type": event_type, "payload": payload}` to JSON and sends it to every connected WebSocket client
5. Any client that fails to receive the message is automatically removed from the connection set

---

## Bot Lifecycle Management

### Bot States

The bot progresses through a defined set of states during its lifecycle:

```python
class BotStatusEnum(str, Enum):
    IDLE = "idle"
    JOINING = "joining"
    WAITING_ROOM = "waiting_room"
    IN_CALL = "in_call"
    TRANSCRIBING = "transcribing"
    FAILED = "failed"
    STOPPED = "stopped"
    COMPLETED = "completed"
```

### State Machine

```
                    ┌──────────────────────────────────────────────┐
                    │                                              │
                    ▼                                              │
    ┌──────┐   ┌─────────┐   ┌──────────────┐   ┌─────────┐   ┌─────────────┐
    │ idle │──▶│ joining │──▶│ waiting_room │──▶│ in_call │──▶│transcribing │
    └──────┘   └─────────┘   └──────────────┘   └─────────┘   └─────────────┘
                    │              │                  │              │
                    │              │                  │              │
                    ▼              ▼                  ▼              ▼
               ┌────────┐   ┌────────┐          ┌────────┐    ┌───────────┐
               │ failed │   │ failed │          │stopped │    │ completed │
               └────────┘   └────────┘          └────────┘    └───────────┘
```

### State Descriptions

| State | Description | Triggered By |
|-------|-------------|--------------|
| `idle` | No bot is active. The default/initial state. | Bot not dispatched, or session cleared. |
| `joining` | Bot has been dispatched and is attempting to join the meeting. | `POST /sessions/{session_id}/transcription/bot` response. Vexa statuses `requested` and `joining` map here. |
| `waiting_room` | Bot is in the meeting's waiting/lobby room, awaiting admission by a meeting participant. | Vexa status `awaiting_admission`. A toast notification is shown to the user. |
| `in_call` | Bot has joined the meeting but transcription has not started yet. | Vexa statuses `active` and `in_call`. The waiting room toast is dismissed. |
| `transcribing` | Bot is actively transcribing audio. Segments are being received and stored. | Vexa statuses `transcribing` and `recording`. |
| `failed` | An error occurred. The bot could not join or encountered an unrecoverable error. | Vexa status `failed`. Triggers `transcription.error` event. |
| `stopped` | The user manually stopped the bot. | User calls `DELETE /sessions/{session_id}/transcription/bot`. Triggers `transcription.error` event (terminal state). |
| `completed` | The meeting ended naturally and transcription is finished. | Vexa statuses `completed` and `ended`. Triggers `transcription.completed` event. |

### Lifecycle: Dispatch (Start)

```mermaid
sequenceDiagram
    participant User
    participant UI as Frontend
    participant API as DNA API
    participant Vexa as Vexa Service
    participant TS as TranscriptionService
    participant Mongo as MongoDB
    participant WSM as WebSocket Manager

    User->>UI: Enter meeting URL, click Start
    UI->>UI: parseMeetingUrl() → {platform, meetingId}
    UI->>UI: Optimistic update: botSession.status = "joining"
    UI->>API: POST /sessions/{session_id}/transcription/bot {platform, meeting_id}
    API->>Vexa: POST /bots {platform, native_meeting_id}
    Vexa-->>API: 201 {meeting_id: 123}
    API->>Mongo: update DNA session meeting fields
    API->>TS: subscribe_to_meeting(platform, meeting_id, session_id)
    TS->>TS: Store meeting_key → session_id mapping
    TS->>Vexa: WebSocket: {"action": "subscribe", "meetings": [...]}
    Vexa-->>TS: {"type": "subscribed", "meetings": [123]}
    TS->>TS: Map internal ID 123 → "platform:meeting_id"
    API->>WSM: publish(BOT_STATUS_CHANGED, {status: "joining"})
    WSM->>UI: {"type": "bot.status_changed", "payload": {status: "joining"}}
    API-->>UI: 201 BotSession
```

### Lifecycle: Active Transcription

```mermaid
sequenceDiagram
    participant Vexa as Vexa Service
    participant VTP as VexaProvider
    participant TS as TranscriptionService
    participant Mongo as MongoDB
    participant EP as EventPublisher
    participant UI as Frontend

    loop Every few seconds
        Vexa->>VTP: {"type": "meeting.status", "payload": {"status": "transcribing"}}
        VTP->>VTP: Map Vexa status → internal status
        VTP->>TS: callback("bot.status_changed", {status: "transcribing"})
        TS->>EP: publish(BOT_STATUS_CHANGED, {...})
        EP->>UI: {"type": "bot.status_changed", "payload": {status: "transcribing"}}
    end

    loop Real-time transcript stream
        Vexa->>VTP: {"type": "transcript.mutable", "meeting": {"id": 123}, "payload": {"segments": [...]}}
        VTP->>VTP: Resolve internal ID 123 → "google_meet:abc-def-ghi"
        VTP->>TS: callback("transcript.updated", {platform, meeting_id, segments})
        TS->>EP: publish(TRANSCRIPTION_UPDATED, {segments}) [internal only]
        TS->>TS: on_transcription_updated()
        TS->>Mongo: get_session_by_meeting_id(meeting_id)
        Note over TS: Use session in_review playlist/version if not paused

        loop For each segment
            TS->>TS: Validate text and absolute_start_time
            TS->>TS: generate_segment_id(playlist_id, version_id, absolute_start_time)
            TS->>Mongo: upsert_segment(playlist_id, version_id, segment_id, data)
            Mongo-->>TS: (stored_segment, is_new)
            TS->>EP: publish(SEGMENT_CREATED or SEGMENT_UPDATED, {...})
            EP->>UI: {"type": "segment.created", "payload": {...}}
        end
    end
```

### Lifecycle: Stop (User-Initiated)

```mermaid
sequenceDiagram
    participant User
    participant UI as Frontend
    participant API as DNA API
    participant Vexa as Vexa Service
    participant TS as TranscriptionService
    participant EP as EventPublisher

    User->>UI: Click Stop
    UI->>API: DELETE /sessions/{session_id}/transcription/bot
    API->>EP: publish(BOT_STATUS_CHANGED, {status: "stopping"})
    API->>Vexa: DELETE /bots/{platform}/{meeting_id}
    Vexa-->>API: 200
    API-->>UI: 200 true
    UI->>UI: Set botSession.status = "stopped"
```

### Lifecycle: Completion (Meeting Ends)

```mermaid
sequenceDiagram
    participant Vexa as Vexa Service
    participant VTP as VexaProvider
    participant TS as TranscriptionService
    participant EP as EventPublisher
    participant UI as Frontend

    Vexa->>VTP: {"type": "meeting.status", "payload": {"status": "completed"}}
    VTP->>TS: callback("bot.status_changed", {status: "completed"})
    TS->>EP: publish(BOT_STATUS_CHANGED, {status: "completed"})
    TS->>EP: publish(TRANSCRIPTION_COMPLETED, {platform, meeting_id})
    TS->>TS: on_transcription_completed()
    TS->>TS: Remove from _subscribed_meetings
    TS->>TS: Remove from _meeting_to_session
    TS->>VTP: unsubscribe_from_meeting(platform, meeting_id)
    VTP->>Vexa: WebSocket: {"action": "unsubscribe", ...}
    EP->>UI: {"type": "transcription.completed", ...}
```

### Lifecycle: Failure

When Vexa reports a `failed` status:
1. The `VexaTranscriptionProvider` maps the Vexa status to `"failed"`
2. `TranscriptionService._on_vexa_event()` publishes `BOT_STATUS_CHANGED` with `status: "failed"`
3. Since `"failed"` is a terminal status, it also publishes `TRANSCRIPTION_ERROR`
4. `on_transcription_completed()` is called to clean up subscription state
5. The frontend receives the events and updates the UI accordingly

### Frontend Lifecycle Behaviors

The `useTranscription` hook implements several UX behaviors tied to status transitions:

- **Optimistic joining:** When `dispatchBot()` is called, a local bot session is created immediately with `status: "joining"` before the API responds.
- **Waiting room toast:** When status transitions to `waiting_room`, a warning toast is shown: *"The transcription agent is waiting to be admitted to the call."* The toast is automatically dismissed when status moves to `in_call` or `transcribing`.
- **Recovery detection:** On mount, if the DNA session has a `meeting_id` and `platform` but no local bot session exists, the hook fetches the bot status from `GET /sessions/{session_id}/transcription/bot/status`. If the status is active, it creates a local bot session to resume the UI state.
- **Event-driven updates:** The hook subscribes to `bot.status_changed` events and matches them by `session_id` or `platform + meeting_id`.

---

## Event System

### Event Type Definitions

All events are defined in `backend/src/dna/events/event_types.py`:

```python
class EventType(str, Enum):
    TRANSCRIPTION_COMPLETED = "transcription.completed"
    TRANSCRIPTION_ERROR = "transcription.error"
    BOT_STATUS_CHANGED = "bot.status_changed"
    SESSION_IN_REVIEW_CHANGED = "session.in_review_changed"
```

In-review state lives on the DNA session; clients listen for `session.in_review_changed`.

### Complete Event Reference

#### `bot.status_changed`

Emitted whenever the bot's status changes throughout its lifecycle.

| Property | Details |
|----------|---------|
| **Publisher** | API layer (on dispatch/stop), `TranscriptionService._on_vexa_event()` (on Vexa status updates), `resubscribe_to_active_meetings()` (on recovery) |
| **Consumer** | Frontend `useTranscription` hook via `eventClient.subscribe('bot.status_changed', ...)` |
| **Trigger** | Vexa `meeting.status` WebSocket message, API dispatch/stop calls, recovery resubscription |
| **Payload** | `{platform: string, meeting_id: string, playlist_id?: string, status: string, recovered?: boolean, timestamp?: string}` |
| **Downstream effects** | Frontend updates `BotSession` state; React Query cache for `['botStatus', platform, meetingId]` is updated; toast notifications for `waiting_room` status |

#### `segment.created`

Emitted when a new transcript segment is persisted for the first time.

| Property | Details |
|----------|---------|
| **Publisher** | `TranscriptionService.on_transcription_updated()` when `upsert_segment()` returns `is_new=True` |
| **Consumer** | Frontend `useSegments` hook via `eventClient.subscribeToSegmentEvents()` |
| **Trigger** | A new Vexa `transcript.mutable` segment with a `segment_id` not yet in MongoDB |
| **Payload** | `{segment_id: string, playlist_id: string, version_id: string, text: string, speaker: string, absolute_start_time: string, absolute_end_time: string}` |
| **Downstream effects** | Frontend appends the segment to the displayed transcript list |

#### `segment.updated`

Emitted when an existing segment's text or speaker is updated.

| Property | Details |
|----------|---------|
| **Publisher** | `TranscriptionService.on_transcription_updated()` when `upsert_segment()` returns `is_new=False` |
| **Consumer** | Frontend `useSegments` hook via `eventClient.subscribeToSegmentEvents()` |
| **Trigger** | A Vexa `transcript.mutable` segment with the same `segment_id` as an existing MongoDB document (the segment's text or speaker was refined by Vexa) |
| **Payload** | Same as `segment.created` |
| **Downstream effects** | Frontend replaces the matching segment in the transcript list |

#### `transcription.completed`

Emitted when a meeting ends naturally and transcription is finished.

| Property | Details |
|----------|---------|
| **Publisher** | `TranscriptionService._on_vexa_event()` when status is `"completed"` |
| **Consumer** | Frontend (via WebSocket broadcast) |
| **Trigger** | Vexa `meeting.status` with status `completed` or `ended` |
| **Payload** | `{platform: string, meeting_id: string, status: string, timestamp?: string}` |
| **Downstream effects** | `on_transcription_completed()` cleans up subscriptions and mappings. Frontend can finalize the transcript view. |

#### `transcription.error`

Emitted when a transcription session terminates due to failure or manual stop.

| Property | Details |
|----------|---------|
| **Publisher** | `TranscriptionService._on_vexa_event()` when status is `"failed"` or `"stopped"` |
| **Consumer** | Frontend (via WebSocket broadcast) |
| **Trigger** | Vexa `meeting.status` with status `failed` or `stopped` |
| **Payload** | `{platform: string, meeting_id: string, status: string, timestamp?: string}` |
| **Downstream effects** | Same cleanup as `transcription.completed`. Frontend can show error state. |

#### `transcription.updated` (Internal Only)

An internal event not broadcast to the frontend. Used to signal that raw transcript data has arrived.

| Property | Details |
|----------|---------|
| **Publisher** | `TranscriptionService._on_vexa_event()` when event type is `"transcript.updated"` |
| **Consumer** | Internal subscribers only |
| **Trigger** | Vexa `transcript.mutable` WebSocket message |
| **Payload** | `{platform: string, meeting_id: string, segments: list, payload: dict}` |
| **Downstream effects** | `on_transcription_updated()` is called to process and persist segments |

#### `playlist.updated`

Emitted when playlist metadata changes.

| Property | Details |
|----------|---------|
| **Publisher** | API layer when playlist metadata is modified |
| **Consumer** | Frontend `usePlaylistMetadata` hook |
| **Payload** | Playlist metadata fields |

#### `version.updated`

Emitted when version data changes.

| Property | Details |
|----------|---------|
| **Publisher** | API layer when version data is modified |
| **Consumer** | Frontend |
| **Payload** | Version fields |

#### `draft_note.updated`

Emitted when a draft note is updated.

| Property | Details |
|----------|---------|
| **Publisher** | API layer |
| **Consumer** | Frontend |
| **Payload** | Draft note fields |

### Event Interconnections

How events chain together during a transcription session:

```
Vexa WebSocket Messages          Internal Events              Frontend Events
═══════════════════════          ═══════════════              ═══════════════

meeting.status ──────────┐
  (awaiting_admission)   │
                         ├──▶ BOT_STATUS_CHANGED ──────────▶ bot.status_changed
meeting.status ──────────┘       (waiting_room)                (waiting_room)
  (active)                                                        │
                                                                  ▼
                                                            [Toast shown]

meeting.status ──────────────▶ BOT_STATUS_CHANGED ──────────▶ bot.status_changed
  (transcribing)                  (transcribing)                (transcribing)
                                                                  │
                                                                  ▼
                                                            [Toast dismissed]

transcript.mutable ──────────▶ TRANSCRIPTION_UPDATED ──┐
                                  (internal)            │
                                                        ├──▶ SEGMENT_CREATED ──▶ segment.created
                                                        │    (per new segment)
                                                        │
                                                        └──▶ SEGMENT_UPDATED ──▶ segment.updated
                                                             (per existing segment)

meeting.status ──────────────▶ BOT_STATUS_CHANGED ──────────▶ bot.status_changed
  (completed)                    (completed)                    (completed)
         │                                                         │
         └───────────────────▶ TRANSCRIPTION_COMPLETED ─────▶ transcription.completed
                                                                   │
                                                                   ▼
                                                            [Cleanup subscriptions]

meeting.status ──────────────▶ BOT_STATUS_CHANGED ──────────▶ bot.status_changed
  (failed)                       (failed)                       (failed)
         │                                                         │
         └───────────────────▶ TRANSCRIPTION_ERROR ─────────▶ transcription.error
                                                                   │
                                                                   ▼
                                                            [Cleanup subscriptions]
```

### Vexa WebSocket Messages (External)

These messages come from Vexa. They are not DNA's own events:

| Vexa Message | DNA Handling | Emitted DNA Events |
|--------------|--------------|-------------------|
| `subscribed` | Maps internal meeting IDs to `platform:native_id` keys. Clears pending subscriptions. | None |
| `transcript.mutable` | Resolves meeting key, extracts segments, invokes callback. | `transcription.updated` (internal) → `segment.created` / `segment.updated` |
| `meeting.status` | Maps Vexa status to internal status, invokes callback. | `bot.status_changed`, and optionally `transcription.completed` or `transcription.error` |
| `error` | Logged. | None |
| `pong` | Ignored. | None |

### WebSocket Message Format

All events broadcast to the frontend follow this JSON format:

```json
{
  "type": "<event_type>",
  "payload": { ... }
}
```

**Example payloads:**

`bot.status_changed`:
```json
{
  "type": "bot.status_changed",
  "payload": {
    "platform": "google_meet",
    "meeting_id": "abc-def-ghi",
    "playlist_id": "42",
    "status": "transcribing",
    "recovered": false
  }
}
```

`segment.created`:
```json
{
  "type": "segment.created",
  "payload": {
    "segment_id": "a3f2b1c4d5e6f7a8",
    "playlist_id": "42",
    "version_id": "5",
    "text": "Hello, this is a test.",
    "speaker": "John Doe",
    "absolute_start_time": "2026-01-23T04:00:00.000Z",
    "absolute_end_time": "2026-01-23T04:00:05.000Z"
  }
}
```

`transcription.completed`:
```json
{
  "type": "transcription.completed",
  "payload": {
    "platform": "google_meet",
    "meeting_id": "abc-def-ghi",
    "status": "completed"
  }
}
```

### Frontend Event Subscriptions

The `DNAEventClient` provides typed subscription helpers:

| Method | Events Subscribed | Filter Options | Used By |
|--------|-------------------|----------------|---------|
| `subscribe(eventType, callback)` | Single event type | None (manual filtering) | `useTranscription` |
| `subscribeMultiple(eventTypes, callback)` | Multiple event types | None | Internal |
| `subscribeToSegmentEvents(callback, filter?)` | `segment.created`, `segment.updated` | `{playlistId?, versionId?}` | `useSegments` |
| `subscribeToBotStatusEvents(callback, filter?)` | `bot.status_changed` | `{platform?, meetingId?}` | Available for direct use |
| `onConnectionStateChange(callback)` | Connection state changes | None | `EventContext` |

---

## Data Flow

### Segment Processing Pipeline

When a `transcript.mutable` message arrives from Vexa, the `TranscriptionService.on_transcription_updated()` method processes it through several validation gates:

```
transcript.mutable arrives
        │
        ▼
┌──────────────────────────────┐
│ 1. Extract platform,         │
│    meeting_id, segments      │
│    from payload              │
└──────────────┬───────────────┘
               │
        ┌──────▼──────┐
        │ Has segments?│──No──▶ Return (debug log)
        └──────┬──────┘
               │ Yes
        ┌──────▼───────────────┐
        │ 2. Lookup playlist_id │
        │    from meeting_key   │
        │    mapping            │
        └──────┬───────────────┘
               │
        ┌──────▼──────────────┐
        │ Found playlist_id?  │──No──▶ Log warning, return
        └──────┬──────────────┘
               │ Yes
        ┌──────▼──────────────────────┐
        │ 3. Get playlist metadata     │
        │    from storage              │
        └──────┬──────────────────────┘
               │
        ┌──────▼────────────────────┐
        │ Has in_review version_id? │──No──▶ Log warning, return
        └──────┬────────────────────┘
               │ Yes
        ┌──────▼──────────────────┐
        │ 4. Is transcription     │
        │    paused?              │──Yes──▶ Log debug, return
        └──────┬──────────────────┘
               │ No
               ▼
        ┌──────────────────────────┐
        │ 5. For each segment:     │
        │                          │
        │  a. Has text? Has        │
        │     absolute_start_time? │──No──▶ Skip segment
        │                          │
        │  b. If resumed_at set:   │
        │     Is segment_time >=   │
        │     resumed_at?          │──No──▶ Skip segment
        │                          │
        │  c. Generate segment_id  │
        │     = SHA256(playlist_id │
        │     :version_id          │
        │     :absolute_start_time)│
        │     [:16]                │
        │                          │
        │  d. Upsert to MongoDB    │
        │                          │
        │  e. Publish              │
        │     SEGMENT_CREATED or   │
        │     SEGMENT_UPDATED      │
        └──────────────────────────┘
```

### Segment ID Generation

Segments are uniquely identified by a deterministic hash:

```python
segment_id = SHA256(f"{playlist_id}:{version_id}:{absolute_start_time}")[:16]
```

The speaker is left out of the hash on purpose. Vexa can reassign speakers as it refines the transcript, and a hash of only the start time means a change to the same moment updates the existing segment. As a result:

- The same moment of audio always produces the same `segment_id`, so upserts are idempotent
- If Vexa changes the speaker for a moment, the segment is updated, not duplicated
- There are no sequence counters or shared ID generators to coordinate

---

## Pause and Resume

The pipeline supports pausing and resuming segment storage without stopping the bot. The bot stays in the meeting and keeps receiving transcripts. DNA just stops storing them.

### How Pause Works

1. The frontend updates the DNA session via `PUT /sessions/{session_id}/transcription` with `transcription_paused: true`
2. `TranscriptionService.on_transcription_updated()` checks `session.transcription_paused` on every incoming batch
3. When paused, the method returns immediately without processing or storing any segments
4. The bot still receives `transcript.mutable` messages from Vexa, and they are discarded

### How Resume Works

1. The frontend updates the DNA session with `transcription_paused: false` and the backend sets `transcription_resumed_at` to the current UTC time
2. On the next `transcript.mutable` batch, the pause check passes
3. Any segment whose `absolute_start_time` is before `transcription_resumed_at` is still discarded
4. Vexa may resend older segments in the mutable transcript, and this filter stops the paused period from being replayed

### Resume Timestamp Filtering

```python
if resumed_at is not None:
    segment_time = datetime.fromisoformat(absolute_start_time.replace("Z", "+00:00"))
    if segment_time < resumed_at:
        continue  # Skip segment from before resume
```

### State Transitions

```
Normal (transcription_paused=False, resumed_at=None)
    │
    ▼ [User pauses]
Paused (transcription_paused=True, resumed_at=None)
    │  Segments are discarded
    ▼ [User resumes]
Resumed (transcription_paused=False, resumed_at=<now>)
    │  Segments before resumed_at are discarded
    │  Segments after resumed_at are stored
    ▼ [New transcription session starts]
Normal (transcription_paused=False, resumed_at=None)
    │  clear_resumed_at is used when starting a new session
```

---

## Recovery Mechanisms

### Backend Restart Recovery

When the backend restarts mid-meeting, it must restore its in-memory state and reconnect to Vexa. This is handled by `TranscriptionService.resubscribe_to_active_meetings()`, which runs at startup.

```mermaid
flowchart TD
    A[Backend Starts] --> B[Initialize TranscriptionService]
    B --> C[Call resubscribe_to_active_meetings]
    C --> D[GET /bots/status from Vexa]
    D --> E{Any active bots?}
    E -->|No| F[Continue normal operation]
    E -->|Yes| G[For each active bot]

    G --> H{Status = completed/failed/stopped?}
    H -->|Yes| I[Skip bot]
    H -->|No| J[Lookup DNA session by meeting_id]

    J --> K{Found session?}
    K -->|No| L[Log warning, skip]
    K -->|Yes| M[Restore vexa_meeting_id mapping]

    M --> N[Restore meeting_key → session_id mapping]
    N --> O[Subscribe to Vexa WebSocket]
    O --> P[Publish bot.status_changed with recovered=true]
    P --> G
```

**Recovery steps in detail:**
1. Query Vexa `GET /bots/status` to get all running bots
2. For each active bot (status not in `completed`, `failed`, `stopped`):
   a. Look up the DNA session by `meeting_id` in MongoDB
   b. Restore `_meeting_to_session` mapping (`meeting_key → session_id`)
   c. Register `_meeting_id_to_key` mapping (`vexa_meeting_id → meeting_key`) in the provider
   d. Call `subscribe_to_meeting()` to reconnect the WebSocket subscription
   e. Publish `bot.status_changed` with `recovered: true` so the frontend knows the backend recovered

### Frontend Reconnection

The `DNAEventClient` handles WebSocket disconnections automatically:
- On disconnect, it schedules a reconnection attempt after a configurable delay (default: 5 seconds)
- The `shouldReconnect` flag prevents reconnection after explicit `disconnect()` calls
- Connection state changes are broadcast to all registered `onConnectionStateChange` callbacks

### Internal Meeting ID Mapping Recovery

The `vexa_meeting_id → platform:native_id` mapping is critical for routing transcript messages. It is restored from:
1. DNA session `vexa_meeting_id` stored in MongoDB
2. Vexa bot status response (fallback: `meeting_id` or `id` field)
3. At runtime: `subscribed` confirmation and `meeting.status` messages

### Vexa WebSocket Drops

If the backend's socket to Vexa drops while it is running, the provider
reconnects after 0.5, 2 and 5 seconds and subscribes the new connection to
the meetings the old one had. If every attempt fails it stops; the next
`subscribe_to_meeting()` call opens a new socket and restores the earlier
subscriptions with it. See
[Writing a Transcription Provider](#writing-a-transcription-provider).

---

## Data Models

### Session

DNA-owned review session. Source of truth for playlist links, in-review, and transcription.

```python
class Session(BaseModel):
    id: str                                  # MongoDB _id
    external_id: str | None                  # External catalog id; null for implicit sessions
    project_id: str
    name: str | None
    playlist_ids: list[str]                  # Linked playlists, in link order
    in_review_playlist_id: str | None        # Playlist that holds in-review
    in_review_version_id: str | None         # Version currently in review (segments target this)
    in_review_pinned: bool                   # Pin blocks moves until unpinned
    meeting_id: str | None                   # Native meeting ID (e.g., "abc-def-ghi")
    platform: str | None                     # "google_meet", "teams" or "zoom"
    vexa_meeting_id: int | None              # Vexa's internal meeting ID (for WebSocket routing)
    transcription_paused: bool               # Whether segment storage is paused
    transcription_resumed_at: datetime | None
```

### PlaylistMetadata

Playlist-local metadata only. In-review and transcription live on `Session`.

```python
class PlaylistMetadata(BaseModel):
    id: str                                  # MongoDB _id
    playlist_id: str                         # Unique playlist identifier
    has_scratch: bool                        # Scratch tile for playlist-level notes
```

### PlaylistMetadataUpdate

```python
class PlaylistMetadataUpdate(BaseModel):
    has_scratch: bool | None
```

### StoredSegment

A persisted transcript segment in MongoDB.

```python
class StoredSegment(BaseModel):
    id: str                     # MongoDB _id
    segment_id: str             # Deterministic hash ID (16 hex chars)
    playlist_id: str
    version_id: str
    text: str                   # Transcript text content
    speaker: str | None         # Speaker name (may be reassigned by Vexa)
    language: str | None        # Language code (e.g., "en")
    absolute_start_time: str    # ISO 8601 UTC timestamp
    absolute_end_time: str      # ISO 8601 UTC timestamp
    vexa_updated_at: str | None # Vexa's timestamp for deduplication
    created_at: datetime        # When first stored
    updated_at: datetime        # When last updated
```

### StoredSegmentCreate

Input model for creating/updating a segment.

```python
class StoredSegmentCreate(BaseModel):
    text: str
    speaker: str | None
    language: str | None
    absolute_start_time: str
    absolute_end_time: str
    vexa_updated_at: str | None
```

### BotSession

Returned from the dispatch endpoint and used as the primary bot state in the frontend.

```python
class BotSession(BaseModel):
    platform: Platform          # "google_meet", "teams" or "zoom"
    meeting_id: str             # Native meeting ID
    playlist_id: str
    status: BotStatusEnum       # Current lifecycle state
    vexa_meeting_id: int | None # Vexa's internal meeting ID
    bot_name: str | None        # Custom bot display name
    language: str | None        # Transcription language
    created_at: datetime
    updated_at: datetime
```

### BotStatus

Lightweight status model returned from the status endpoint.

```python
class BotStatus(BaseModel):
    platform: Platform
    meeting_id: str
    status: BotStatusEnum
    message: str | None         # Human-readable status message
    updated_at: datetime
```

### DispatchBotRequest

Request body for dispatching a bot.

```python
class DispatchBotRequest(BaseModel):
    platform: Platform          # "google_meet", "teams" or "zoom"
    meeting_id: str             # Native meeting ID (Zoom: 9-11 digit numeric ID)
    playlist_id: str            # Playlist to associate with this meeting
    passcode: str | None        # Passcode for Teams or Zoom meetings
    bot_name: str | None        # Custom bot display name
    language: str | None        # Transcription language preference
    meeting_url: str | None     # Join link as pasted (sent for Zoom)
```

### Platform

```python
class Platform(str, Enum):
    GOOGLE_MEET = "google_meet"
    TEAMS = "teams"
    ZOOM = "zoom"
```

---

## API Reference

### POST /sessions/{session_id}/transcription/bot

Dispatch a transcription bot bound to a DNA session.

**Request:**
```json
{
  "platform": "google_meet",
  "meeting_id": "abc-def-ghi",
  "passcode": null,
  "bot_name": "DNA Bot",
  "language": "en"
}
```

**Response (201):**
```json
{
  "platform": "google_meet",
  "meeting_id": "abc-def-ghi",
  "playlist_id": "42",
  "status": "joining",
  "vexa_meeting_id": 123,
  "bot_name": "DNA Bot",
  "language": "en",
  "created_at": "2026-01-23T04:00:00Z",
  "updated_at": "2026-01-23T04:00:00Z"
}
```

### DELETE /sessions/{session_id}/transcription/bot

Stop the transcription bot for a DNA session and clear meeting fields.

**Response (200):** `true`

### GET /sessions/{session_id}/transcription/bot/status

Get the current status of the bot bound to a DNA session.

**Response (200):**
```json
{
  "platform": "google_meet",
  "meeting_id": "abc-def-ghi",
  "status": "transcribing",
  "message": "transcribing",
  "updated_at": "2026-01-23T04:05:00Z"
}
```

### GET /transcription/transcript/{platform}/{meeting_id}

Get the full transcript for a meeting from Vexa.

**Response (200):**
```json
{
  "platform": "google_meet",
  "meeting_id": "abc-def-ghi",
  "segments": [
    {
      "text": "Hello, this is a test.",
      "speaker": "John Doe",
      "start_time": 0.0,
      "end_time": 5.0,
      "timestamp": "2026-01-23T04:00:00Z"
    }
  ],
  "language": "en",
  "duration": 3600.0
}
```

### GET /transcription/segments/{playlist_id}/{version_id}

Get stored segments for a specific playlist version.

**Response (200):**
```json
[
  {
    "_id": "mongo_object_id",
    "segment_id": "a3f2b1c4d5e6f7a8",
    "playlist_id": "42",
    "version_id": "5",
    "text": "Hello, this is a test.",
    "speaker": "John Doe",
    "language": "en",
    "absolute_start_time": "2026-01-23T04:00:00.000Z",
    "absolute_end_time": "2026-01-23T04:00:05.000Z",
    "vexa_updated_at": "2026-01-23T04:00:05.000Z",
    "created_at": "2026-01-23T04:00:05Z",
    "updated_at": "2026-01-23T04:00:05Z"
  }
]
```

### WebSocket /ws

Connect to receive real-time events.

**Connection:**
```javascript
const ws = new WebSocket('ws://localhost:8000/ws');
ws.onmessage = (event) => {
  const { type, payload } = JSON.parse(event.data);
  console.log(type, payload);
};
```

---

## Configuration

### Backend Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `VEXA_API_URL` | `https://api.cloud.vexa.ai` | Vexa REST API base URL |
| `VEXA_API_KEY` | (required) | API key for Vexa authentication |
| `TRANSCRIPTION_PROVIDER` | `vexa` | Transcription provider type |
| `STORAGE_PROVIDER` | `mongodb` | Storage backend type |
| `MONGODB_URL` | `mongodb://localhost:27017` | MongoDB connection URL |
| `MONGODB_DB` | `dna` | MongoDB database name |

The Vexa WebSocket URL is derived from `VEXA_API_URL` automatically (`https://` → `wss://`, `http://` → `ws://`, appending `/ws`).

### Frontend Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `VITE_WS_URL` | `ws://localhost:8000/ws` | Backend WebSocket URL |
| `VITE_API_BASE_URL` | `http://localhost:8000` | Backend REST API URL |

---

## Testing

Tests cover the service, the providers and the WebSocket handling.

```bash
# Run all backend tests
make test

# Run transcription service tests only
pytest tests/test_transcription_service.py -v

# Run Vexa provider tests
pytest tests/providers/test_vexa_provider.py -v

# Run in-room (WhisperLiveKit) tests
pytest tests/test_whisperlivekit_provider.py tests/test_in_room_audio_endpoint.py tests/test_in_room_hotwords.py tests/test_meeting_mode.py -v
```

### Test Categories

| Category | File | Tests | Description |
|----------|------|-------|-------------|
| `TestSubscribeToMeeting` | `test_transcription_service.py` | 5 | Subscription registration, duplicate prevention, meeting key mapping |
| `TestOnTranscriptionUpdated` | `test_transcription_service.py` | 6 | Segment processing, pause/resume filtering, event publishing |
| `TestOnVexaEvent` | `test_transcription_service.py` | 4 | Event routing from Vexa events to internal events |
| `TestResubscribeToActiveMeetings` | `test_transcription_service.py` | 10 | Recovery logic: active bot detection, mapping restoration, resubscription |
| `TestSegmentIdGeneration` | `test_transcription_service.py` | 5 | Deterministic ID generation, collision avoidance |
| `TestTranscriptionServiceLifecycle` | `test_transcription_service.py` | — | Initialization and cleanup |
| `TestVexaTranscriptionProvider` | `test_vexa_provider.py` | — | Provider initialization, dispatch, status, transcript retrieval |
| `TestProviderWebSocket` | `test_transcription_provider_base.py` | — | The WebSocket helper both providers use: JSON messages, reconnecting, giving up |
| `TestWhisperLiveKitStream`, `TestLineMapper` | `test_whisperlivekit_provider.py` | — | In-room: the WhisperLiveKit connection, reconnects, and mapping its lines to segments |
| In-room endpoint | `test_in_room_audio_endpoint.py` | — | In-room: the audio socket, recordings that outlive a dropped connection, errors shown to the user |
| In-room hotwords | `test_in_room_hotwords.py` | — | In-room: glossary terms sent to the transcriber |
| Meeting mode | `test_meeting_mode.py` | — | Which mode and provider a session uses |

---

## Troubleshooting

### Common Issues

#### "Received transcript for unknown internal meeting ID"

**Cause:** A `transcript.mutable` message arrived with an internal meeting ID that has no mapping in `_meeting_id_to_key`.

**Solution:**
1. Ensure `vexa_meeting_id` is stored on the DNA session at dispatch time
2. Verify the `subscribed` response was received and processed before transcripts arrive
3. On restart, `resubscribe_to_active_meetings()` should restore the mapping from metadata

#### "No playlist metadata found for meeting"

**Cause:** No DNA session has this `meeting_id`. The bot was never associated with a session, or meeting fields were cleared.

**Solution:**
1. Ensure `POST /sessions/{session_id}/transcription/bot` wrote `meeting_id` onto the DNA session
2. On restart, verify `resubscribe_to_active_meetings()` finds the session via `get_session_by_meeting_id`

#### "Session … has no in_review playlist/version for meeting"

**Cause:** The DNA session that owns the meeting has `in_review_version_id` null or `transcription_paused` true.

**Solution:** Set in-review on the session via `PUT /sessions/{session_id}/in-review` (or the session UI). Segments route to the session's current `in_review_playlist_id` / `in_review_version_id`.

#### WebSocket not receiving events

**Cause:** Frontend client not connected to `/ws`, or the connection was lost.

**Diagnosis:**
1. Check `eventClient.isConnected` in the frontend
2. Check `WebSocketManager.connection_count` on the backend
3. Look for reconnection messages in the browser console: `[DNAEventClient] Reconnecting in 5000ms...`
4. Verify the backend is running on the expected host and port

#### Segments missing after resume

**Cause:** `transcription_resumed_at` is filtering out segments with start times before the resume timestamp.

**Solution:** This is expected behavior. Only segments whose `absolute_start_time >= transcription_resumed_at` are stored after a resume. Segments from the paused period are intentionally discarded.

### Debug Logging

Turn on debug logging to see each transcript batch being processed:

```python
import logging
logging.getLogger("dna.transcription_service").setLevel(logging.DEBUG)
logging.getLogger("dna.transcription_providers.vexa").setLevel(logging.DEBUG)
logging.getLogger("dna.events.event_publisher").setLevel(logging.DEBUG)
```

---

## Architecture Decision Records

### ADR-001: Segment ID Generation (Speaker Excluded)

**Decision:** Use `SHA256(playlist_id:version_id:absolute_start_time)[:16]`. The speaker is left out of the hash input on purpose.

**Rationale:**
- Vexa's mutable transcription can reassign speakers as it refines the transcript
- Including speaker would create duplicate segments when Vexa changes speaker attribution
- With only the start time, an update to the same moment produces the same `segment_id`, so it is a plain upsert
- Nothing has to be coordinated between components

### ADR-002: Store vexa_meeting_id in MongoDB

**Decision:** Persist Vexa's internal meeting ID in `playlist_metadata`.

**Rationale:**
- Required for service recovery after restart
- The `subscribed` WebSocket response provides the mapping, but it is transient
- In MongoDB the mapping survives a process restart

### ADR-003: Single WebSocket for Event Broadcasting

**Decision:** Use a native FastAPI WebSocket endpoint at `/ws` for real-time event broadcasting with no external message broker.

**Rationale:**
- No Redis or RabbitMQ to run
- Low latency, since nothing sits between the backend and the browser
- Enough for the current scale (a single backend process)
- A message broker can be added later if the backend needs to scale out

### ADR-004: Pause Without Stopping the Bot

**Decision:** Implement pause/resume as a metadata flag that controls segment storage, rather than stopping and restarting the bot.

**Rationale:**
- Stopping and restarting the bot is slow (joining a meeting takes time)
- The bot stays in the meeting during a pause, so resuming is instant
- `transcription_resumed_at` stops stale segments being replayed
- The only state is a boolean flag and an optional timestamp

---

## Publishing to the Production Tracking System

Tracked by issue #120. Off by default behind `DNA_ENABLE_TRANSCRIPT_PUBLISH=true`.

### Pipeline

```
POST /playlists/{playlist_id}/publish-transcript {version_id}
  -> storage.get_playlist_metadata(playlist_id)           # meeting_id, platform
  -> storage.get_segments_for_version(...)                # existing call
  -> build_transcript_payload(segments)                   # pure, dedupe + collapse
  -> storage.get_published_transcript(...)                # bookkeeping lookup
  -> prodtrack.publish_transcript(entity_type from env, ...)
       # create path: reads SHOTGRID_TRANSCRIPT_ENTITY
     / prodtrack.update_transcript(entity_type=existing.sg_entity_type, ...)
       # update path: honours the bookkeeping row, not the current env
  -> storage.upsert_published_transcript(...)
  -> { transcript_entity_id, outcome: created | updated | skipped }
```

### Linking notes to their transcript

Published notes point at their version's transcript row through the Note
field `sg_linked_transcript`. This lives entirely in the ShotGrid provider:
`publish_note` and `update_note` look the row up in ShotGrid
(`sg_version_in_review` is the version, newest first) and set the field in a
separate `update` as the script user. DNA's `published_transcripts`
bookkeeping is **not** consulted, so a link changed by hand in ShotGrid is
never contradicted by stale local data. Linking is best effort: no row, or no
field on the site, logs a warning and the note still publishes. The Publish
dialog publishes transcripts before notes so a same-click publish finds the
row.

Site setup: [ShotGrid Configuration Guide](SHOTGRID_SETUP.md#3-add-sg_linked_transcript-to-note).

### Collections touched

| Collection | Used for |
|------------|----------|
| `segments` | Source of the transcript body (read-only here) |
| `playlist_metadata` | Pulls `meeting_id` + `platform` |
| `published_transcripts` | Stores the SG entity ID and body_hash per `(playlist_id, version_id, meeting_id)` |

### ShotGrid side

Publishes a row into `SHOTGRID_TRANSCRIPT_ENTITY` (default `CustomEntity01`).
Site setup (entity, fields, permissions) is in the
[ShotGrid Configuration Guide](SHOTGRID_SETUP.md). Payload mapping:

| DNA field | ShotGrid field |
|-----------|----------------|
| `code` (auto) | `code` |
| `project_id` | `project` |
| `playlist_id` | `sg_playlist` |
| `version_id` | `sg_version_in_review` |
| `meeting_id` | `sg_meeting_id` |
| `meeting_date` | `sg_meeting_date` |
| `platform` | `sg_platform` |
| `body` | `sg_transcript_body` |

`sg_summary` is intentionally left blank in V1 so studio staff can fill it
on the ShotGrid side without the publisher overwriting it.

### ADR-005: Custom entity, not a ShotGrid Note

**Decision:** Transcripts live in a custom entity (configurable via
`SHOTGRID_TRANSCRIPT_ENTITY`), not as ShotGrid `Note` rows.

**Rationale:**
- Notes are tied to review addressings and read state; transcripts are
  reference material with different fields.
- Admins can restrict the custom-entity page per the mockup on #120
  without affecting Notes.
- The field shape (playlist link + multi-version link + `sg_platform`
  text + long `sg_transcript_body`) does not fit Note's schema.

### ADR-006: Idempotence via body_hash in MongoDB, not SG lookup

**Decision:** Track which `(playlist, version, meeting)` tuples have
been published in a local Mongo collection. Skip re-publish when the
new body_hash matches the stored one. The bookkeeping row also stores
`sg_entity_type`; the update path uses that value instead of the
current `SHOTGRID_TRANSCRIPT_ENTITY` env so studios can migrate to a
new custom-entity slot without breaking updates on already-published
rows.

**Rationale:**
- SG is not efficiently queryable for "has this been published before".
- The existing DraftNote publish path uses the same pattern
  (`published_note_id` on the draft).
- Loss of the Mongo row is a known edge-case; duplicate SG rows in that
  scenario are an acceptable V1 trade-off documented on issue #120.
- Pinning the entity_type to the bookkeeping row (not env) prevents
  misdirected updates after a slot migration.

### ADR-007: Build publishable body at publish time, not ingest time

**Decision:** `build_transcript_payload` is called inside the publish
endpoint, not in the ingest pipeline.

**Rationale:**
- Dedup rules may change once issue #135 lands (Vexa-side segment IDs
  become authoritative). Keeping the builder isolated means that change
  is one file here rather than a re-ingest.
- The builder is pure and trivially testable, unlike the ingest loop.

---

## Browser Extension Transcription Route (Alternative to Vexa)

An alternative to the Vexa bot: instead of dispatching a server-side bot, the
**DNA browser extension** captures Google Meet **tab audio** in the user's own
browser, transcribes it via a **WhisperLive** service, and streams segments
directly into DNA. This avoids bot authentication and the Vexa infrastructure.

Both routes coexist and reuse the same storage + `/ws` broadcast, so the
frontend `TranscriptManager` consumes identical `{type:"transcript", ...}`
frames regardless of source.

**Browser support:** this route is Chrome-only. It depends on `tabCapture` and
offscreen documents, which Firefox doesn't provide. The same extension runs in
Firefox for production-tracking tab sync only, and its popup hides the
transcription controls there. The `PING_TRANSCRIPTION` / `ACTIVATE_TRANSCRIPTION`
handshake goes only through `externally_connectable`; it is not relayed through
the Firefox page bridge (see `dna-browser-extension/README.md`).

### Data flow

```mermaid
sequenceDiagram
  participant FE as DNA Frontend
  participant EXT as Extension (SW + offscreen + content)
  participant MEET as Google Meet Tab
  participant WL as WhisperLive
  participant BE as DNA Backend
  FE->>EXT: PING_TRANSCRIPTION + ACTIVATE_TRANSCRIPTION {dnaApiUrl, dnaIngestWsUrl, whisperLiveUrl, playlistId, token}
  EXT-->>FE: ACK + status
  EXT->>MEET: tabCapture audio + scrape active speaker (DOM)
  EXT->>WL: audio chunks (WS), receive partial/final results
  EXT->>BE: WS ingest {type:"transcript", confirmed, pending, speaker, playlist_id, ts} + token
  BE->>BE: ingest_extension_transcript -> upsert confirmed by in_review version (resolved server-side)
  BE-->>FE: /ws broadcast {type:"transcript", ...}
```

### Handshake points (each observable in the extension Debug log)

1. **FE ↔ EXT**: `PING_TRANSCRIPTION`/pong, `ACTIVATE_TRANSCRIPTION`/ack.
2. **EXT ↔ Meet tab**: `getUserMedia` tab-capture permission granted.
3. **EXT ↔ WhisperLive**: WS open + `SERVER_READY`.
4. **EXT ↔ DNA**: WS connect + `connected` ack + per-frame `ack`.

The toolbar status dot derives from the weakest link: **red** (no server info),
**orange/blinking** (connecting or needs Meet permission), **green** (all hops
healthy and streaming).

### Backend components

| Component | File | Role |
|-----------|------|------|
| `ExtensionTranscriptionProvider` | `transcription_providers/extension.py` | No-op bot lifecycle; selected via `TRANSCRIPTION_PROVIDER=browser_extension` (alias `extension`). |
| `ingest_extension_transcript()` | `transcription_service.py` | Keys by `playlist_id` directly (extension already knows it), then shares `_store_and_broadcast` with the Vexa path. |
| `GET /transcription/extension/health` | `main.py` | Handshake/availability probe. 404 when disabled. |
| `WS /transcription/extension/ingest` | `main.py` | Inbound transcript stream. Auth via `?token=` (bearer-equivalent), acks every frame. |

### Configuration

**Backend**

| Variable | Default | Description |
|----------|---------|-------------|
| `DNA_ENABLE_EXTENSION_TRANSCRIPTION` | `false` | Gates the ingest WS + health endpoint. |
| `TRANSCRIPTION_PROVIDER` | `vexa` | Set to `browser_extension` to use the extension provider for bot endpoints. |

**Frontend**

| Variable | Description |
|----------|-------------|
| `VITE_TRANSCRIPTION_EXTENSION_ID` | Chrome extension ID (enables the extension UI; transcription is Chrome-only). |
| `VITE_TRANSCRIPTION_EXTENSION_INSTALL_URL` | Install link shown when the extension is not detected. |
| `VITE_WHISPERLIVE_URL` | WhisperLive WS URL the extension streams audio to (e.g. `ws://localhost:9090`). |
| `VITE_FEATURE_EXTENSION_TRANSCRIPTION` | Optional lock for the extension UI. |

**WhisperLive** runs as an optional overlay compose service (not in the base
stack). DNA builds a CPU-only Collabora WhisperLive image locally
(`backend/docker/whisperlive/Dockerfile`) so Apple Silicon Macs work; the
official Collabora registry image is amd64-only.

```bash
docker compose -f docker-compose.yml -f docker-compose.whisperlive.yml up whisperlive
```

### Verification

1. Enable `DNA_ENABLE_EXTENSION_TRANSCRIPTION=true`; confirm `GET
   /transcription/extension/health` returns `{"status":"ok"}` (404 when off).
2. Push a frame with a WS client to `/transcription/extension/ingest?token=...`:
   `{"type":"transcript","playlist_id":<id>,"confirmed":[<segment>],"pending":[]}`
   → segment appears in Mongo and on `/ws`.
3. Load the extension, click **Transcribe via Extension** in DNA, grant the Meet
   tab permission from the popup, and watch the four handshakes turn the dot
   green while live transcripts appear in the DNA `TranscriptPanel`.

## Meeting Modes and In-Room Transcription

A review is held in one of two **meeting modes**:

| Mode | Audio source |
|------|--------------|
| `video_conference` | A call, transcribed by the Vexa bot or the browser extension (everything above). |
| `in_room` | Everyone is in one room; the DNA web app records a microphone and the backend transcribes it with WhisperLiveKit. |

In-room is opt-in and runs alongside the video-conference route rather than
replacing it. The meeting mode is chosen per user and recorded per session,
and each mode has its own transcription provider:
`TRANSCRIPTION_PROVIDER` selects the one for video conferences and
`IN_ROOM_TRANSCRIPTION_PROVIDER` the one for in-room meetings
(`TranscriptionService.provider_for(mode)`).

An in-room provider implements `open_audio_stream` on
`TranscriptionProviderBase`: it is handed callbacks and returns an
`AudioStream` (`start` / `feed` / `stop`) that DNA feeds 16 kHz float32 PCM.
Everything outside the stream is provider-independent: the audio socket, the
recording that outlives a dropped connection, glossary hotwords, and storing
and broadcasting segments. Adding another transcriber means writing one
provider class and registering it in `get_in_room_transcription_provider`.

**No audio is kept.** Audio is streamed to WhisperLiveKit, transcribed and
discarded. DNA never writes it to disk or a database, and there is no way to
transcribe a recording afterwards. This is deliberate: the transcript exists
so that reviews do not have to be recorded.

### How the mode is resolved

1. `GET /transcription/capabilities` returns `meeting_modes` (what this
   deployment offers) and `default_meeting_mode`. Clients read it at runtime,
   so nothing about the mode is baked into the frontend build.
2. Each user may save `meeting_mode` in their user settings (Settings →
   Transcription → Meeting mode). An empty string means "follow the
   deployment default". The control is hidden when the deployment does not
   offer In-Room.
3. The mode in effect is the saved choice if the deployment offers it,
   otherwise the default (`resolveMeetingMode` in `@dna/core`).
4. `Session.meeting_mode` records the mode when transcription starts (bot
   dispatch stamps `video_conference`), so changing the setting later does not
   relabel earlier sessions.

### Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `DNA_ENABLE_IN_ROOM_TRANSCRIPTION` | `false` | Offers the `in_room` meeting mode. |
| `DNA_DEFAULT_MEETING_MODE` | `video_conference` | Mode for users who have not chosen one. `in_room` is ignored unless in-room is enabled. |
| `IN_ROOM_TRANSCRIPTION_PROVIDER` | `whisperlivekit` | Transcription provider for in-room meetings. `whisperlivekit` is the only one so far. |
| `WHISPERLIVEKIT_URL` | `ws://whisperlivekit:8000/asr` | The WhisperLiveKit server's `/asr` socket as the **backend** reaches it. The browser never connects to it. |
| `WHISPERLIVEKIT_API_TOKEN` | unset | Bearer token, for a server started with `--api-token`. |
| `DNA_IN_ROOM_SPEAKER_DETECTION` | `true` | Use the speakers the server reports. `false` labels every segment `Speaker`. |

The model, speaker labelling and its tuning are settings of the WhisperLiveKit
server, not of DNA. The bundled `docker-compose.whisperlivekit.yml` reads two
of them from the environment:

| Variable | Default | Description |
|----------|---------|-------------|
| `WHISPERLIVEKIT_MODEL` | `small` | Whisper model the server loads (`--model`). |
| `WHISPERLIVEKIT_PAUSE_SECONDS` | `1.5` | A pause this long ends the line being spoken (`--pause-segmentation-seconds`). |

`./bootstrap.sh` sets the DNA variables under **In-room transcription**
(first-time setup and the settings menu). When `WHISPERLIVEKIT_URL` is the
bundled `ws://whisperlivekit:8000/asr`, bootstrap adds
`docker-compose.whisperlivekit.yml` to the stack; any other URL is treated as
an external server and no local container is started.

### Running the WhisperLiveKit server

WhisperLiveKit transcribes and labels speakers in one process, and needs an
**NVIDIA GPU** to keep up with live speech. The bundled container builds a
CPU image so that the feature can be tried on any machine, including Apple
Silicon, but on CPU the transcript falls further behind the longer a
recording runs. For real use, run the server on a GPU machine the backend
can reach and point `WHISPERLIVEKIT_URL` at it:

```bash
cd backend/docker/whisperlivekit
docker build --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu128 -t dna-whisperlivekit:gpu .
docker run -d --gpus all -p 8000:8000 -v wlk-cache:/root/.cache dna-whisperlivekit:gpu \
  --pcm-input --model small --diarization \
  --pause-segmentation-seconds 1.5 --session-idle-timeout 120
```

Any WhisperLiveKit server works, however it is installed, as long as it is
started with:

- `--pcm-input`: DNA sends raw 16 kHz PCM. Without it DNA refuses to start a
  recording and says why.
- `--diarization`: without it the server reports one speaker for everything.
- `--session-idle-timeout` of at least 120: DNA holds a recording for 90
  seconds while a browser reconnects.

The server has no encryption of its own. Keep it on a private network, or
behind a TLS proxy with `--api-token`; do not publish its port to the
internet.

Which model to load, which diarization backend or model to use, and every
other accuracy and speed trade-off are WhisperLiveKit options
(`whisperlivekit-server --help`). DNA passes on what the server returns and
does not correct it.

### In-room data flow

```
Browser (DNA web app)                         Backend                       WhisperLiveKit
getUserMedia(deviceId)
  └ AudioWorklet (mono, native rate)
      └ PcmResampler → 16 kHz
          └ PcmChunker → 100 ms float32
              └ WS /ws/sessions/{id}/audio ──► in_room_audio_ingest
                                                └ WhisperLiveKitStream (queue) ► ws://whisperlivekit:8000/asr
                                                                              ◄─ {"lines": [...]}
                                                └ LineMapper
                                                └ ingest_extension_transcript
                                                    └ _store_and_broadcast ──► MongoDB + /ws "transcript"
```

| Component | Location | Role |
|-----------|----------|------|
| `InRoomRecorder` | `frontend/packages/app/src/inRoom/inRoomRecorder.ts` | Owns the microphone, audio graph and audio socket. A tab-wide singleton, because the transcription menu remounts when the sidebar collapses and a recording has to outlast that. Queues audio and reconnects when the connection to DNA drops. |
| `dna-pcm-capture.worklet.js` | `frontend/packages/app/public/` | Audio-thread processor: downmix to mono and post batches to the main thread. |
| `PcmResampler`, `PcmChunker` | `frontend/packages/core/src/inRoomAudio.ts` | Resample to 16 kHz and cut into 100 ms frames. Plain arithmetic, reusable by other clients. |
| `in_room_audio_ingest` | `backend/src/main.py` | The audio WebSocket: auth, start handshake, moving frames. Protocol in `dna-docs/api/realtime.mdx`. |
| `AudioRecordingManager` | `backend/src/dna/audio_recordings.py` | One recording per session, on `TranscriptionService.recordings`. Opens the provider's stream, routes its segments into the service, and holds a recording for a grace period after a dropped socket so the browser can resume it. Provider-independent. |
| `build_hotwords` | `backend/src/dna/transcription_providers/hotwords.py` | Project and global glossary text → the comma-separated terms given to the provider. |
| `AudioStream`, `open_audio_stream` | `backend/src/dna/transcription_providers/transcription_provider_base.py` | The interface an in-room provider implements. |
| `WhisperLiveKitTranscriptionProvider` | `backend/src/dna/transcription_providers/whisperlivekit/provider.py` | The in-room provider. Each stream is one `WhisperLiveKitStream`. |
| `WhisperLiveKitStream` | `backend/src/dna/transcription_providers/whisperlivekit/stream.py` | One WhisperLiveKit connection per recording, fed from a bounded queue so a slow transcriber never blocks capture. Converts DNA's float32 audio to the 16-bit PCM the server takes, reconnects when the server drops the connection, and waits for the server's last lines on Stop. |
| `LineMapper` | `backend/src/dna/transcription_providers/whisperlivekit/lines.py` | The server's `lines` → DNA `confirmed` / `pending`. Stores each finished line once, passes on lines the server later changed, and promotes the line in progress when the stream ends. |
| `SpeakerLabeler` | `backend/src/dna/transcription_providers/whisperlivekit/lines.py` | The server's speaker numbers → `Speaker 1`, `Speaker 2`, ... |

Segments enter `_store_and_broadcast` through the same call the browser
extension uses, so pause/resume, speaker rename rules and edit protection
behave as they do for every other source.

**Speaker detection.** WhisperLiveKit decides who is speaking. DNA does no
voice comparison of its own: it names the server's speaker numbers
`Speaker 1`, `Speaker 2`, and so on, and stores what it is given.

- The server sends its whole list of lines with every update and may change
  an earlier line's text or speaker. A line DNA has already stored is stored
  and broadcast again when that happens, under the version it was first
  stored in. This goes through `TranscriptionService.relabel_segments`, which
  treats it as a transcriber update: a segment a user edited keeps the edit,
  and rename rules apply to the new label.
- The server numbers speakers per connection. If DNA has to reconnect to it
  mid-recording, voices heard afterwards get new numbers rather than being
  matched to earlier ones.
- How well speakers are told apart, including which words land on which side
  of a change of speaker, is the server's diarization. Improve it there (a
  different `--diarization-backend` or model), not in DNA.

When the server gets a speaker wrong, a user can fix it by hand: in
transcript edit mode, the menu beside a segment's speaker field lists the
other speakers in the transcript. Choosing one and then **Apply to all**
folds every segment of the mistaken speaker into the right one, including
segments still to come. Renaming a speaker afterwards carries along the
speakers merged into it (`POST /transcription/speaker-renames/{playlist_id}`).

**Privacy.** Audio passes through the backend and the WhisperLiveKit server
in memory and is dropped. Nothing about a voice is stored and nothing
identifies a person: the result is a number per voice within one recording.

**Glossary terms.** When a recording starts, the endpoint reads the session
project's glossary and the global glossary, keeps only the terms (the text
before `:`, ` - ` or ` = ` on each line), and sends them to WhisperLiveKit as
its `context`, project terms first. Whisper accepts roughly 220 tokens of
hints, so the list is capped at 500 characters. A glossary edited
mid-recording applies from the next Start.

**Browser connection drops.** A recording belongs to the session, not to the
socket that started it. When the browser's audio socket drops without a Stop
(Wi-Fi blip, VPN change), the backend keeps the stream and its WhisperLiveKit
connection for 90 seconds (`_IN_ROOM_RESUME_GRACE_SECONDS`). The recorder
keeps the microphone open, holds up to 30 seconds of audio in memory, and
reconnects with the `recording_id` it was given; the backend reattaches it to
the same recording and the held audio is sent first, so a short drop loses
nothing and `Speaker 2` is still the same person. The recorder also pings
every 5 seconds and treats 15 seconds without a reply as a drop, because a
browser can take minutes to notice a dead connection by itself.

What is not recovered: audio beyond the 30 second buffer, and anything said
while the computer was asleep (after a gap with lost audio, later timestamps
in that recording run early by the length of the gap). The recorder gives up
after 60 seconds and shows an error. A reloaded or closed tab ends the
recording. If the backend restarted in the meantime the recording is gone, so
the browser's reconnect starts a new one and speaker numbering begins again.
Pressing Stop while disconnected ends it in the browser at once; the backend
finishes when the grace period runs out.

---

## Writing a Transcription Provider

A provider subclasses `TranscriptionProviderBase`
(`backend/src/dna/transcription_providers/transcription_provider_base.py`) and
is returned by `get_transcription_provider()` for its meeting mode. It
implements only the methods its mode uses:

| Mode | Methods | Example |
|------|---------|---------|
| Video conference (a bot joins the call) | `dispatch_bot`, `stop_bot`, `get_bot_status`, `get_transcript`, `subscribe_to_meeting`, `unsubscribe_from_meeting`, `get_active_bots` | `vexa.py` |
| In-room (DNA is handed microphone audio) | `open_audio_stream`, returning an `AudioStream` | `whisperlivekit/` |

Everything that is not specific to one transcriber lives in the base and
should be used rather than rewritten: transcript formatting
(`build_transcript_text`), speaker rename rules (`speaker_rename_update`), the
default language list, and the WebSocket helper below.

### Talking to a transcriber over a WebSocket: `ProviderWebSocket`

Do not write a connect, receive, reconnect or close loop in a provider.
`ProviderWebSocket` owns all four:

- `open()` connects, with optional headers. `connections` counts how many
  connections have been opened.
- `messages()` yields the server's JSON object messages and skips anything
  else.
- `send()` and `close()`; `is_open` says whether there is a connection now.
- `run(session, on_drop, fatal=())` keeps a connection open. `session(socket)`
  runs once per connection. When it ends, `on_drop(reason, retrying)` is told
  why (`SERVER_CLOSED` or `SERVER_UNREACHABLE`, both safe to show a user) and
  whether another attempt is left; returning `False` stops. Attempts wait
  `delays` seconds (0.5, 2, 5 by default), and a connection that lasted
  `healthy_seconds` gets the full set again. An exception listed in `fatal`
  means the server refused, so it is raised instead of retried.

A provider writes only its `session` (what to send, and what to do with each
message) and its `on_drop` (what a drop means for it). The two providers show
the two shapes:

**One shared socket with subscriptions (Vexa).** The provider opens the
socket on the first `subscribe_to_meeting`, then runs it in a task:

```python
self._ws = ProviderWebSocket(f"{self.ws_url}?api_key={self.api_key}")
await self._ws.open()  # a failed first connect raises to the caller
self._ws_task = asyncio.create_task(
    self._ws.run(self._ws_session, self._ws_dropped)
)

async def _ws_session(self, ws):
    if ws.connections > 1:  # a reconnect: the server forgot our meetings
        await self._resubscribe(ws)
    async for data in ws.messages():
        await self._handle_ws_message(data)
```

**One socket per audio stream (WhisperLiveKit).** Each `AudioStream` runs its
own socket for the length of a recording. Its `session` starts a sender (audio
from a bounded queue) and a receiver (`ws.messages()` mapped to segments), and
its `on_drop` decides what the user sees:

```python
async def _dropped(self, reason, retrying):
    await self._flush()  # keep what was said before the drop
    if self._stopping or self._fail_start(AudioStreamError(reason)):
        return False  # stopped, or the very first connect: fail fast
    await self._on_status(
        {"type": "transcriber", "status": "reconnecting"}
        if retrying
        else {"type": "error", "error": reason}
    )
    return retrying
```

`AudioStreamError` is passed as `fatal`, so a server that answers "no" (wrong
start flags, an error message) ends the stream at once with that message.

### Testing a provider

Pass a fake `connect` to `ProviderWebSocket` (or to the stream that builds
it): an async function returning an object with `send`, `close` and async
iteration. Set `delays` to zeros so reconnect tests do not wait. See
`FakeServer` in `tests/test_whisperlivekit_provider.py`, `FakeVexaSocket` in
`tests/providers/test_vexa_provider.py`, and `TestProviderWebSocket` in
`tests/test_transcription_provider_base.py`.
