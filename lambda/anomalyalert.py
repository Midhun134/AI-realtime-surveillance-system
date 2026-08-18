import boto3
import json
import base64
import logging
from datetime import datetime, timezone
import uuid

# ─────────────────────────────────────────────
# CloudWatch Logging Setup
# ─────────────────────────────────────────────
logs_client = boto3.client('logs', region_name='ap-south-1')

LOG_GROUP      = 'Realtime-AI-Surveilliance'
LAMBDA_STREAM  = 'lambda-logs'
BEDROCK_STREAM = 'bedrock-logs'
MAX_RECORD_AGE_SEC = 60  # anomaly stream adds extra lag so give more headroom

# Standard Python logger (also shows in Lambda's default CloudWatch)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def send_to_cloudwatch(log_stream: str, level: str, message: str, extra: dict = None):
    """Send a structured log entry to a specific CloudWatch log stream."""
    try:
        log_entry = {
            "level"    : level,
            "timestamp": datetime.utcnow().isoformat(),
            "message"  : message,
        }
        if extra:
            log_entry.update(extra)

        logs_client.put_log_events(
            logGroupName  = LOG_GROUP,
            logStreamName = log_stream,
            logEvents     = [
                {
                    'timestamp': int(datetime.utcnow().timestamp() * 1000),
                    'message'  : json.dumps(log_entry)
                }
            ]
        )
    except Exception as e:
        # Fallback to Python logger so we never silently drop logs
        logger.error(f"Failed to send log to CloudWatch stream '{log_stream}': {e}")


def ensure_log_streams():
    """Create log streams if they don't exist yet."""
    for stream in [LAMBDA_STREAM, BEDROCK_STREAM]:
        try:
            logs_client.create_log_stream(
                logGroupName  = LOG_GROUP,
                logStreamName = stream
            )
        except logs_client.exceptions.ResourceAlreadyExistsException:
            pass  # Already exists, that's fine
        except Exception as e:
            logger.warning(f"Could not ensure log stream '{stream}': {e}")


# ─────────────────────────────────────────────
# Clients
# ─────────────────────────────────────────────
kinesis  = boto3.client('kinesis',          region_name='ap-south-1')
bedrock  = boto3.client('bedrock-runtime',  region_name='ap-south-1')
dynamodb = boto3.resource('dynamodb',       region_name='ap-south-1')

TABLE_NAME = 'anamoly-alerts'
table      = dynamodb.Table(TABLE_NAME)


# ─────────────────────────────────────────────
# Bedrock
# ─────────────────────────────────────────────
def build_bedrock_prompt(anomaly: dict) -> str:
    return f"""You are a security and surveillance system analyst.

A real-time anomaly has been detected. Analyze it and provide:
1. A plain-English explanation of what is happening
2. The likely cause or scenario
3. Recommended immediate action for security personnel

Anomaly Data:
- Camera ID           : {anomaly.get('camera_id')}
- Location            : {anomaly.get('location', 'Unknown')}
- Timestamp           : {anomaly.get('event_time')}
- Anomaly Reason      : {anomaly.get('anomaly_reason')}
- Temperature         : {anomaly.get('temperature')}°C
- Motion Detected     : {anomaly.get('motion_detected')}
- People Count        : {anomaly.get('effective_people_count')}
- Threat Level        : {anomaly.get('effective_threat_level')}
- Movement Level      : {anomaly.get('movement_level', 'N/A')}
- Avg Movement Score  : {anomaly.get('avg_movement_score', 'N/A')}
- YOLO Feed Down      : {anomaly.get('yolo_missing', False)}
- Detection Confidence: {anomaly.get('confidence', 'N/A')}

Keep the response concise (under 150 words) and actionable.
"""


