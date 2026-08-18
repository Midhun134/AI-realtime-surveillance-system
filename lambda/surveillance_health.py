"""
surveillance-health-fn
GET /health   → EC2 instance state + system/instance status checks
               + CloudWatch alarm states for all 3 surveillance EC2s
"""

import boto3
import json
from datetime import datetime, timezone

REGION = "ap-south-1"

# Instance registry — name → ID
INSTANCES = {
    "streamer"    : "i-0e3f91cbddf767ad5",   # sensor data + video streaming
    "yolo"        : "i-0d4d1abe5e1324042",   # YOLO EC2
    "surveillance": "i-08687983878ff1cda",   # surveillance / processor EC2
}

ec2_client = boto3.client("ec2",        region_name=REGION)
cw_client  = boto3.client("cloudwatch", region_name=REGION)


# ── helpers ────────────────────────────────────────────────────────────────────

def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type"                : "application/json",
            "Access-Control-Allow-Origin" : "*",
            "Access-Control-Allow-Headers": "x-api-key,Content-Type",
        },
        "body": json.dumps(body, default=str),
    }


def get_instance_statuses(instance_ids: list) -> dict:
    """
    Returns per-instance:
      - state            (running / stopped / pending …)
      - instance_status  (ok / impaired / initializing …)
      - system_status    (ok / impaired / initializing …)
      - availability_zone
      - launch_time
    """
    statuses = {}

    # describe_instance_status only returns running instances by default
    result = ec2_client.describe_instance_status(
        InstanceIds          = instance_ids,
        IncludeAllInstances  = True,    # include stopped instances too
    )

    for s in result.get("InstanceStatuses", []):
        iid = s["InstanceId"]
        statuses[iid] = {
            "state"          : s["InstanceState"]["Name"],
            "instance_status": s["InstanceStatus"]["Status"],
            "system_status"  : s["SystemStatus"]["Status"],
            "availability_zone": s.get("AvailabilityZone", ""),
        }

    # Fetch launch time separately (not in describe_instance_status)
    reservations = ec2_client.describe_instances(
        InstanceIds=instance_ids
    ).get("Reservations", [])

    for r in reservations:
        for inst in r.get("Instances", []):
            iid = inst["InstanceId"]
            if iid in statuses:
                lt = inst.get("LaunchTime")
                statuses[iid]["launch_time"] = lt.isoformat() if lt else None
            else:
                # Instance exists but wasn't in status result (edge case)
                statuses[iid] = {
                    "state"            : inst["State"]["Name"],
                    "instance_status"  : "unknown",
                    "system_status"    : "unknown",
                    "availability_zone": inst.get("Placement", {}).get("AvailabilityZone", ""),
                    "launch_time"      : inst.get("LaunchTime", ""),
                }

    return statuses


def get_cloudwatch_alarms(instance_ids: list) -> dict:
    """
    Returns alarm name + state for alarms whose dimensions include
    any of our instance IDs (StatusCheckFailed, CPUUtilization etc.)
    """
    alarm_map = {iid: [] for iid in instance_ids}

    paginator = cw_client.get_paginator("describe_alarms")
    for page in paginator.paginate(AlarmTypes=["MetricAlarm"]):
        for alarm in page.get("MetricAlarms", []):
            for dim in alarm.get("Dimensions", []):
                if dim["Name"] == "InstanceId" and dim["Value"] in alarm_map:
                    alarm_map[dim["Value"]].append({
                        "alarm_name" : alarm["AlarmName"],
                        "state"      : alarm["StateValue"],       # OK / ALARM / INSUFFICIENT_DATA
                        "reason"     : alarm.get("StateReason", ""),
                        "metric"     : alarm.get("MetricName", ""),
                        "updated_at" : alarm.get("StateUpdatedTimestamp", ""),
                    })

    return alarm_map


# ── handler ────────────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    instance_ids = list(INSTANCES.values())
    name_by_id   = {v: k for k, v in INSTANCES.items()}

    try:
        statuses = get_instance_statuses(instance_ids)
        alarms   = get_cloudwatch_alarms(instance_ids)

        services = {}
        overall_healthy = True

        for name, iid in INSTANCES.items():
            s = statuses.get(iid, {})
            a = alarms.get(iid, [])

            is_running   = s.get("state") == "running"
            inst_ok      = s.get("instance_status") in ("ok", "unknown")
            sys_ok       = s.get("system_status")   in ("ok", "unknown")
            alarm_firing = any(al["state"] == "ALARM" for al in a)

            healthy = is_running and inst_ok and sys_ok and not alarm_firing
            if not healthy:
                overall_healthy = False

            services[name] = {
                "instance_id"    : iid,
                "healthy"        : healthy,
                "state"          : s.get("state", "unknown"),
                "instance_status": s.get("instance_status", "unknown"),
                "system_status"  : s.get("system_status", "unknown"),
                "launch_time"    : s.get("launch_time"),
                "alarms"         : a,
            }

        return response(200, {
            "overall_healthy": overall_healthy,
            "checked_at"     : datetime.now(timezone.utc).isoformat(),
            "services"       : services,
        })

    except Exception as e:
        return response(500, {"error": str(e)})
