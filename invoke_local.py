import base64
import json
from argparse import ArgumentParser, Namespace
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from lambda_function import lambda_handler


def main() -> None:
    """
    Run the authorizer locally against a running backend, using an event like the one IoT Core sends.
    """

    parser: ArgumentParser = ArgumentParser()
    parser.add_argument("board_id")
    parser.add_argument("token")
    arguments: Namespace = parser.parse_args()

    event: dict[str, Any] = {
        "signatureVerified": False,
        "protocols": ["tls", "mqtt"],
        "protocolData": {
            "mqtt": {
                "username": f"{arguments.board_id}?x-amz-customauthorizer-name=board-auth",
                "password": base64.b64encode(arguments.token.encode()).decode(),
                "clientId": arguments.board_id,
            },
        },
        "connectionMetadata": {"id": str(uuid4())},
    }
    context: SimpleNamespace = SimpleNamespace(
        invoked_function_arn="arn:aws:lambda:eu-north-1:123456789012:function:remoteledmatrix-authorizer",
    )

    print(json.dumps(lambda_handler(event, context), indent=2))


if __name__ == "__main__":
    main()
