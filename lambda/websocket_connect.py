"""
surveillance-ws-connect-fn
Handles $connect and $disconnect routes on the API Gateway WebSocket API.
Stores/removes connection IDs in the ws-connections DynamoDB table.

Environment variables:
    CONNECTIONS_TABLE  (default: ws-connections)
"""

import boto3
import json
import os
import logging
from datetime import datetime, timezone

logger = logging.getLogger()
logger.setLevel(logging.INFO)

REGION            = "ap-south-1"
CONNECTIONS_TABLE = os.environ.get("CONNECTIONS_TABLE", "ws-connections")

dynamodb    = boto3.resource("dynamodb", region_name=REGION)
connections = dynamodb.Table(CONNECTIONS_TABLE)


def lambda_handler(event, context):
    route          = event.get("requestContext", {}).get("routeKey")
    connection_id  = event.get("requestContext", {}).get("connectionId")

    if not connection_id:
        return {"statusCode": 400, "body": "Missing connectionId"}

    # ── $connect ──────────────────────────────────────────────────────────────
    if route == "$connect":
        try:
            connections.put_item(Item={
                "connection_id": connection_id,
                "connected_at" : datetime.now(timezone.utc).isoformat(),
                # TTL: auto-expire stale connections after 2 hours (epoch seconds)
                "ttl"          : int(datetime.now(timezone.utc).timestamp()) + 7200,
            })
            logger.info(f"Client connected: {connection_id}")
            return {"statusCode": 200, "body": "Connected"}
        except Exception as e:
            logger.error(f"Connect failed: {e}")
            return {"statusCode": 500, "body": str(e)}

    # ── $disconnect ───────────────────────────────────────────────────────────
    elif route == "$disconnect":
        try:
            connections.delete_item(Key={"connection_id": connection_id})
            logger.info(f"Client disconnected: {connection_id}")
            return {"statusCode": 200, "body": "Disconnected"}
        except Exception as e:
            logger.error(f"Disconnect cleanup failed: {e}")
            return {"statusCode": 500, "body": str(e)}

    # ── Unknown route ─────────────────────────────────────────────────────────
    else:
        logger.warning(f"Unknown route: {route}")
        return {"statusCode": 400, "body": f"Unknown route: {route}"}
