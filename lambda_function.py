import base64
import binascii
import json
import logging
import os
from functools import cache
from typing import Any, Final
from urllib.request import Request, urlopen
from uuid import UUID

import boto3

API_URL: Final[str] = os.environ["API_URL"].rstrip("/")
SECRET_ID: Final[str | None] = os.environ.get("SECRET_ID")

REQUEST_TIMEOUT: Final[float] = float(os.environ.get("REQUEST_TIMEOUT", 3))
REFRESH_AFTER: Final[int] = int(os.environ.get("REFRESH_AFTER", 300))
DISCONNECT_AFTER: Final[int] = int(os.environ.get("DISCONNECT_AFTER", 86400))

TOKEN_MAX_LENGTH: Final[int] = 256

logger: logging.Logger = logging.getLogger()
logger.setLevel(logging.INFO)


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Authorize an MQTT connection to AWS IoT Core.

    A board connects with its ID as a username and its token as a password, both are verified by the backend.
    Any failure denies the connection.

    :param event: Custom authorizer event from IoT Core.
    :param context: Lambda context.
    :return: Authorizer response with an IoT policy.
    """

    connection_id: str | None = event.get("connectionMetadata", {}).get("id")

    try:
        credentials: tuple[UUID, str] | None = _credentials(event)

        if credentials is None:
            logger.info("Denied connection %s: no valid credentials", connection_id)
            return _deny()

        board_id, token = credentials

        if not _verify(board_id, token):
            logger.info("Denied connection %s of board %s: rejected by the API", connection_id, board_id)
            return _deny()
    except Exception as exception:
        logger.exception("Denied connection %s: verification failed with %r", connection_id, exception)
        return _deny()

    logger.info("Allowed connection %s of board %s", connection_id, board_id)
    return _allow(board_id, context.invoked_function_arn)


def _credentials(event: dict[str, Any]) -> tuple[UUID, str] | None:
    """
    Extract board credentials from an event.

    Uses a username and a password of the MQTT connection. The username may contain authorizer parameters after "?",
    and IoT Core encodes the password in base64.

    :param event: Custom authorizer event from IoT Core.
    :return: Board ID and token, None if they are absent or malformed.
    """

    mqtt: dict[str, Any] = event.get("protocolData", {}).get("mqtt", {})
    username: str | None = mqtt.get("username")
    encoded_password: str | None = mqtt.get("password")

    if not username or not encoded_password:
        return None

    try:
        password: str = base64.b64decode(encoded_password, validate=True).decode()
    except (binascii.Error, UnicodeDecodeError):
        return None

    return _parse(username.split("?", 1)[0], password)


def _parse(board_id: str, token: str) -> tuple[UUID, str] | None:
    """
    Check the format of board credentials.

    :param board_id: Board ID.
    :param token: Board token.
    :return: Board ID and token, None if they are malformed.
    """

    if not token or len(token) > TOKEN_MAX_LENGTH:
        return None

    try:
        return UUID(board_id), token
    except ValueError:
        return None


def _verify(board_id: UUID, token: str) -> bool:
    """
    Verify board credentials using the backend API.

    :param board_id: Board ID.
    :param token: Board token.
    :return: True if the credentials are valid, False otherwise.
    :raises OSError: If the API is unavailable or responds with an error.
    """

    request: Request = Request(
        f"{API_URL}/api/v1/device/verify",
        data=json.dumps({"board_id": str(board_id), "token": token}).encode(),
        headers={"Content-Type": "application/json", "X-API-Key": _api_key()},
        method="POST",
    )

    with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        return json.load(response).get("valid") is True


@cache
def _api_key() -> str:
    """
    Retrieve the API key from the environment for local runs, or from Secrets Manager in AWS.

    The result is cached, so the secret is requested once per Lambda instance.

    :return: API key.
    :raises RuntimeError: If neither API_KEY nor SECRET_ID is set.
    """

    if (api_key := os.environ.get("API_KEY")) is not None:
        return api_key

    if SECRET_ID is None:
        raise RuntimeError("Neither API_KEY nor SECRET_ID is set")

    secret: dict[str, Any] = boto3.client("secretsmanager").get_secret_value(SecretId=SECRET_ID)
    return json.loads(secret["SecretString"])["API_KEY"]


def _allow(board_id: UUID, function_arn: str) -> dict[str, Any]:
    """
    Create a response which allows a board to connect with its own ID and to receive only its own events.

    :param board_id: Board ID.
    :param function_arn: ARN of the Lambda, used to get the AWS region and account.
    :return: Authorizer response.
    """

    _, partition, _, region, account, *_ = function_arn.split(":")
    prefix: str = f"arn:{partition}:iot:{region}:{account}"
    topic: str = f"boards/{board_id}/events"

    return {
        "isAuthenticated": True,
        "principalId": board_id.hex,
        "disconnectAfterInSeconds": DISCONNECT_AFTER,
        "refreshAfterInSeconds": REFRESH_AFTER,
        "policyDocuments": [
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": "iot:Connect",
                        "Resource": f"{prefix}:client/{board_id}",
                    },
                    {
                        "Effect": "Allow",
                        "Action": "iot:Subscribe",
                        "Resource": f"{prefix}:topicfilter/{topic}",
                    },
                    {
                        "Effect": "Allow",
                        "Action": "iot:Receive",
                        "Resource": f"{prefix}:topic/{topic}",
                    },
                ],
            },
        ],
    }


def _deny() -> dict[str, Any]:
    """
    Create a response which denies a connection.

    :return: Authorizer response.
    """

    return {
        "isAuthenticated": False,
        "principalId": "denied",
        "disconnectAfterInSeconds": DISCONNECT_AFTER,
        "refreshAfterInSeconds": REFRESH_AFTER,
        "policyDocuments": [],
    }
