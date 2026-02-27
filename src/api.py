"""Flask REST API for VPS bandwidth monitoring."""

import logging
from flask import Flask, jsonify, request
from typing import Optional

from .config import get_config
from .aggregator import BandwidthAggregator
from .database import get_database

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)

# Initialize components
config = get_config()
aggregator = BandwidthAggregator()
db = get_database()


@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint.
    
    Returns:
        JSON response with health status
    """
    return jsonify({
        'status': 'healthy',
        'service': 'VPS Traffic Collector',
        'version': '1.0.0'
    })


@app.route('/api/usage', methods=['GET'])
def get_all_usage():
    """Get current bandwidth usage for all VPSs.
    
    Query Parameters:
        force_refresh: Set to 'true' to bypass cache
        parallel: Set to 'false' to collect sequentially
    
    Returns:
        JSON response with bandwidth data for all VPSs
    """
    try:
        # Get query parameters
        force_refresh = request.args.get('force_refresh', 'false').lower() == 'true'
        parallel = request.args.get('parallel', 'true').lower() == 'true'
        
        # Clear cache if force refresh
        if force_refresh:
            logger.info("Force refresh requested, clearing caches")
            for collector in aggregator.collectors.values():
                collector.clear_cache()
            aggregator.dns_resolver.clear_cache()
        
        # Collect bandwidth data
        result = aggregator.collect_all(parallel=parallel)
        
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"Error in get_all_usage: {e}", exc_info=True)
        return jsonify({
            'error': str(e),
            'status': 'failed'
        }), 500


@app.route('/api/summary', methods=['GET'])
def get_summary():
    """Get a compact summary of bandwidth usage for all VPSs.

    Returns one row per VPS with just: hostname, vendor, used_gb,
    limit_gb, percent, status, and error (if any).
    """
    try:
        force_refresh = request.args.get('force_refresh', 'false').lower() == 'true'
        if force_refresh:
            for collector in aggregator.collectors.values():
                collector.clear_cache()
            aggregator.dns_resolver.clear_cache()

        result = aggregator.collect_all(parallel=True)

        rows = []
        for vps in result.get('vpss', []):
            bw = vps.get('bandwidth') or {}
            rows.append({
                'hostname':  vps.get('hostname'),
                'vendor':    vps.get('vendor'),
                'used_gb':   bw.get('used_gb'),
                'limit_gb':  bw.get('limit_gb'),
                'percent':   bw.get('percent'),
                'status':    vps.get('status'),
                'error':     vps.get('error'),
            })

        return jsonify({
            'timestamp':        result.get('timestamp'),
            'total_vps_count':  result.get('total_vps_count'),
            'successful_count': result.get('successful_count'),
            'failed_count':     result.get('failed_count'),
            'vpss':             rows,
        })

    except Exception as e:
        logger.error(f"Error in get_summary: {e}", exc_info=True)
        return jsonify({'error': str(e), 'status': 'failed'}), 500


@app.route('/api/usage/<hostname>', methods=['GET'])
def get_single_usage(hostname: str):
    """Get current bandwidth usage for a specific VPS.
    
    Args:
        hostname: VPS hostname
    
    Returns:
        JSON response with bandwidth data
    """
    try:
        # Find VPS config
        vps_config = config.get_vps_by_hostname(hostname)
        if not vps_config:
            return jsonify({
                'error': f'VPS not found: {hostname}',
                'status': 'failed'
            }), 404
        
        # Collect data
        result = aggregator.collect_single_vps(vps_config)
        
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"Error in get_single_usage for {hostname}: {e}", exc_info=True)
        return jsonify({
            'error': str(e),
            'status': 'failed'
        }), 500


@app.route('/api/history/<hostname>', methods=['GET'])
def get_history(hostname: str):
    """Get historical bandwidth data for a specific VPS.
    
    Args:
        hostname: VPS hostname
    
    Query Parameters:
        days: Number of days of history (default: 30)
        limit: Maximum number of records (optional)
    
    Returns:
        JSON response with historical data
    """
    try:
        # Get query parameters
        days = int(request.args.get('days', 30))
        limit = request.args.get('limit')
        if limit:
            limit = int(limit)
        
        # Get VPS config to verify it exists
        vps_config = config.get_vps_by_hostname(hostname)
        if not vps_config:
            return jsonify({
                'error': f'VPS not found: {hostname}',
                'status': 'failed'
            }), 404
        
        # Get historical data from database
        records = db.get_history(hostname, days, limit)
        
        return jsonify({
            'hostname': hostname,
            'days': days,
            'record_count': len(records),
            'history': [record.to_dict() for record in records]
        })
        
    except ValueError as e:
        return jsonify({
            'error': f'Invalid parameter: {e}',
            'status': 'failed'
        }), 400
    except Exception as e:
        logger.error(f"Error in get_history for {hostname}: {e}", exc_info=True)
        return jsonify({
            'error': str(e),
            'status': 'failed'
        }), 500


@app.route('/api/stats', methods=['GET'])
def get_stats():
    """Get statistics about the collector.
    
    Returns:
        JSON response with statistics
    """
    try:
        # Get cache stats from collectors
        collector_stats = {
            name: collector.get_cache_stats()
            for name, collector in aggregator.collectors.items()
        }
        
        # Get DNS cache stats
        dns_stats = aggregator.dns_resolver.get_cache_stats()
        
        # Get database stats
        all_records = db.get_all_latest_records()
        
        return jsonify({
            'configured_vpss': len(config.vpss),
            'latest_records': len(all_records),
            'collector_cache': collector_stats,
            'dns_cache': dns_stats,
        })
        
    except Exception as e:
        logger.error(f"Error in get_stats: {e}", exc_info=True)
        return jsonify({
            'error': str(e),
            'status': 'failed'
        }), 500


@app.errorhandler(404)
def not_found(error):
    """Handle 404 errors."""
    return jsonify({
        'error': 'Endpoint not found',
        'status': 'failed'
    }), 404


@app.errorhandler(500)
def internal_error(error):
    """Handle 500 errors."""
    logger.error(f"Internal server error: {error}")
    return jsonify({
        'error': 'Internal server error',
        'status': 'failed'
    }), 500


def main():
    """Main entry point for the application."""
    logger.info("Starting VPS Traffic Collector API")
    logger.info(f"Configured VPSs: {len(config.vpss)}")
    
    app.run(
        host=config.app_host,
        port=config.app_port,
        debug=config.app_debug
    )


if __name__ == '__main__':
    main()
