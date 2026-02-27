FROM python:3.11-slim

WORKDIR /app

# Install system dependencies + Chromium for Selenium-based collectors
RUN apt-get update && apt-get install -y \
    curl \
    chromium \
    chromium-driver \
    xvfb \
    && rm -rf /var/lib/apt/lists/*

# Tell undetected_chromedriver / selenium where to find the binaries
ENV CHROME_BIN=/usr/bin/chromium
ENV CHROMEDRIVER_PATH=/usr/bin/chromedriver

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY src/ ./src/
COPY config.yaml servers.yaml run_api.py ./

# Create directories for SSH keys
RUN mkdir -p /app/keys && chmod 700 /app/keys

# Expose API port
EXPOSE 5000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:5000/api/health || exit 1

# Run the API server
CMD ["python", "run_api.py"]
