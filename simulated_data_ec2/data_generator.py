import boto3
import json
import time
import random
from datetime import datetime, timezone

STREAM_NAME = "surveillance-stream"
REGION      = "ap-south-1"
LOG_GROUP   = "Realtime-AI-Surveilliance"
LOG_STREAM  = "data-generator-logs"

kinesis_client = boto3.client("kinesis", region_name=REGION)
logs_client    = boto3.client("logs",    region_name=REGION)

camera_ids = ["CAM-01", "CAM-02", "CAM-03", "CAM-04"]


def ensure_log_stream():
    try:
        logs_client.create_log_stream(
            logGroupName  = LOG_GROUP,
            logStreamName = LOG_STREAM
        )
    except logs_client.exceptions.ResourceAlreadyExistsException:
        pass
    except Exception as e:
        print(f"Could not ensure log stream: {e}")


def cw_log(level: str, message: str, extra: dict = None):
    try:
        entry = {
            "level"    : level,
            "message"  : message,
            "source"   : "data-generator",
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        if extra:
            entry.update(extra)

        logs_client.put_log_events(
            logGroupName  = LOG_GROUP,
            logStreamName = LOG_STREAM,
            logEvents     = [{
                "timestamp": int(time.time() * 1000),
                "message"  : json.dumps(entry)
            }]
        )
        print(f"[{level}] {message}")

    except Exception as e:
        print(f"CloudWatch log failed: {e}")


ensure_log_stream()
cw_log("INFO", "Data generator started")

print("Starting sensor data stream... Press Ctrl+C to stop.")

consecutive_failures = 0
MAX_FAILURES         = 5

try:
    while True:
        sensor_data = {
            "record_type"    : "sensor",
            "camera_id"      : random.choice(camera_ids),
            "temperature"    : round(random.uniform(25, 45), 2),
            "motion_detected": random.choice([True, False]),
            "threat_level"   : random.choice(["LOW", "MEDIUM", "HIGH"]),
            "event_time"     : datetime.now(timezone.utc).isoformat()
        }

        try:
            response = kinesis_client.put_record(
                StreamName   = STREAM_NAME,
                Data         = json.dumps(sensor_data),
                PartitionKey = sensor_data["camera_id"]
            )
            consecutive_failures = 0
            print(f"Sent [{response['SequenceNumber'][-6:]}]: {sensor_data}")

        except kinesis_client.exceptions.ProvisionedThroughputExceededException:
            consecutive_failures += 1
            cw_log("WARN", "Kinesis throughput limit hit — record dropped", {
                "stream"              : STREAM_NAME,
                "camera_id"           : sensor_data["camera_id"],
                "consecutive_failures": consecutive_failures
            })
            time.sleep(5)
            continue

        except kinesis_client.exceptions.ResourceNotFoundException:
            cw_log("CRITICAL", "Kinesis stream not found — stopping generator", {
                "stream": STREAM_NAME
            })
            break

        except Exception as e:
            consecutive_failures += 1
            cw_log("ERROR", "Failed to write to Kinesis", {
                "stream"              : STREAM_NAME,
                "camera_id"           : sensor_data["camera_id"],
                "error"               : str(e),
                "consecutive_failures": consecutive_failures
            })

            if consecutive_failures >= MAX_FAILURES:
                cw_log("CRITICAL", "Too many consecutive Kinesis failures — stopping generator", {
                    "stream"              : STREAM_NAME,
                    "consecutive_failures": consecutive_failures
                })
                break

            time.sleep(5)
            continue

        time.sleep(2)

except KeyboardInterrupt:
    cw_log("INFO", "Data generator stopped cleanly by user", {
        "stream": STREAM_NAME
    })
    print("\nSensor stream stopped cleanly.")