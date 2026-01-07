"""
Frenzy Logging Configuration
Centralized logging for monitoring and debugging
"""
import logging
import os
from datetime import datetime


def setup_logging(app):
    """Configure application logging"""
    
    log_level = os.environ.get('LOG_LEVEL', 'INFO').upper()
    
    formatter = logging.Formatter(
        '[%(asctime)s] %(levelname)s in %(module)s: %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(getattr(logging, log_level))
    
    os.makedirs('/tmp/logs', exist_ok=True)
    file_handler = logging.FileHandler(
        f'/tmp/logs/frenzy_{datetime.now().strftime("%Y%m%d")}.log'
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.INFO)
    
    app.logger.handlers = []
    app.logger.addHandler(console_handler)
    app.logger.addHandler(file_handler)
    app.logger.setLevel(getattr(logging, log_level))
    
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    logging.getLogger('sqlalchemy').setLevel(logging.WARNING)
    
    return app.logger


def log_request(request, response):
    """Log API request for monitoring"""
    from flask import current_app
    
    log_data = {
        'method': request.method,
        'path': request.path,
        'status': response.status_code,
        'user_agent': request.user_agent.string[:100] if request.user_agent else None,
    }
    
    if response.status_code >= 500:
        current_app.logger.error(f"Request failed: {log_data}")
    elif response.status_code >= 400:
        current_app.logger.warning(f"Client error: {log_data}")


def log_error(error, context=None):
    """Log error with context"""
    from flask import current_app
    
    error_data = {
        'error_type': type(error).__name__,
        'error_message': str(error),
        'context': context
    }
    current_app.logger.error(f"Error occurred: {error_data}")


def log_payment_event(event_type, user_id, amount=None, details=None):
    """Log payment-related events for audit"""
    from flask import current_app
    
    payment_log = {
        'event': event_type,
        'user_id': user_id,
        'amount': amount,
        'details': details,
        'timestamp': datetime.utcnow().isoformat()
    }
    current_app.logger.info(f"Payment event: {payment_log}")


def log_wallet_event(event_type, user_id, amount=None, tx_hash=None):
    """Log wallet transaction events for audit"""
    from flask import current_app
    
    wallet_log = {
        'event': event_type,
        'user_id': user_id,
        'amount': amount,
        'tx_hash': tx_hash,
        'timestamp': datetime.utcnow().isoformat()
    }
    current_app.logger.info(f"Wallet event: {wallet_log}")


def log_processing_event(event_type, video_id, stage=None, duration=None):
    """Log video processing events for monitoring"""
    from flask import current_app
    
    processing_log = {
        'event': event_type,
        'video_id': video_id,
        'stage': stage,
        'duration_seconds': duration,
        'timestamp': datetime.utcnow().isoformat()
    }
    current_app.logger.info(f"Processing event: {processing_log}")
