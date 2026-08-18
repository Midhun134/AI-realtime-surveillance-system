"""
surveillance-logs-fn
GET /logs/{stream}   → last 50 events from a named log stream

Valid {stream} values:
    lambda      → lambda-logs
    bedrock     → bedrock-logs
    generator   → data-generator-logs
    yolo        → yolo-logs
    surveillance→ surveillance-logs
"""

import boto3
import json
from datetime import datetime, timezone

REGION    = "ap-south-1"
LOG_GROUP = "Realtime-AI-Surveilliance"
LIMIT     = 50

# Map URL-friendly names → actual CloudWatch stream names
STREAM_MAP = {
    "lambda"      : "lambda-logs",
    "bedrock"     : "bedrock-logs",
    "generator"   : "data-generator-logs",
    "yolo"        : "yolo-logs",
    "surveillance": "surveillance-logs",
}

logs_client = boto3.client("logs", region_name=REGION)


# ── helpers ────────────────────────────────────────────────────────────────────

def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type"                : "application/json",
            "Access-Control-Allow-Origin" : "*",
            "Access-Control-Allow-Headers": "x-api-key,Content-Type",
        },
        "body": json.dumps(body),
    }


def fetch_log_events(stream_name: str, limit: int = LIMIT) -> list:
    """
    Pull the most recent `limit` events from a single log stream.
    Falls back to filter_log_events (searches across the whole group)
    if the stream doesn't exist yet.
    """
    try:
        result = logs_client.get_log_events(
            logGroupName  = LOG_GROUP,
            logStreamName = stream_name,
            limit         = limit,
            startFromHead = False,      # newest events
        )
        events = result.get("events", [])

    except logs_client.exceptions.ResourceNotFoundException:
        # Stream not created yet — return empty gracefully
        return []

    except Exception:
        # Try filter_log_events as fallback
        result = logs_client.filter_log_events(
            logGroupName   = LOG_GROUP,
            logStreamNames = [stream_name],
            limit          = limit,
        )
        events = result.get("events", [])

    # Parse embedded JSON where possible, keep raw message otherwise
    parsed = []
    for ev in events:
        entry = {
            "timestamp"    : ev["timestamp"],
            "ingestion_time": ev.get("ingestionTime"),
            "datetime_utc" : datetime.fromtimestamp(
                                ev["timestamp"] / 1000, tz=timezone.utc
                             ).isoformat(),
        }
        try:
            entry["data"] = json.loads(ev["message"])
        except (json.JSONDecodeError, TypeError):
            entry["data"] = {"raw": ev["message"]}

        parsed.append(entry)

    # Return newest-last order (chronological) — QML can reverse if needed
    return parsed


# ── handler ────────────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    path_params  = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}

    stream_key = path_params.get("stream", "").lower()
    stream_name = STREAM_MAP.get(stream_key)

    if not stream_name:
        return response(400, {
            "error"  : f"Unknown stream '{stream_key}'",
            "valid"  : list(STREAM_MAP.keys()),
        })

    limit = min(int(query_params.get("limit", LIMIT)), LIMIT)

    try:
        events = fetch_log_events(stream_name, limit)
        return response(200, {
            "stream": stream_name,
            "count" : len(events),
            "events": events,
        })
    except Exception as e:
        return response(500, {"error": str(e)})
