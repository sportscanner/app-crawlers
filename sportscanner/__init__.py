"""Slot times and `last_refreshed` are stored as UK time without an offset, and
written with `datetime.now()`. Pin this process to the UK clock so a crawl server on
UTC, or a laptop abroad, stores the same time as the Docker image (TZ=Europe/London).
"""

import os
import time

os.environ["TZ"] = "Europe/London"
if hasattr(time, "tzset"):  # not on Windows
    time.tzset()
