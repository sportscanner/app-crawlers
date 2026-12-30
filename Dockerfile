# Use an official Python runtime as a parent image
FROM python:3.11-slim-bookworm

# Set the working directory to /app
WORKDIR /app

# Shared libraries Chromium needs, and nothing else: every crawl job downloads
# this image, about 15,000 times a month.
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates \
    libglib2.0-0 libnss3 libnspr4 libdbus-1-3 libatk1.0-0 \
    libatk-bridge2.0-0 libexpat1 libatspi2.0-0 libx11-6 \
    libxcomposite1 libxdamage1 libxext6 libxfixes3 libxrandr2 \
    libgbm1 libdrm2 libxcb1 libxkbcommon0 libasound2 libcups2 \
    libpango-1.0-0 libcairo2 fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# Dependencies come before the source, so a commit that only changes code reuses
# every layer up to the final COPY.
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/uv
COPY requirements.txt .
# black is not only a dev tool: sportscanner/analytics/consecutive.py imports it.
RUN uv pip install --system --no-cache --compile-bytecode -r requirements.txt black

# Only the headless build of Chromium. Playwright 1.49 launches this one for
# headless=True, so the full browser was never used.
RUN playwright install --only-shell chromium

# Set the timezone to Europe/London
ENV TZ=Europe/London
# Give freed memory back to the system. By default each thread keeps its own pool and
# large blocks stay in the process: on the 512MB API server the planning snapshots alone
# settled at 140MB instead of 60MB.
ENV MALLOC_ARENA_MAX=2 MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# Replaces `pip install -e .`, which would need a RUN after the source is copied.
ENV PYTHONPATH=/app

# Lets a crawl server clear out old versions of this image and nothing else.
LABEL app=sportscanner-crawlers

# Keep this last. With --link and no RUN after it, a cached build adds one small
# layer without downloading or unpacking the ones below.
COPY --link . .

# Expose the port that Streamlit will run on
EXPOSE 80

CMD ["fastapi", "run", "sportscanner/api/root.py", "--port", "80"]