def call_bedrock(prompt: str, camera_id: str) -> str:
    send_to_cloudwatch(BEDROCK_STREAM, 'INFO', 'Bedrock invocation started', {
        'camera_id': camera_id,
        'model'    : 'anthropic.claude-3-sonnet-20240229-v1:0'
    })

    try:
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens"       : 300,
            "messages"         : [{"role": "user", "content": prompt}]
        })

        response = bedrock.invoke_model(
            modelId    = "anthropic.claude-3-haiku-20240307-v1:0",
            contentType= "application/json",
            accept     = "application/json",
            body       = body
        )

        result      = json.loads(response['body'].read())
        explanation = result['content'][0]['text']

        # Warn if Bedrock returned a suspiciously short response
        if len(explanation.strip()) < 20:
            send_to_cloudwatch(BEDROCK_STREAM, 'WARN', 'Bedrock returned an unusually short response', {
                'camera_id' : camera_id,
                'response'  : explanation
            })
        else:
            send_to_cloudwatch(BEDROCK_STREAM, 'INFO', 'Bedrock response received successfully', {
                'camera_id'       : camera_id,
                'response_preview': explanation[:120]
            })

        return explanation

    except bedrock.exceptions.ThrottlingException as e:
        send_to_cloudwatch(BEDROCK_STREAM, 'CRITICAL', 'Bedrock throttling — rate limit hit', {
            'camera_id': camera_id,
            'error'    : str(e)
        })
        logger.critical(f"Bedrock throttling: {e}")
        return f"AI explanation unavailable: throttled — {str(e)}"

    except bedrock.exceptions.ModelErrorException as e:
        send_to_cloudwatch(BEDROCK_STREAM, 'ERROR', 'Bedrock model error', {
            'camera_id': camera_id,
            'error'    : str(e)
        })
        logger.error(f"Bedrock model error: {e}")
        return f"AI explanation unavailable: model error — {str(e)}"

    except Exception as e:
        send_to_cloudwatch(BEDROCK_STREAM, 'ERROR', 'Unexpected Bedrock failure', {
            'camera_id': camera_id,
            'error'    : str(e)
        })
        logger.error(f"Bedrock error: {e}")
        return f"AI explanation unavailable: {str(e)}"


# ─────────────────────────────────────────────
# DynamoDB
# ─────────────────────────────────────────────
def save_to_dynamodb(anomaly: dict, ai_explanation: str):
    try:
        item = {
            'anamoly_id'      : f"{anomaly.get('camera_id')}#{anomaly.get('event_time')}#{uuid.uuid4().hex[:8]}",
            'timestamp'       : datetime.utcnow().isoformat(),
            'camera_id'       : anomaly.get('camera_id'),
            'location'        : anomaly.get('location', 'unknown'),
            'window_start'    : anomaly.get('window_start'),
            'window_end'      : anomaly.get('window_end'),
            'anomaly_reason'  : anomaly.get('anomaly_reason'),
            'avg_temperature' : str(anomaly.get('avg_temperature', 0)),
            'max_temperature' : str(anomaly.get('max_temperature', 0)),
            'avg_people_count': str(anomaly.get('avg_people_count', 0)),
            'max_people_count': int(anomaly.get('max_people_count', 0)),
            'max_threat_score': int(anomaly.get('max_threat_score', 0)),
            'yolo_miss_count' : int(anomaly.get('yolo_miss_count', 0)),
            'ai_explanation'  : ai_explanation,
            'processed_at'    : datetime.utcnow().isoformat()
        }

        table.put_item(Item=item)

        send_to_cloudwatch(LAMBDA_STREAM, 'INFO', 'Anomaly saved to DynamoDB', {
                 'anomaly_id': item['anamoly_id']  
        })

    except Exception as e:
        send_to_cloudwatch(LAMBDA_STREAM, 'ERROR', 'DynamoDB write failed', {
            'camera_id': anomaly.get('camera_id'),
            'error'    : str(e)
        })
        logger.error(f"DynamoDB error: {e}")
        raise


