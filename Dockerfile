# Use an official Python runtime as a parent image
FROM python:3.11-slim-bookworm

# Set the working directory to /app
WORKDIR /app

# Install necessary system dependencies for Playwright's Chromium
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl vim dnsutils ca-certificates gnupg make iputils-ping \
    libglib2.0-0 libnss3 libnspr4 libdbus-1-3 libatk1.0-0 \
    libatk-bridge2.0-0 libexpat1 libatspi2.0-0 libx11-6 \
    libxcomposite1 libxdamage1 libxext6 libxfixes3 libxrandr2 \
    libgbm1 libdrm2 libxcb1 libxkbcommon0 libasound2 \
    fonts-liberation libcurl4 xdg-utils \
    && apt-get clean && rm -rf /var/lib/apt/lists/*  # Clean up

# Install Playwright system dependencies
RUN apt-get update && apt-get install -y \
    libnss3 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libpango-1.0-0 \
    libcairo2 \
    libasound2 \
    libatspi2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Dependencies come before the source, so a commit that only changes code reuses
# every layer up to the final COPY.
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/uv
COPY requirements.txt .
# black is not only a dev tool: sportscanner/analytics/consecutive.py imports it.
RUN uv pip install --system --no-cache --compile-bytecode -r requirements.txt black

# Install Playwright browsers
RUN playwright install --with-deps chromium && rm -rf /var/lib/apt/lists/*

# Set the timezone to Europe/London
ENV TZ=Europe/London
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# Replaces `pip install -e .`, which would need a RUN after the source is copied.
ENV PYTHONPATH=/app

# Keep this last. With --link and no RUN after it, a cached build adds one small
# layer without downloading or unpacking the ones below.
COPY --link . .

# Expose the port that Streamlit will run on
EXPOSE 80

CMD ["fastapi", "run", "sportscanner/api/root.py", "--port", "80"]

