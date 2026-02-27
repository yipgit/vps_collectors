#!/usr/bin/env python3
"""Run the VPS Collector API server"""
import sys
import os

# Add src directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from src.api import app

if __name__ == '__main__':
    print("=" * 60)
    print("VPS Collector API Server")
    print("=" * 60)
    print("Starting on http://0.0.0.0:5000")
    print("")
    print("Available endpoints:")
    print("  GET  /api/health  - Health check")
    print("  GET  /api/usage   - Current bandwidth usage for all VPS")
    print("")
    print("Press Ctrl+C to stop")
    print("=" * 60)
    print("")
    
    app.run(host='0.0.0.0', port=5000, debug=True)
