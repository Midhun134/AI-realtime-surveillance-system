import subprocess
import json
import os
import time
import signal

VIDEO_DIR  = "/home/ssm-user/kvstreamer/videos"
YOLO_EC2_IP   = "172.31.39.233"   # e.g. 172.31.xx.xx (private IP if same VPC)
YOLO_EC2_PORT = 5000                           # must match what YOLO EC2 listens on

VIDEOS = [
    os.path.join(VIDEO_DIR, f)
    for f in os.listdir(VIDEO_DIR)
    if f.endswith(".mp4")
]

if not VIDEOS:
    raise Exception("No videos found in video directory")


def get_video_properties(video_path):
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_streams", video_path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    info   = json.loads(result.stdout)
    for stream in info["streams"]:
        if stream["codec_type"] == "video":
            width   = stream["width"]
            height  = stream["height"]
            fps_raw = stream["r_frame_rate"]
            fps     = int(eval(fps_raw))
            return width, height, fps
    raise Exception(f"Could not read video properties from {video_path}")


def stream_video(video_path):
    print(f"Streaming: {video_path}")
    width, height, fps = get_video_properties(video_path)
    print(f"Properties — Width: {width}, Height: {height}, FPS: {fps}")

    pipeline = (
           f'gst-launch-1.0 -v '
           f'filesrc location="{video_path}" ! '
           f'qtdemux ! '
           f'h264parse config-interval=-1 ! '
           f'video/x-h264,stream-format=byte-stream,alignment=au ! '
           f'udpsink host={YOLO_EC2_IP} port={YOLO_EC2_PORT} sync=false'
               )
    print(f"Running: {pipeline}")

    process = subprocess.Popen(
        pipeline,
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )

    try:
        stdout, stderr = process.communicate()
        if process.returncode != 0:
            print(f"GStreamer error: {stderr.decode()}")
    except KeyboardInterrupt:
        print(f"\nStopping stream: {video_path}")
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()




# Main loop
try:
    while True:
        for video in VIDEOS:
            try:
                stream_video(video)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                print(f"Error streaming {video}: {e}")
                time.sleep(5)
except KeyboardInterrupt:
    print("\nStreaming stopped by user. Exiting cleanly.")