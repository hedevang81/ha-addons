ARG BUILD_FROM
FROM ${BUILD_FROM}
ENV DEBIAN_FRONTEND=noninteractive TZ=Europe/Copenhagen PYTHONUNBUFFERED=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends xvfb x11vnc novnc tzdata \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "aiohttp>=3.9,<4" "playwright==1.49.1" \
 && python3 -c "import playwright, aiohttp"
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY robot.py run.sh /app/
RUN chmod +x /app/run.sh
CMD ["/app/run.sh"]
