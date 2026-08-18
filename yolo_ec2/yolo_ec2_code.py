import cv2
import json
import time
import boto3
import logging
import numpy as np
from datetime import datetime, timezone
from ultralytics import YOLO
from collections import deque
import threading

# ─────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────
UDP_PORT           = 5000
KINESIS_STREAM     = "surveillance-stream"         # your Kinesis Data Stream name
AWS_REGION         = "ap-south-1"
CAMERA_ID          = "CAM-01"                  # change per EC2/camera if you have multiple
LOCATION           = "Main Entrance"           # human-readable location label
MODEL_PATH         = "yolov8n.pt"              # auto-downloads on first run
CONFIDENCE         = 0.4                       # minimum detection confidence
SEND_INTERVAL_SEC  = 5                         # how often to flush a summary to Kinesis
MOVEMENT_HISTORY   = 10                        # frames to track for movement detection
TARGET_FPS = 18  # match your video's actual FPS
FRAME_INTERVAL = 1.0 / TARGET_FPS
# Classes to highlight in logs (all are still detected and sent)
PRIORITY_CLASSES = {
    "person", "car", "truck", "bus", "motorcycle",
    "bicycle", "boat", "train"
}

# YOLO class IDs for vehicles (COCO dataset)
VEHICLE_CLASS_IDS = {2, 3, 5, 6, 7}   # car, motorcycle, bus, train, truck

# ─────────────────────────────────────────────
# AWS Clients
# ─────────────────────────────────────────────
kinesis = boto3.client('kinesis', region_name=AWS_REGION)

# ─────────────────────────────────────────────
# CloudWatch Config
# ─────────────────────────────────────────────
logs_client = boto3.client('logs', region_name=AWS_REGION)
LOG_GROUP   = 'Realtime-AI-Surveilliance'
YOLO_STREAM = 'yolo-ec2-logs'

