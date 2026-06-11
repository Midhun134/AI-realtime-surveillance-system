#!/bin/bash
# run_all.sh
python3 producer.py &
DATA_PID=$!

python3 producer1.py &
VIDEO_PID=$!

echo "producer1 PID: $DATA_PID"
echo "producer PID: $VIDEO_PID"

# Wait and kill both on Ctrl+C
trap "kill $DATA_PID $VIDEO_PID; exit" SIGINT SIGTERM
wait