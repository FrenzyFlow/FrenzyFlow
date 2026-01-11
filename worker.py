#!/usr/bin/env python3
"""
RQ Worker - Background job processor for Frenzy.

Run this script to start processing queued jobs.
Jobs are processed in a separate process from the web server.
"""

import os
import sys
import logging
import redis
from rq import Worker, Queue

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def get_queue_name() -> str:
    """Get environment-scoped queue name to prevent cross-environment job processing."""
    env = os.environ.get('REPLIT_DEPLOYMENT', 'development')
    if env == '1' or env.lower() == 'production':
        return 'clips:prod'
    return 'clips:dev'


def main():
    """Start the RQ worker."""
    redis_url = os.environ.get('REDIS_URL')
    
    if not redis_url:
        logger.error("REDIS_URL environment variable not set")
        sys.exit(1)
    
    try:
        conn = redis.from_url(redis_url)
        conn.ping()
        logger.info("Connected to Redis")
    except Exception as e:
        logger.error(f"Failed to connect to Redis: {e}")
        sys.exit(1)
    
    clips_queue = get_queue_name()
    queues = [clips_queue, 'default']
    queue_objs = [Queue(q, connection=conn) for q in queues]
    
    worker = Worker(queue_objs, connection=conn)
    
    logger.info(f"Starting worker, listening on queues: {queues}")
    logger.info("Press Ctrl+C to stop")
    
    worker.work(with_scheduler=False)


if __name__ == '__main__':
    main()
