import boto3
import json
import time
import logging
import signal
import sys
from datetime import datetime, timedelta, timezone
from collections import defaultdict

# ─────────────────────────────────────────────────────────────────────────────
# Configuration  (edit these or export as env-vars and read via os.environ)
# ─────────────────────────────────────────────────────────────────────────────
REGION              = "ap-south-1"
SOURCE_STREAM       = "surveillance-stream"
ANOMALY_STREAM      = "anamoly-stream"
S3_BUCKET           = "aggregated-data-bucket010"
S3_PREFIX           = "aggregated/"
S3_FLUSH_EVERY      = 100          # records per S3 object
WINDOW_SECONDS      = 5 * 60       # 5-minute tumbling window
POLL_INTERVAL_SEC   = 1            # seconds between Kinesis polls
JOIN_WINDOW_SEC     = 5            # ±5 s tolerance for sensor↔YOLO join
BUFFER_TTL_SEC      = 10           # evict buffer entries older than this
LOG_GROUP           = "Realtime-AI-Surveilliance"
CW_STREAM           = "ec2-pipeline-logs"

# ─────────────────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("SurveillancePipeline")

# ─────────────────────────────────────────────────────────────────────────────
# AWS clients
# ─────────────────────────────────────────────────────────────────────────────
kinesis_client = boto3.client("kinesis", region_name=REGION)
s3_client      = boto3.client("s3",      region_name=REGION)
logs_client    = boto3.client("logs",    region_name=REGION)


# ─────────────────────────────────────────────────────────────────────────────
# CloudWatch logger  (unchanged from the notebook)
# ─────────────────────────────────────────────────────────────────────────────
def ensure_log_stream():
    try:
        logs_client.create_log_stream(
            logGroupName=LOG_GROUP,
            logStreamName=CW_STREAM,
        )
        logger.info(f"Log stream '{CW_STREAM}' created.")
    except logs_client.exceptions.ResourceAlreadyExistsException:
        pass
    except Exception as e:
        logger.warning(f"Could not ensure log stream: {e}")


