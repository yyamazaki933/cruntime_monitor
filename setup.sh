#!/bin/bash

SCRIPT_DIR=$(cd $(dirname $0); pwd)

pip install natsort
sudo cp cruntime_monitor.py /usr/local/bin/cruntime_monitor
sudo chmod +x /usr/local/bin/cruntime_monitor
