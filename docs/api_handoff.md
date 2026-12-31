# CUAS C2 Backend — Flutter Integration & API Handoff

## 1. Environment & Base URL

* **Raspberry Pi (Hardware Mode):** `http://10.10.10.8:8000`
* **Local Development (Mock Mode):** `http://127.0.0.1:8000`
* **API Prefix:** `/api/v1`
* **Interactive Swagger Docs:** `http://127.0.0.1:8000/docs`
* **OpenAPI Schema (for Dart codegen):** `http://127.0.0.1:8000/openapi.json`

### Running the Backend Locally (Offline UI Development)
You do not need Raspberry Pi hardware to build and test the Flutter UI. Run the backend locally with `MOCK_DAEMON=true` (uses in-memory mock RF responses and local SQLite):

```bash
export MOCK_DAEMON=true
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

```

> **Note for Flutter Web:** CORS is enforced via `ALLOWED_ORIGINS` on the backend (`GET`, `POST`, `PUT`, `DELETE` with `Authorization` and `Content-Type` headers). Native Android/iOS/Desktop builds are unaffected by CORS.

---

## 2. Core UI Workflow

1. **App Launch / Diagnostics:** Call `GET /api/v1/health` to verify `backend`, `database`, and `simulated_daemon` are available.
2. **Load Controls:** Call `GET /api/v1/control-sim/config` to populate the selectable frequency band toggles and read `max_session_duration_seconds`.
3. **Start Session:** Call `POST /api/v1/control-sim/sessions` with selected `band_ids`.
* If `409 Conflict` is returned, read `detail.session_id` and transition immediately into the active session screen for that ID.


4. **Countdown & Polling:** Drive the UI countdown timer from `remaining_seconds` (or `expires_at` in UTC). Poll `GET /api/v1/control-sim/sessions/{session_id}` periodically (e.g., every 1–2 seconds) to sync server state and detect automatic expiration (`COMPLETED`).
5. **Manual Stop:** Call `POST /api/v1/control-sim/sessions/{session_id}/stop` to halt an active transmission early.
6. **Event Log:** Call `GET /api/v1/control-sim/history` to display past jamming sessions. Each row keeps the existing session fields and adds Event Log fields (`timestamp`, `event_type`, `title`, `description`, `source`, `severity`, `status_label`, `icon`, `detection_data`, and `frequency_data`).

---

## 3. Data Contracts

### `SessionStatus` Enum

| Value | State Type | Meaning |
| --- | --- | --- |
| `IDLE` | Inactive | No session running |
| `STARTING` | Transient | Command dispatched to RF daemon |
| `RUNNING` | Active | Jamming simulation actively running |
| `STOPPING` | Transient | Stop command dispatched |
| `COMPLETED` | Terminal | Session ran until `expires_at` (`completion: "maximum_session_duration_reached"`) |
| `FAILED` | Terminal | Session failed to start |
| `INTERRUPTED` | Terminal | Stopped early by operator (`"manually_stopped"`) or server restart (`"backend_restarted"`) |

### `SessionResponse` Object

Returned by `POST /sessions`, `GET /sessions/{id}`, `POST /sessions/{id}/stop`, and `GET /history`:

```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "band_ids": ["2.4GHz", "5.8GHz"],
  "created_at": "2026-12-15T06:00:00Z",
  "started_at": "2026-12-15T06:00:00Z",
  "expires_at": "2026-12-15T06:01:00Z",
  "status": "RUNNING",
  "operating_mode": "SIMULATION",
  "remaining_seconds": 58,
  "completion": null
}

```

* **Timestamps:** All timestamps are ISO-8601 UTC strings.
* **`remaining_seconds`:** Computed dynamically by the server on every response (`0` when status is not `RUNNING` or `STARTING`).

---

## 4. Endpoints Reference

### 4.1 System Health

* **Request:** `GET /api/v1/health`
* **Response (`200 OK`):**

```json
{
  "status": "ok",
  "backend": { "available": true, "status": "available" },
  "database": { "available": true, "status": "available" },
  "simulated_daemon": { "available": true, "status": "available" }
}

```

* **UI Rule:** Always check `simulated_daemon.available` before enabling the "Start" button. Even when the daemon is offline, the endpoint returns HTTP `200 OK` with `"available": false`.

### 4.2 Get Simulation Configuration

* **Request:** `GET /api/v1/control-sim/config`
* **Response (`200 OK`):**

```json
{
  "bands": [
    { "identifier": "2.4GHz", "display_label": "2.4 GHz ISM" },
    { "identifier": "5.8GHz", "display_label": "5.8 GHz ISM" }
  ],
  "max_session_duration_seconds": 60
}

```

* **UI Rule:** Do not hardcode frequency bands in Dart; render toggles dynamically from `bands[].identifier` and `bands[].display_label`.

### 4.3 Create & Start Session

* **Request:** `POST /api/v1/control-sim/sessions`
* **Body:**

```json
{
  "band_ids": ["2.4GHz"]
}

```

* **Success Response:** `201 Created` → `SessionResponse`

### 4.4 Get Session Status

* **Request:** `GET /api/v1/control-sim/sessions/{session_id}`
* **Success Response:** `200 OK` → `SessionResponse`

### 4.5 Stop Active Session

* **Request:** `POST /api/v1/control-sim/sessions/{session_id}/stop`
* **Body:** None
* **Success Response:** `200 OK` → `SessionResponse` (`status` becomes `"INTERRUPTED"`, `completion` becomes `"manually_stopped"`). Safe to call multiple times (idempotent).

### 4.6 Get Session History

* **Request:** `GET /api/v1/control-sim/history?limit=100`
* **Response:** A list of Event Log rows. `detection_data` is `null` until live detection data is available. `frequency_data` contains the selected band identifier and display range.
* **Query Params:** `limit` (optional, integer `1`–`500`, default `100`)
* **Success Response:** `200 OK` → `List<HistoryEventResponse>` ordered newest first (`created_at DESC`).

---

## 5. Error Handling Matrix

All domain errors return JSON with a structured `detail` object containing a machine-readable `code`:

| HTTP Status | `detail.code` | Payload Example | Required Flutter UI Action |
| --- | --- | --- | --- |
| **`409 Conflict`** | `active_session_exists` | `{"detail": {"code": "active_session_exists", "message": "A simulated session is already active", "session_id": "<uuid>"}}` | **Attach to active session:** Fetch `GET /sessions/{detail.session_id}` and show the active control screen. |
| **`404 Not Found`** | `session_not_found` | `{"detail": {"code": "session_not_found", "message": "Session was not found"}}` | Reset active session state and return to idle screen. |
| **`422 Unprocessable Entity`** | *(FastAPI validation)* | Standard Pydantic validation error array | Show form validation message (e.g., no bands selected or unsupported band ID). |
| **`502 Bad Gateway`** | `malformed_daemon_response` | `{"detail": {"code": "malformed_daemon_response", "message": "..."}}` | Show hardware protocol error alert; prompt operator to inspect daemon logs. |
| **`503 Service Unavailable`** | `daemon_unavailable` | `{"detail": {"code": "daemon_unavailable", "message": "..."}}` | Disable start controls and display **"RF Daemon Offline"** banner. |

```
