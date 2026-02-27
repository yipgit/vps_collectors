# VPS Collector - Quick Start

## Running Locally (Development)

```bash
# Install dependencies
pip install -r requirements.txt

# Start the API server
python run_api.py

# Access the API
curl http://localhost:5000/api/usage
```

## Running with Docker (Production)

### Quick Start

```bash
# 1. Create keys directory and copy your SSH keys
mkdir -p keys
cp ~/.ssh/your_vps_key keys/dmit_id_rsa
cp ~/.ssh/another_key keys/hostdare_id_rsa
cp ~/.ssh/third_key keys/vps_id_rsa
chmod 600 keys/*

# 2. Update servers.yaml with your VPS details
# (Already configured to use /app/keys/* paths)

# 3. Build and start
docker-compose up -d

# 4. Check logs
docker-compose logs -f

# 5. Test the API
curl http://localhost:5000/api/health
curl http://localhost:5000/api/usage
```

### Configuration

**SSH Key Authentication (Recommended)**

In `servers.yaml`:
```yaml
credentials:
  ssh_host: your-vps.com
  ssh_user: root
  ssh_key_path: /app/keys/your_id_rsa  # Path inside Docker container
```

**SSH Password Authentication**

```yaml
credentials:
  ssh_host: your-vps.com
  ssh_user: root
  ssh_password: your_password
```

For complete documentation, see [DOCKER_SETUP.md](DOCKER_SETUP.md)

## API Endpoints

### GET /api/health
Health check endpoint

**Response:**
```json
{
  "status": "healthy",
  "timestamp": "2026-02-17T07:51:48.123456"
}
```

### GET /api/usage
Get current bandwidth usage for all VPS

**Response:**
```json
{
  "vpss": [
    {
      "hostname": "las.ezai.fun",
      "vendor": "racknerd",
      "ip": "192.168.1.1",
      "used_gb": 2.9,
      "limit_gb": 1536,
      "percent": 0.2,
      "status": "success",
      "last_updated": "2026-02-17T07:51:48.123456"
    }
  ]
}
```

## Directory Structure

```
VPS_Collector/
├── Dockerfile              # Docker image definition
├── docker-compose.yml      # Docker Compose configuration
├── DOCKER_SETUP.md         # Detailed Docker setup guide
├── README.md               # This file
├── servers.yaml            # VPS server configuration
├── config.yaml             # Application configuration
├── run_api.py              # API server entry point
├── requirements.txt        # Python dependencies
├── keys/                   # SSH private keys (not in git)
│   ├── dmit_id_rsa
│   ├── hostdare_id_rsa
│   └── vps_id_rsa
└── src/                    # Source code
    ├── api.py
    ├── aggregator.py
    ├── config.py
    └── collectors/
```

## Security Notes

⚠️ **Important:**
- Never commit SSH keys to version control
- Use `ssh_key_path` instead of `ssh_password` in production
- Mount keys as read-only in Docker (`:ro` flag)
- Set proper permissions: `chmod 600 keys/*`

## Troubleshooting

**Permission denied (publickey)**
- Check key permissions: `chmod 600 keys/*`
- Verify the public key is in `~/.ssh/authorized_keys` on the VPS
- Test manually: `ssh -i keys/dmit_id_rsa root@your-vps.com`

**Connection timeout**
- Check firewall rules on VPS
- Verify VPS is reachable: `ping your-vps.com`
- Check Docker networking: `docker-compose logs vps-collector`

**API returns empty data**
- Check logs: `docker-compose logs -f`
- Verify `servers.yaml` configuration
- Test SSH connection manually

## Support

For detailed documentation on:
- Docker deployment → [DOCKER_SETUP.md](DOCKER_SETUP.md)
- Collector methods → [src/collectors/](src/collectors/)
- API reference → [src/api.py](src/api.py)
