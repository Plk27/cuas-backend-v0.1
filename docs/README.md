# CUAS C2 Backend

FOR SETTING UP THE API-> GO TO docs/api_handoff.md

FastAPI backend for the initial simulated CUAS jamming-control integration.


## Milestone 1

Milestone 1 provides project setup, environment configuration, structured JSON
logging, CORS configuration, and the versioned health endpoint.

Physical hardware is not contacted in this milestone.

## Milestone 2

Milestone 2 provides the available-band configuration endpoint and reusable
selection validation:

- `GET /api/v1/control-sim/config`
- Six predefined supported identifiers
- Maximum session duration of 30 seconds
- Empty, malformed, unsupported, and duplicate selections are rejected

## Milestone 3

Milestone 3 provides in-memory session lifecycle management:

- `POST /api/v1/control-sim/sessions`
- `GET /api/v1/control-sim/sessions/{session_id}`
- `POST /api/v1/control-sim/sessions/{session_id}/stop`
- Only one active session is allowed
- The backend stores the start and expiry timestamps
- Remaining time is calculated from the expiry deadline
- Status requests and a periodic sweep detect timeout completion

Milestone 3 intentionally keeps sessions in memory. Persistence and restart
interrupted-session detection are implemented in Milestone 4.

## Milestone 4

Milestone 4 adds SQLAlchemy and SQLite persistence:

- Session records, state transitions, system events, and error-log tables
- `/api/v1/control-sim/history`
- Database-backed session creation and status retrieval
- Automatic marking of unfinished sessions as `INTERRUPTED` after restart
- Database connectivity status in `/api/v1/health`

SQLite is created from `CUAS_DATABASE_URL`; the default is `cuas.db`.

## Milestone 5

Milestone 5 introduces a daemon-adapter boundary:

- `DaemonClient` defines the start, stop, and availability operations
- `MockDaemonClient` provides acknowledged local-development behavior
- `UnixSocketDaemonClient` proposes local JSON-lines communication
- Start and stop requests require matching acknowledgements
- Request IDs detect duplicate or mismatched daemon replies

### Proposed daemon protocol

This is a draft for agreement with the daemon developer, not a final protocol:

```json
{
  "request_id": "uuid",
  "action": "start_simulated_session",
  "session_id": "uuid",
  "band_ids": ["band_420_450"]
}
```

Responses use:

```json
{
  "request_id": "uuid",
  "acknowledged": true,
  "session_id": "uuid",
  "state": "RUNNING",
  "message": null
}
```

The proposed transport is one JSON object per line over `CUAS_DAEMON_SOCKET_PATH`.
Use `CUAS_MOCK_DAEMON=true` locally and `false` plus the socket path in deployment.

## Milestone 7: Raspberry Pi deployment

The initial deployment is intended for a trusted local Ethernet network. Do not
expose port 8000 directly to the internet.

### Raspberry Pi setup

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip
sudo useradd --system --create-home cuas
sudo mkdir -p /opt/cuas
sudo chown cuas:cuas /opt/cuas
sudo -u cuas -H git clone <repository-url> /opt/cuas/cuas-backend
cd /opt/cuas/cuas-backend
sudo -u cuas -H python3 -m venv .venv
sudo -u cuas -H .venv/bin/pip install -r requirements.txt
sudo -u cuas -H cp .env.example .env
```

Edit `.env` on the Raspberry Pi:

- Set `CUAS_HOST=0.0.0.0` only to listen on the local Ethernet interface.
- Set `CUAS_ALLOWED_ORIGINS` to the tablet or deployment origin(s).
- Set `CUAS_MOCK_DAEMON=true` until the daemon developer provides an integration.
- Set `CUAS_DAEMON_SOCKET_PATH` to the agreed socket path.

For a local-network-only bind, prefer configuring `ufw` or another firewall
to allow port 8000 only from the tablet and management network.

### systemd

```bash
sudo cp deploy/cuas-backend.service /etc/systemd/system/cuas-backend.service
sudo systemctl daemon-reload
sudo systemctl enable cuas-backend
sudo systemctl start cuas-backend
sudo systemctl status cuas-backend
```

### Verify deployment

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/control-sim/config
curl http://<raspberry-pi-address>:8000/docs
```

Check logs and restart after a failure:

```bash
sudo journalctl -u cuas-backend -n 100 --no-pager
sudo systemctl restart cuas-backend
```

## Windows setup

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and adjust values when needed.

## Run locally

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- API health: http://127.0.0.1:8000/api/v1/health
- Swagger UI: http://127.0.0.1:8000/docs
- OpenAPI JSON: http://127.0.0.1:8000/openapi.json

## Test

```powershell
pytest -q
```