def cw_log(level: str, message: str, extra: dict = None):
    try:
        entry = {
            "level":     level,
            "message":   message,
            "source":    "ec2-pipeline",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if extra:
            entry.update(extra)
        logs_client.put_log_events(
            logGroupName=LOG_GROUP,
            logStreamName=CW_STREAM,
            logEvents=[{
                "timestamp": int(time.time() * 1000),
                "message":   json.dumps(entry),
            }],
        )
        lvl = getattr(logging, level if level != "CRITICAL" else "CRITICAL", logging.INFO)
        logger.log(lvl, message)
    except Exception as e:
        logger.error(f"CloudWatch log failed: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Helpers  (unchanged from the notebook)
# ─────────────────────────────────────────────────────────────────────────────
THREAT_PRIORITY = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "UNKNOWN": 0}


def normalize_threat(raw):
    if isinstance(raw, str):
        val = raw.upper()
        return val if val in ("LOW", "MEDIUM", "HIGH") else "UNKNOWN"
    return "UNKNOWN"


def parse_record(raw: str):
    try:
        record = json.loads(raw)
        logger.debug(
            f"Parsed record: type={record.get('record_type')} cam={record.get('camera_id')}"
        )
        return record
    except Exception as e:
        logger.warning(f"Failed to parse record: {e} | raw={raw[:200]}")
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Sensor ↔ YOLO Join  (direct port — no Flink CoProcessFunction)
# ─────────────────────────────────────────────────────────────────────────────
class SensorYoloJoiner:
    """
    In-memory join with ±JOIN_WINDOW_SEC tolerance.
    Call feed_sensor() / feed_yolo() as records arrive;
    each returns a list of enriched records to emit downstream.
    """

    def __init__(self):
        self._log              = logging.getLogger("SensorYoloJoin")
        # {camera_id: [(datetime, record), ...]}
        self.sensor_buffer     = defaultdict(list)
        self.yolo_buffer       = defaultdict(list)
        self.yolo_was_missing  = {}

    # ── public entry-points ───────────────────────────────────────────────────
    def feed_sensor(self, sensor: dict) -> list:
        cam    = sensor.get("camera_id", "UNKNOWN")
        s_time = self._parse_time(sensor.get("event_time"))
        if s_time is None:
            self._log.error(f"[{cam}] Unparseable event_time in sensor record, skipping.")
            return []

        self._evict(self.sensor_buffer, cam, s_time)

        matched_yolo = self._find_match(self.yolo_buffer, cam, s_time)
        if matched_yolo:
            if self.yolo_was_missing.get(cam, False):
                self._log.info(f"[{cam}] ✅ YOLO FEED RECOVERED at {s_time.isoformat()}")
                self.yolo_was_missing[cam] = False
            self._log.debug(
                f"[{cam}] Enriched: people={matched_yolo.get('people_count')} "
                f"threat={matched_yolo.get('threat_level')}"
            )
            return [self._build_record(sensor, matched_yolo, s_time, yolo_missing=False)]
        else:
            if not self.yolo_was_missing.get(cam, False):
                self._log.warning(
                    f"[{cam}] ⚠️ YOLO FEED DOWN at {s_time.isoformat()} "
                    f"— sensor-only fallback active."
                )
                self.yolo_was_missing[cam] = True
            else:
                self._log.debug(f"[{cam}] Still in sensor-only fallback at {s_time.isoformat()}")
            self.sensor_buffer[cam].append((s_time, sensor))
            return [self._build_record(sensor, None, s_time, yolo_missing=True)]

    def feed_yolo(self, yolo: dict) -> list:
        cam    = yolo.get("camera_id", "UNKNOWN")
        y_time = self._parse_time(yolo.get("event_time"))
        if y_time is None:
            self._log.error(f"[{cam}] Unparseable event_time in YOLO record, skipping.")
            return []

        self.yolo_buffer[cam].append((y_time, yolo))
        self._evict(self.yolo_buffer, cam, y_time)
        self._log.debug(
            f"[{cam}] Buffered YOLO: people={yolo.get('people_count')} "
            f"threat={yolo.get('threat_level')}"
        )

        # Retroactively enrich buffered sensor records
        results = []
        newly_enriched = 0
        for s_time, sensor in self.sensor_buffer.get(cam, []):
            if abs((s_time - y_time).total_seconds()) <= JOIN_WINDOW_SEC:
                self._log.info(
                    f"[{cam}] 🔄 Late YOLO — retroactively enriching sensor at {s_time.isoformat()}"
                )
                results.append(self._build_record(sensor, yolo, s_time, yolo_missing=False))
                newly_enriched += 1
        if newly_enriched:
            self._log.info(f"[{cam}] Retroactively enriched {newly_enriched} buffered sensor record(s)")
        return results

    # ── internals ─────────────────────────────────────────────────────────────
    def _find_match(self, buf, cam, ref_time):
        for t, rec in buf.get(cam, []):
            if abs((ref_time - t).total_seconds()) <= JOIN_WINDOW_SEC:
                return rec
        return None

    def _build_record(self, sensor, yolo, event_time, yolo_missing):
        sensor_threat    = normalize_threat(sensor.get("threat_level"))
        yolo_threat      = normalize_threat(yolo.get("threat_level")) if yolo else "UNKNOWN"
        effective_threat = (
            sensor_threat
            if THREAT_PRIORITY[sensor_threat] >= THREAT_PRIORITY[yolo_threat]
            else yolo_threat
        )
        return {
            "camera_id":              sensor.get("camera_id"),
            "temperature":            sensor.get("temperature"),
            "motion_detected":        sensor.get("motion_detected"),
            "sensor_threat_level":    sensor_threat,
            "location":               yolo.get("location", "UNKNOWN") if yolo else "UNKNOWN",
            "yolo_people_count":      yolo.get("people_count", 0) if yolo else 0,
            "effective_people_count": yolo.get("people_count", 1) if yolo else 1,
            "avg_people_count":       yolo.get("avg_people_count", 0.0) if yolo else 0.0,
            "vehicle_count":          yolo.get("vehicle_count", 0) if yolo else 0,
            "avg_vehicle_count":      yolo.get("avg_vehicle_count", 0.0) if yolo else 0.0,
            "movement_level":         yolo.get("movement_level", "UNKNOWN") if yolo else "UNKNOWN",
            "avg_movement_score":     yolo.get("avg_movement_score", 0.0) if yolo else 0.0,
            "yolo_threat_level":      yolo_threat,
            "detected_classes":       yolo.get("detected_classes", {}) if yolo else {},
            "total_frames":           yolo.get("total_frames", 0) if yolo else 0,
            "confidence":             yolo.get("confidence", 0.0) if yolo else 0.0,
            "effective_threat_level": effective_threat,
            "event_time":             event_time.isoformat(),
            "yolo_missing":           yolo_missing,
        }

    @staticmethod
    def _parse_time(raw):
        if not raw:
            return None
        try:
            return datetime.fromisoformat(raw)
        except Exception as e:
            logging.getLogger("SensorYoloJoin").error(f"Could not parse time '{raw}': {e}")
            return None

    def _evict(self, buf, cam, ref_time):
        if cam not in buf:
            return
        cutoff  = ref_time - timedelta(seconds=BUFFER_TTL_SEC)
        before  = len(buf[cam])
        buf[cam] = [(t, r) for t, r in buf[cam] if t >= cutoff]
        evicted  = before - len(buf[cam])
        if evicted:
            self._log.debug(f"[{cam}] Evicted {evicted} stale buffer entries")


# ─────────────────────────────────────────────────────────────────────────────
# Anomaly detection  (unchanged logic from the notebook)
# ─────────────────────────────────────────────────────────────────────────────
anomaly_logger = logging.getLogger("AnomalyDetection")


def detect_anomaly(record: dict):
    cam           = record.get("camera_id", "UNKNOWN")
    temp          = record.get("temperature") or 0
    motion        = record.get("motion_detected", False)
    people        = record.get("effective_people_count") or 0
    threat        = record.get("effective_threat_level", "UNKNOWN")
    sensor_threat = record.get("sensor_threat_level", "UNKNOWN")
    yolo_threat   = record.get("yolo_threat_level", "UNKNOWN")
    missing       = record.get("yolo_missing", False)

    if   temp > 40.0:      reason = "HIGH_TEMPERATURE"
    elif motion:           reason = "MOTION_DETECTED"
    elif people > 15:      reason = "CROWD_THRESHOLD"
    elif threat == "HIGH": reason = "HIGH_THREAT"
    elif missing:          reason = "YOLO_FEED_DOWN"
    else:                  reason = None

    if reason:
        threat_source = ""
        if reason == "HIGH_THREAT":
            if sensor_threat == "HIGH" and yolo_threat != "HIGH":
                threat_source = " (driven by SENSOR — YOLO was not HIGH)"
            elif yolo_threat == "HIGH" and sensor_threat != "HIGH":
                threat_source = " (driven by YOLO — sensor was not HIGH)"
            else:
                threat_source = " (both sensor and YOLO reported HIGH)"

        anomaly_logger.warning(
            f"[{cam}] 🚨 ANOMALY: {reason}{threat_source} | "
            f"temp={temp} motion={motion} people={people} "
            f"sensor_threat={sensor_threat} yolo_threat={yolo_threat} missing={missing}"
        )
        return {**record, "anomaly_reason": reason}
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Anomaly Kinesis sink
# ─────────────────────────────────────────────────────────────────────────────
def send_anomaly_to_kinesis(record: dict):
    try:
        record['pipeline_surveillance_sent_at'] = datetime.now(timezone.utc).isoformat()  # ← add this
        kinesis_client.put_record(
            StreamName=ANOMALY_STREAM,
            Data=json.dumps(record).encode("utf-8"),
            PartitionKey=record.get("camera_id", "default"),
        )
        logger.info(
            f"[{record.get('camera_id')}] Anomaly sent to Kinesis: {record.get('anomaly_reason')}"
        )
    except Exception as e:
        logger.error(f"Failed to send anomaly to Kinesis: {e}", exc_info=True)


# ─────────────────────────────────────────────────────────────────────────────
# 5-minute tumbling aggregation  (wall-clock based; no Flink timers needed)
# ─────────────────────────────────────────────────────────────────────────────
class TumblingAggregator:
    """
    Groups records by (camera_id, 5-min window floor) using event_time.
    Call flush_expired() periodically; it emits windows whose end time
    has passed (with a 5-second grace period for late arrivals).
    """

    GRACE_SEC = 5

    def __init__(self):
        self._log    = logging.getLogger("Aggregation")
        # {(camera_id, window_start_sec): [records]}
        self.buckets = defaultdict(list)

    def add(self, record: dict):
        try:
            et = datetime.fromisoformat(record["event_time"])
        except Exception as e:
            self._log.error(f"Could not parse event_time for aggregation: {e}")
            return

        # Floor to WINDOW_SECONDS boundary (epoch-based)
        epoch       = et.replace(tzinfo=timezone.utc).timestamp()
        win_start   = (int(epoch) // WINDOW_SECONDS) * WINDOW_SECONDS
        key         = (record.get("camera_id", "UNKNOWN"), win_start)
        self.buckets[key].append(record)
        self._log.debug(
            f"[{key[0]}] Buffered into window "
            f"{datetime.fromtimestamp(win_start, tz=timezone.utc).isoformat()}"
            f" — bucket size: {len(self.buckets[key])}"
        )

    def flush_expired(self) -> list:
        """Return aggregated window dicts for all windows whose end has passed."""
        now     = datetime.now(timezone.utc).timestamp()
        results = []
        expired = [
            k for k in list(self.buckets)
            if (k[1] + WINDOW_SECONDS + self.GRACE_SEC) < now
        ]
        for key in expired:
            cam, win_start = key
            records  = self.buckets.pop(key)
            win_end  = win_start + WINDOW_SECONDS
            temps    = [r.get("temperature") or 0 for r in records]
            people   = [r.get("effective_people_count") or 0 for r in records]
            vehicles = [r.get("vehicle_count") or 0 for r in records]
            motions  = sum(1 for r in records if r.get("motion_detected"))

            result = {
                "camera_id":         cam,
                "window_start":      datetime.fromtimestamp(win_start, tz=timezone.utc).isoformat(),
                "window_end":        datetime.fromtimestamp(win_end,   tz=timezone.utc).isoformat(),
                "avg_temperature":   round(sum(temps)    / len(temps),    2),
                "max_temperature":   max(temps),
                "avg_people_count":  round(sum(people)   / len(people),   2),
                "max_people_count":  max(people),
                "avg_vehicle_count": round(sum(vehicles) / len(vehicles), 2),
                "max_vehicle_count": max(vehicles),
                "total_events":      len(records),
                "motion_events":     motions,
            }
            self._log.info(
                f"[{cam}] Window closed: events={len(records)} "
                f"avg_temp={result['avg_temperature']} "
                f"max_people={result['max_people_count']} "
                f"max_vehicles={result['max_vehicle_count']} "
                f"motion_events={motions}"
            )
            results.append(result)
        return results


# ─────────────────────────────────────────────────────────────────────────────
# S3 sink  (unchanged from the notebook)
# ─────────────────────────────────────────────────────────────────────────────
class S3JsonSink:
    def __init__(self, bucket, prefix, flush_every=S3_FLUSH_EVERY):
        self.bucket      = bucket
        self.prefix      = prefix
        self.flush_every = flush_every
        self.buffer      = []
        self._log        = logging.getLogger("S3Sink")
        self._log.info(
            f"S3Sink ready → s3://{bucket}/{prefix} (flush every {flush_every} records)"
        )

    def write(self, record: dict):
        self.buffer.append(record)
        if len(self.buffer) >= self.flush_every:
            self.flush()

    def flush(self):
        if not self.buffer:
            return
        try:
            ts      = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            key     = f"{self.prefix}{ts}.json"
            payload = "\n".join(json.dumps(r) for r in self.buffer)
            s3_client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=payload.encode("utf-8"),
                ContentType="application/json",
            )
            self._log.info(f"Flushed {len(self.buffer)} records → s3://{self.bucket}/{key}")
            self.buffer.clear()
        except Exception as e:
            self._log.error(f"S3 flush failed: {e}", exc_info=True)

    def close(self):
        self._log.info("S3Sink closing — flushing remaining records...")
        self.flush()


# ─────────────────────────────────────────────────────────────────────────────
# Kinesis shard iterator helpers
# ─────────────────────────────────────────────────────────────────────────────
def get_shard_iterators(stream_name: str) -> list:
    """Return LATEST iterators for every shard in the stream."""
    shards = kinesis_client.list_shards(StreamName=stream_name)["Shards"]
    iterators = []
    for shard in shards:
        resp = kinesis_client.get_shard_iterator(
            StreamName=stream_name,
            ShardId=shard["ShardId"],
            ShardIteratorType="LATEST",
        )
        iterators.append(resp["ShardIterator"])
        logger.info(f"Shard iterator obtained for {shard['ShardId']}")
    return iterators


def poll_shard(iterator: str) -> tuple:
    """
    Poll one shard; return (records_list, next_iterator).
    next_iterator may be None if the shard is closed.
    """
    try:
        resp     = kinesis_client.get_records(ShardIterator=iterator, Limit=100)
        raw_recs = [r["Data"].decode("utf-8") for r in resp.get("Records", [])]
        next_it  = resp.get("NextShardIterator")
        return raw_recs, next_it
    except kinesis_client.exceptions.ExpiredIteratorException:
        logger.warning("Shard iterator expired — will be refreshed on next cycle")
        return [], None
    except Exception as e:
        logger.error(f"Kinesis poll error: {e}")
        return [], iterator   # keep the old iterator and retry


# ─────────────────────────────────────────────────────────────────────────────
# Main loop
# ─────────────────────────────────────────────────────────────────────────────
_running = True


def _shutdown(signum, frame):
    global _running
    logger.info("Shutdown signal received — draining and exiting...")
    _running = False


signal.signal(signal.SIGTERM, _shutdown)
signal.signal(signal.SIGINT,  _shutdown)


def main():
    logger.info("Starting Surveillance Pipeline (EC2 mode)...")
    cw_log("INFO", "EC2 Surveillance Pipeline starting", {
        "source_stream":  SOURCE_STREAM,
        "anomaly_stream": ANOMALY_STREAM,
        "s3_bucket":      S3_BUCKET,
        "window_minutes": WINDOW_SECONDS // 60,
    })

    # ── initialise components ─────────────────────────────────────────────────
    joiner      = SensorYoloJoiner()
    aggregator  = TumblingAggregator()
    s3_sink     = S3JsonSink(bucket=S3_BUCKET, prefix=S3_PREFIX)

    # ── get initial shard iterators ───────────────────────────────────────────
    shard_iterators = get_shard_iterators(SOURCE_STREAM)
    if not shard_iterators:
        logger.error(f"No shards found in stream '{SOURCE_STREAM}'. Exiting.")
        sys.exit(1)

    cw_log("INFO", "Pipeline components initialized", {
        "components": ["SensorYoloJoiner", "detect_anomaly", "TumblingAggregator", "S3JsonSink"],
        "shards":     len(shard_iterators),
    })

    # ── main poll loop ────────────────────────────────────────────────────────
    while _running:
        loop_start = time.time()

        # Poll every shard
        next_iterators = []
        all_raw        = []
        for it in shard_iterators:
            raw_recs, next_it = poll_shard(it)
            all_raw.extend(raw_recs)
            if next_it:
                next_iterators.append(next_it)
        shard_iterators = next_iterators or get_shard_iterators(SOURCE_STREAM)

        # Process records
        for raw in all_raw:
            record = parse_record(raw)
            if not record:
                continue

            # Drop stale records left in Kinesis buffer after pipeline shutdown
            event_time_raw = record.get("event_time")
            if event_time_raw:
                try:
                    age = (datetime.now(timezone.utc) - datetime.fromisoformat(event_time_raw)).total_seconds()
                    if age > 30:
                        logger.warning(
                            f"Stale record dropped — age={age:.0f}s "
                            f"type={record.get('record_type')} cam={record.get('camera_id')}"
                        )
                        continue
                except Exception:
                    pass  # unparseable timestamp — let it through, joiner will handle it

            rtype = record.get("record_type")

            if rtype == "sensor":
                enriched_list = joiner.feed_sensor(record)
            elif rtype == "yolo":
                enriched_list = joiner.feed_yolo(record)
            else:
                logger.warning(f"Unknown record_type='{rtype}' — skipping")
                continue

            for enriched in enriched_list:
                # Anomaly detection → Kinesis
                anomaly = detect_anomaly(enriched)
                if anomaly:
                    send_anomaly_to_kinesis(anomaly)

                # Feed the 5-min aggregator
                aggregator.add(enriched)

        # Flush any completed windows → S3
        for agg_record in aggregator.flush_expired():
            s3_sink.write(agg_record)

        # Sleep for the remainder of the poll interval
        elapsed = time.time() - loop_start
        sleep_for = max(0.0, POLL_INTERVAL_SEC - elapsed)
        if sleep_for:
            time.sleep(sleep_for)

    # ── graceful shutdown ─────────────────────────────────────────────────────
    # Flush any remaining windows (may be partial)
    for agg_record in aggregator.flush_expired():
        s3_sink.write(agg_record)
    s3_sink.close()
    cw_log("INFO", "EC2 Surveillance Pipeline stopped gracefully")
    logger.info("Pipeline stopped.")


if __name__ == "__main__":
    ensure_log_stream()
    main()