"""
surveillance-alerts-fn
GET /alerts          → last N alerts (default 20, max 50)
GET /alerts/{id}     → single alert by anamoly_id
"""

import boto3
import json
from datetime import datetime, timezone
from boto3.dynamodb.conditions import Key
from decimal import Decimal

REGION     = "ap-south-1"
TABLE_NAME = "anamoly-alerts"

dynamodb = boto3.resource("dynamodb", region_name=REGION)
table    = dynamodb.Table(TABLE_NAME)


# ── helpers ────────────────────────────────────────────────────────────────────

def decimal_to_native(obj):
    """DynamoDB returns Decimals; convert to int/float for JSON serialisation."""
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: decimal_to_native(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [decimal_to_native(i) for i in obj]
    return obj


def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type"                : "application/json",
            "Access-Control-Allow-Origin" : "*",        # QML needs CORS
            "Access-Control-Allow-Headers": "x-api-key,Content-Type",
        },
        "body": json.dumps(body),
    }


# ── handler ────────────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    http_method   = event.get("httpMethod", "GET")
    path_params   = event.get("pathParameters") or {}
    query_params  = event.get("queryStringParameters") or {}
    anomaly_id    = path_params.get("id")

    # ── GET /alerts/{id} ──────────────────────────────────────────────────────
    if anomaly_id:
        try:
            result = table.get_item(Key={"anamoly_id": anomaly_id})
            item   = result.get("Item")
            if not item:
                return response(404, {"error": f"Alert '{anomaly_id}' not found"})
            return response(200, decimal_to_native(item))
        except Exception as e:
            return response(500, {"error": str(e)})

    # ── GET /alerts ───────────────────────────────────────────────────────────
    limit      = min(int(query_params.get("limit", 20)), 50)
    camera_id  = query_params.get("camera_id")          # optional filter

    try:
        if camera_id:
            # Query on camera_id GSI (must exist in DynamoDB — see SETUP.md)
            result = table.query(
                IndexName                = "camera_id-index",
                KeyConditionExpression   = Key("camera_id").eq(camera_id),
                ScanIndexForward         = False,   # newest first
                Limit                    = limit,
            )
        else:
            # Full scan sorted client-side (table is small, acceptable)
            result = table.scan(Limit=limit * 3)   # over-fetch then sort

        items = decimal_to_native(result.get("Items", []))

        # Sort by timestamp descending (newest first)
        items.sort(
            key    = lambda x: x.get("timestamp", ""),
            reverse= True
        )
        items = items[:limit]

        return response(200, {
            "count" : len(items),
            "alerts": items,
        })

    except Exception as e:
        return response(500, {"error": str(e)})
