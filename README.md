# RemoteLedMatrix Authorizer

Custom authorizer of RemoteLedMatrix, a service for programming small LED displays remotely. It is an AWS Lambda function which decides whether a board may connect to the MQTT broker, AWS IoT Core.

---

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Connections](#connections)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [How It Works](#how-it-works)
- [Board Permissions](#board-permissions)
- [Design Decisions](#design-decisions)

---

## Overview

Boards receive notifications through AWS IoT Core. By default it expects a client certificate from every device, while boards have only an ID and a token. The authorizer connects these two worlds. It is responsible for:

- checking the credentials of a board when it connects;
- giving the board access only to its own events.

It does not store any data and does not decide by itself whether a token is valid: it asks the API.

---

## Features

- Checks the board ID and token with the API.
- Issues a separate policy for every board.
- Denies the connection after any failure: wrong or malformed credentials, a timeout or an unavailable API.
- Repeats the check every 5 minutes, so a deleted board loses access even if it stays connected.
- Limits a connection to 24 hours.
- Writes the result of every check to the log, without tokens.

---

## Connections

| Service | Direction | Purpose |
|---|---|---|
| **AWS IoT Core** | → Authorizer | Calls the function when a board connects, and applies the returned policy |
| **API** (`backend`) | Authorizer →, HTTPS | Checks board credentials, `POST /api/v1/device/verify` |
| **AWS Secrets Manager** | Authorizer → | Stores the API key |

Boards (`board-firmware`) do not call the function directly. They specify its name in the MQTT username, which is saved to them by `setup-script`.

---

## Tech Stack

| Technology | Role |
|---|---|
| **Python 3.14** | Runtime |
| **AWS Lambda** | Runs the function |
| **boto3** | Access to Secrets Manager, already included in the Lambda runtime |

---

## Project Structure

```
authorizer/
├── lambda_function.py      # The authorizer
├── invoke_local.py         # Runs it locally with an event like the one from IoT Core
└── scripts/build.sh        # Builds dist/authorizer.zip for Lambda
```

---

## Getting Started

### Requirements

- Python 3.14+ and [uv](https://docs.astral.sh/uv/)
- A running RemoteLedMatrix API

### Installation

```bash
uv sync
```

### Configuration

The function is configured with environment variables:

| Variable | Default | Description |
|---|---|---|
| `API_URL` | required | API address without `/api/v1` |
| `SECRET_ID` | — | Secret with the `API_KEY` JSON field, used in AWS |
| `API_KEY` | — | The key itself, used instead of `SECRET_ID` outside AWS |
| `REQUEST_TIMEOUT` | `3` | API request timeout in seconds. IoT Core waits for the authorizer for 5 seconds at most |
| `REFRESH_AFTER` | `300` | Seconds between repeated checks, from 300 to 86400 |
| `DISCONNECT_AFTER` | `86400` | Maximum connection duration in seconds, from 300 to 86400 |

The key must be the same as `API_KEY` in the settings of the API.

---

## How It Works

```mermaid
sequenceDiagram
    participant Board
    participant IoT as IoT Core
    participant Auth as Authorizer
    participant API

    Board->>IoT: Connect (board ID, token)
    IoT->>Auth: Event with the credentials
    Auth->>API: POST /device/verify
    API-->>Auth: {"valid": true}
    Auth-->>IoT: Policy for this board
    IoT-->>Board: Connected
```

1. The board ID is taken from the MQTT username, where everything after `?` is ignored, and the token from the password, which IoT Core encodes in base64.
2. If they have the right format, the function sends them to the API with the `X-API-Key` header.
3. If the API confirms them, the function returns a policy for this board. Otherwise it denies the connection.

---

## Board Permissions

The policy contains only three permissions:

| Action | Resource | Meaning |
|---|---|---|
| `iot:Connect` | `client/{board_id}` | Connect with a client ID equal to the board ID |
| `iot:Subscribe` | `topicfilter/boards/{board_id}/events` | Subscribe to its own events |
| `iot:Receive` | `topic/boards/{board_id}/events` | Receive its own events |

Everything else is forbidden. A board cannot publish messages, use topic wildcards or see events of other boards.

---

## Design Decisions

- **Tokens instead of certificates.** A board uses the same ID and token for the API and MQTT, so no certificates have to be issued, stored on boards or revoked.
- **The API checks the tokens.** This logic exists in one place, and the function needs no access to the database. The cost is that new MQTT connections are impossible while the API is unavailable.
- **The API key has its own secret.** The function can read only this key, but not the other secrets of the backend.
- **The key is read once per Lambda instance.** This makes checks faster, but a changed key is used only by new instances.
- **Any failure denies access.** An error can never let an unknown board in, and a real board simply tries again later.