# ─────────────────────────────────────────────
# Lambda Handler
# ─────────────────────────────────────────────
def lambda_handler(event, context):
    ensure_log_streams()

    total_records = len(event['Records'])
    processed = 0
    failed = 0

    # ── Decode all records first ──────────────────────────────────────
    anomalies = []
    for record in event['Records']:
        try:
            raw_data = base64.b64decode(record['kinesis']['data']).decode('utf-8')
            anomaly  = json.loads(raw_data)
            received_at = datetime.now(timezone.utc)
            event_time  = datetime.fromisoformat(anomaly.get('event_time')).replace(tzinfo=timezone.utc)
            lag         = (received_at - event_time).total_seconds()
            send_to_cloudwatch(LAMBDA_STREAM, 'INFO', 'Record received', {
                'camera_id'                    : anomaly.get('camera_id'),
                'event_time'                   : anomaly.get('event_time'),
                'pipeline_surveillance_sent_at': anomaly.get('pipeline_surveillance_sent_at'),
                'lambda_received_at'           : received_at.isoformat(),
                'total_lag_sec'                : round(lag)
            })

            # ── Freshness check ──────────────────────────────────
            event_time_raw = anomaly.get('event_time')
            if event_time_raw:
                event_time = datetime.fromisoformat(event_time_raw)
                # make naive datetimes timezone-aware for comparison
                if event_time.tzinfo is None:
                    event_time = event_time.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - event_time).total_seconds()
                if age > MAX_RECORD_AGE_SEC:
                    send_to_cloudwatch(LAMBDA_STREAM, 'WARN', 'Stale anomaly record dropped', {
                        'camera_id': anomaly.get('camera_id'),
                        'age_sec'  : round(age),
                        'event_time': event_time_raw
                    })
                    continue  # skip Bedrock + DynamoDB entirely

            anomalies.append(anomaly)

        except json.JSONDecodeError as e:
            send_to_cloudwatch(LAMBDA_STREAM, 'ERROR', 'Failed to decode Kinesis record', {'error': str(e)})
            failed += 1

    # ── Batch or Individual decision ──────────────────────────────────
    timestamps   = [datetime.fromisoformat(a['event_time']) for a in anomalies if a.get('event_time')]
    time_spread  = (max(timestamps) - min(timestamps)).total_seconds() if len(timestamps) >= 2 else 999
    batch_mode   = len(anomalies) > 2 and time_spread <= 3.0

    if batch_mode:
        # Single Bedrock call with all anomalies combined
        combined_prompt = "\n\n---\n\n".join([build_bedrock_prompt(a) for a in anomalies])
        try:
            ai_explanation = call_bedrock(combined_prompt, camera_id="BATCH")
            send_to_cloudwatch(BEDROCK_STREAM, 'INFO', 'Batch explanation success', {'count': len(anomalies)})
            for anomaly in anomalies:
                save_to_dynamodb(anomaly, ai_explanation)
                processed += 1
        except Exception as e:
            send_to_cloudwatch(BEDROCK_STREAM, 'ERROR', 'Batch explanation failure', {'error': str(e)})
            failed += len(anomalies)

    else:
        # Original individual processing
        for anomaly in anomalies:
            camera_id = anomaly.get('camera_id', 'unknown')
            try:
                prompt         = build_bedrock_prompt(anomaly)
                ai_explanation = call_bedrock(prompt, camera_id)
                send_to_cloudwatch(BEDROCK_STREAM, 'INFO', 'Individual explanation success', {'camera_id': camera_id})
                save_to_dynamodb(anomaly, ai_explanation)
                processed += 1
            except Exception as e:
                send_to_cloudwatch(BEDROCK_STREAM, 'ERROR', 'Individual explanation failure', {'camera_id': camera_id, 'error': str(e)})
                failed += 1

    return {'statusCode': 200, 'body': json.dumps({'processed': processed, 'failed': failed})}