logging.basicConfig(
    level  = logging.INFO,
    format = '%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)


def ensure_log_stream():
    try:
        logs_client.create_log_stream(
            logGroupName  = LOG_GROUP,
            logStreamName = YOLO_STREAM
        )
    except logs_client.exceptions.ResourceAlreadyExistsException:
        pass
    except Exception as e:
        logger.warning(f"Could not ensure log stream: {e}")


def cw_log(level: str, message: str, extra: dict = None):
    """Send a system/health log to CloudWatch. Never call this with detection data."""
    try:
        entry = {
            "level"    : level,
            "message"  : message,
            "camera_id": CAMERA_ID,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        if extra:
            entry.update(extra)

        logs_client.put_log_events(
            logGroupName  = LOG_GROUP,
            logStreamName = YOLO_STREAM,
            logEvents     = [{
                'timestamp': int(time.time() * 1000),
                'message'  : json.dumps(entry)
            }]
        )
        # Also mirror to terminal
        logger.log(getattr(logging, level if level != 'CRITICAL' else 'CRITICAL', logging.INFO), message)

    except Exception as e:
        logger.error(f"CloudWatch log failed: {e}")


# ─────────────────────────────────────────────
# Movement Detector
# ─────────────────────────────────────────────
class MovementDetector:
    """
    Detects movement by comparing centroid positions of tracked
    people/objects across recent frames using a rolling history.
    """
    def __init__(self, history_len: int = MOVEMENT_HISTORY):
        self.history      = deque(maxlen=history_len)   # list of centroid sets per frame
        self.movement_score = 0.0

    def update(self, boxes, class_ids):
        """
        Extract centroids for people in this frame and compare
        with the previous frame to estimate movement.
        """
        centroids = []
        for box, cls in zip(boxes, class_ids):
            if cls == 0:   # person class
                x1, y1, x2, y2 = box
                cx = (x1 + x2) / 2
                cy = (y1 + y2) / 2
                centroids.append((cx, cy))

        self.history.append(centroids)

        # Need at least 2 frames to compute movement
        if len(self.history) < 2:
            self.movement_score = 0.0
            return

        prev = self.history[-2]
        curr = self.history[-1]

        if not prev or not curr:
            self.movement_score = 0.0
            return

        # Average displacement of closest centroid pairs
        displacements = []
        for c1 in curr:
            if prev:
                dists = [np.sqrt((c1[0]-c0[0])**2 + (c1[1]-c0[1])**2) for c0 in prev]
                displacements.append(min(dists))

        self.movement_score = float(np.mean(displacements)) if displacements else 0.0

    def is_moving(self, threshold: float = 15.0) -> bool:
        return self.movement_score > threshold

    def level(self) -> str:
        if   self.movement_score > 60: return "HIGH"
        elif self.movement_score > 25: return "MEDIUM"
        elif self.movement_score > 10: return "LOW"
        else:                          return "NONE"


# ─────────────────────────────────────────────
# Kinesis Publisher
# ─────────────────────────────────────────────
def send_to_kinesis(payload: dict):
    try:
        kinesis.put_record(
            StreamName   = KINESIS_STREAM,
            Data         = json.dumps(payload),
            PartitionKey = payload.get("camera_id", "default")
        )
        cw_log('INFO', 'Data flushed to Kinesis successfully', {
            'stream'      : KINESIS_STREAM,
            'total_frames': payload.get('total_frames')
        })

    except kinesis.exceptions.ProvisionedThroughputExceededException:
        cw_log('WARN', 'Kinesis throughput limit hit — record dropped', {
            'stream': KINESIS_STREAM
        })
    except Exception as e:
        cw_log('ERROR', 'Failed to send data to Kinesis', {
            'stream': KINESIS_STREAM,
            'error' : str(e)
        })


# ─────────────────────────────────────────────
# Frame Processor
# ─────────────────────────────────────────────
class FrameProcessor:
    def __init__(self):
        try:
            self.model = YOLO(MODEL_PATH)
            self.frame_count = 0
            self.last_send_time = time.time()
            self.last_frame_time = time.time()
            self.movement_detector = MovementDetector()
            self.reset_window()
            cw_log('INFO', 'YOLOv8n model loaded successfully', {
                'model_path': MODEL_PATH,
                'confidence': CONFIDENCE
            })
        except Exception as e:
            cw_log('CRITICAL', 'YOLOv8n model failed to load', {
                'model_path': MODEL_PATH,
                'error'     : str(e)
            })
            raise

    def reset_window(self):
        self.window_people_counts  = []
        self.window_vehicle_counts = []
        self.window_class_counts   = {}   # {class_name: max_seen_in_window}
        self.window_movement_scores= []
        self.window_start          = datetime.now(timezone.utc).isoformat()
        self.window_confidences = []

    def process_frame(self, frame: np.ndarray):
        # Rate limit — skip frames to maintain TARGET_FPS
        now = time.time()
        if now - self.last_frame_time < FRAME_INTERVAL:
            return  # drop this frame, too soon
        self.last_frame_time = now
        self.frame_count += 1

        try:
            results   = self.model(frame, conf=CONFIDENCE, verbose=False)

            boxes              = []
            class_ids          = []
            frame_confidences  = []

            people_count  = 0
            vehicle_count = 0
            class_tally   = {}

            for result in results:
                for box in result.boxes:
                    cls_id   = int(box.cls[0])
                    cls_name = self.model.names[cls_id]
                    conf     = float(box.conf[0])
                    xyxy     = box.xyxy[0].tolist()

                    boxes.append(xyxy)
                    class_ids.append(cls_id)
                    frame_confidences.append(conf)

                    class_tally[cls_name] = class_tally.get(cls_name, 0) + 1

                    if cls_id == 0:
                        people_count += 1

                    if cls_id in VEHICLE_CLASS_IDS:
                        vehicle_count += 1

            # Update movement
            self.movement_detector.update(boxes, class_ids)

            # Average confidence for this frame
            avg_frame_confidence = (
                sum(frame_confidences) / len(frame_confidences)
                if frame_confidences
                else 0.0
            )

            # Accumulate into window
            self.window_people_counts.append(people_count)
            self.window_vehicle_counts.append(vehicle_count)
            self.window_movement_scores.append(
                self.movement_detector.movement_score
            )
            self.window_confidences.append(avg_frame_confidence)

            for cls_name, count in class_tally.items():
                self.window_class_counts[cls_name] = max(
                    self.window_class_counts.get(cls_name, 0),
                    count
                )

        except Exception as e:
            cw_log('ERROR', 'YOLO inference failed on a frame', {
                'frame_number': self.frame_count,
                'error'       : str(e)
            })
            return  # skip bad frame, don't crash the loop

        # Flush to Kinesis every SEND_INTERVAL_SEC
        now = time.time()
        if now - self.last_send_time >= SEND_INTERVAL_SEC:
            self.flush_to_kinesis()
            self.last_send_time = now
    def flush_to_kinesis(self):
        if not self.window_people_counts:
            return

        avg_people   = round(float(np.mean(self.window_people_counts)),  2)
        max_people   = int(np.max(self.window_people_counts))
        avg_vehicles = round(float(np.mean(self.window_vehicle_counts)), 2)
        max_vehicles = int(np.max(self.window_vehicle_counts))
        avg_movement = round(float(np.mean(self.window_movement_scores)), 2)
        mov_level    = self.movement_detector.level()
        avg_confidence = round(float(np.mean(self.window_confidences)), 2) if self.window_confidences else 0.0

        # Derive a simple threat score based on counts + movement
        threat_score = "LOW"
        if max_people > 4 or mov_level == "HIGH":
            threat_score = "HIGH"
        elif max_people > 3 or mov_level == "MEDIUM":
            threat_score = "MEDIUM"

        payload = {
            "record_type": "yolo",
            "camera_id"        : CAMERA_ID,
            "location"         : LOCATION,
            "window_start"     : self.window_start,
            "window_end"       : datetime.now(timezone.utc).isoformat(),
            "people_count"     : max_people,            # max seen in window
            "avg_people_count" : avg_people,
            "vehicle_count"    : max_vehicles,
            "avg_vehicle_count": avg_vehicles,
            "movement_level"   : mov_level,
            "avg_movement_score": avg_movement,
            "threat_level"     : threat_score,          # 1=LOW 2=MEDIUM 3=HIGH
            "detected_classes" : self.window_class_counts,
            "total_frames"     : len(self.window_people_counts),
            "event_time"        : datetime.now(timezone.utc).isoformat(),
            "confidence"       : avg_confidence
        }

        # Log based on threat level
        if threat_score == "HIGH":
            logger.critical(
                f"[THREAT:HIGH] camera={CAMERA_ID} people={max_people} "
                f"movement={mov_level} classes={list(self.window_class_counts.keys())}"
            )
        elif threat_score == "MEDIUM":
            logger.warning(
                f"[THREAT:MEDIUM] camera={CAMERA_ID} people={max_people} "
                f"movement={mov_level}"
            )
        else:
            logger.info(
                f"[THREAT:LOW] camera={CAMERA_ID} people={max_people} "
                f"movement={mov_level}"
            )

        send_to_kinesis(payload)
        self.reset_window()


# ─────────────────────────────────────────────
# UDP Stream Receiver
# ─────────────────────────────────────────────
def receive_and_process():
    ensure_log_stream()

    def open_cap():
        return cv2.VideoCapture(
            f"udp://@:{UDP_PORT}?overrun_nonfatal=1&fifo_size=1000000",
            cv2.CAP_FFMPEG
        )

    cap = open_cap()
    if not cap.isOpened():
        cw_log('CRITICAL', 'Failed to open UDP stream', {'port': UDP_PORT})
        return

    cw_log('INFO', 'UDP stream opened successfully', {'port': UDP_PORT})
    processor = FrameProcessor()

    # Shared state for threaded read
    result_holder = {'ret': False, 'frame': None, 'done': False}

    def read_frame():
        result_holder['ret'], result_holder['frame'] = cap.read()
        result_holder['done'] = True

    FRAME_TIMEOUT = 3.0  # seconds — if no frame arrives, stream is dead

    try:
        while True:
            result_holder['done'] = False
            t = threading.Thread(target=read_frame, daemon=True)
            t.start()
            t.join(timeout=FRAME_TIMEOUT)

            if not result_holder['done']:
                # cap.read() blocked for FRAME_TIMEOUT — stream is dead
                cw_log('WARN', 'cap.read() returned False — reopening stream', {'port': UDP_PORT})
                cap.release()
                time.sleep(2)
                cap = open_cap()
                continue

            if not result_holder['ret']:
                cw_log('WARN', 'cap.read() returned False', {'port': UDP_PORT})
                time.sleep(0.1)
                continue

            processor.process_frame(result_holder['frame'])

    except KeyboardInterrupt:
        cw_log('INFO', 'YOLO receiver shut down manually by user')
    except Exception as e:
        cw_log('CRITICAL', 'Unexpected crash in receive loop', {'error': str(e)})
        raise
    finally:
        cap.release()
# ─────────────────────────────────────────────
# Entry Point
# ─────────────────────────────────────────────
if __name__ == "__main__":
    receive_and_process()