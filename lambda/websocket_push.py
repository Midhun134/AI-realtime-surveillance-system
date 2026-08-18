"""
surveillance-ws-push-fn
Triggered by DynamoDB Streams on anamoly-alerts table.
Pushes new INSERT events to all connected WebSocket clients
via API Gateway Management API.

Environment variables (set in Lambda console):
    APIGW_ENDPOINT   e.g. https://abc123.execute-api.ap-south-1.amazonaws.com/prod
    CONNECTIONS_TABLE  DynamoDB table that stores active connection IDs
"""

import boto3
import json
import os
import logging
from decimal import Decimal
from datetime import datetime, timezone

logger = logging.getLogger()
logger.setLevel(logging.INFO)

REGION            = "ap-south-1"
APIGW_ENDPOINT    = os.environ.get("APIGW_ENDPOINT", "")
CONNECTIONS_TABLE = os.environ.get("CONNECTIONS_TABLE", "ws-connections")

dynamodb     = boto3.resource("dynamodb", region_name=REGION)
connections  = dynamodb.Table(CONNECTIONS_TABLE)


# ── helpers ────────────────────────────────────────────────────────────────────

def decimal_to_native(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: decimal_to_native(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [decimal_to_native(i) for i in obj]
    return obj


def get_apigw_client():
    return boto3.client(
        "apigatewaymanagementapi",
        region_name   = REGION,
        endpoint_url  = APIGW_ENDPOINT,
    )


def get_all_connections() -> list:
    result = connections.scan(ProjectionExpression="connection_id")
    return [item["connection_id"] for item in result.get("Items", [])]


def push_to_connection(apigw, connection_id: str, payload: dict) -> bool:
    try:
        apigw.post_to_connection(
            ConnectionId = connection_id,
            Data         = json.dumps(payload).encode("utf-8"),
        )
        return True
    except apigw.exceptions.GoneException:
        # Client disconnected without triggering $disconnect route
        logger.warning(f"Stale connection {connection_id} — removing")
        connections.delete_item(Key={"connection_id": connection_id})
        return False
    except Exception as e:
        logger.error(f"Failed to push to {connection_id}: {e}")
        return False


def parse_dynamodb_image(image: dict) -> dict:
    """
    Convert DynamoDB StreamRecord NewImage format
    e.g. {"camera_id": {"S": "CAM-01"}} → {"camera_id": "CAM-01"}
    """
    parsed = {}
    for key, val in image.items():
        if "S" in val:
            parsed[key] = val["S"]
        elif "N" in val:
            n = val["N"]
            parsed[key] = int(n) if "." not in n else float(n)
        elif "BOOL" in val:
            parsed[key] = val["BOOL"]
        elif "NULL" in val:
            parsed[key] = None
        elif "M" in val:
            parsed[key] = parse_dynamodb_image(val["M"])
        elif "L" in val:
            parsed[key] = [parse_dynamodb_image({"v": i})["v"] for i in val["L"]]
        else:
            parsed[key] = str(val)
    return parsed


# ── handler ────────────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    if not APIGW_ENDPOINT:
        logger.error("APIGW_ENDPOINT env var not set — cannot push")
        return {"statusCode": 500}

    apigw           = get_apigw_client()
    connection_ids  = get_all_connections()

    if not connection_ids:
        logger.info("No active WebSocket connections — nothing to push")
        return {"statusCode": 200}

    pushed = 0
    skipped = 0

    for record in event.get("Records", []):
        # Only care about new items being inserted
        if record.get("eventName") != "INSERT":
            continue

        new_image = record.get("dynamodb", {}).get("NewImage")
        if not new_image:
            continue

        alert = parse_dynamodb_image(new_image)

        payload = {
            "type"       : "new_alert",
            "alert"      : alert,
            "pushed_at"  : datetime.now(timezone.utc).isoformat(),
        }

        logger.info(f"Pushing alert {alert.get('anamoly_id')} to {len(connection_ids)} clients")

        for conn_id in connection_ids:
            ok = push_to_connection(apigw, conn_id, payload)
            if ok:
                pushed += 1
            else:
                skipped += 1

    logger.info(f"Push complete — pushed: {pushed}, skipped/stale: {skipped}")
    return {"statusCode": 200}
