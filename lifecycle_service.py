"""
Customer Lifecycle Map Service

Computes lifecycle state from user data and drives UI surfaces.
States: anonymous, signed_up, activated, active, declining, low_credits, 
        credits_exhausted, payment_failed, canceled, expired, reactivated
"""

from datetime import datetime, timedelta
from flask_login import current_user


LIFECYCLE_STATES = {
    'anonymous': 'Anonymous visitor',
    'signed_up': 'Signed up but not activated',
    'activated': 'Completed first value action',
    'active': 'Active recent user',
    'declining': 'Active but declining usage',
    'low_credits': 'Credits below 20%',
    'credits_exhausted': 'Credits at 0',
    'payment_failed': 'Payment failed, needs attention',
    'canceled': 'Subscription canceled, in grace period',
    'expired': 'Grace period ended, restricted',
    'reactivated': 'Recently reactivated subscription'
}

CANCELLATION_REASONS = [
    {'id': 'too_expensive', 'label': 'Too expensive'},
    {'id': 'not_using_enough', 'label': "I'm not using it enough"},
    {'id': 'missing_features', 'label': 'Missing features I need'},
    {'id': 'found_alternative', 'label': 'Found a better alternative'},
    {'id': 'temporary_pause', 'label': 'Just need a temporary break'},
    {'id': 'technical_issues', 'label': 'Technical issues'},
    {'id': 'other', 'label': 'Other reason'}
]


def compute_lifecycle_state(user):
    """
    Compute the lifecycle state for a user based on their data.
    Returns a dict with state, allowed_actions, recommended_actions, and banners.
    """
    if not user or not user.is_authenticated:
        return {
            'lifecycle_state': 'anonymous',
            'allowed_actions': ['signup', 'login'],
            'recommended_actions': [{'action': 'signup', 'label': 'Create free account'}],
            'blocking_flags': [],
            'banners': []
        }
    
    now = datetime.now()
    
    credits_limit = user.credits_limit if user.credits_limit and user.credits_limit > 0 else 60
    credits_used = user.credits_used or 0
    credits_remaining = max(0, credits_limit - credits_used)
    credits_percentage = (credits_remaining / credits_limit * 100) if credits_limit > 0 else 0
    
    is_paid = user.subscription_tier and user.subscription_tier.lower() not in ['free', '']
    
    has_payment_failed = user.payment_failed_at is not None
    is_canceled = user.subscription_canceled_at is not None
    is_in_grace = user.grace_period_ends_at and user.grace_period_ends_at > now
    is_expired = user.grace_period_ends_at and user.grace_period_ends_at <= now
    is_restricted = getattr(user, 'is_restricted', False)
    
    has_imported_video = hasattr(user, 'videos') and len(user.videos) > 0 if hasattr(user, 'videos') else False
    has_generated_clip = False
    if has_imported_video:
        from models import Clip
        has_generated_clip = Clip.query.join(Clip.video).filter_by(user_id=user.id).count() > 0
    
    state = 'active'
    blocking_flags = []
    banners = []
    allowed_actions = ['view_library', 'download_clips', 'view_billing', 'get_support']
    recommended_actions = []
    
    if has_payment_failed:
        state = 'payment_failed'
        blocking_flags.append('generation_blocked')
        banners.append({
            'type': 'payment_failed',
            'severity': 'error',
            'title': 'Payment Failed',
            'message': 'Your last payment failed. Please update your payment method.',
            'cta': {'text': 'Update Payment', 'url': '/billing'}
        })
        recommended_actions.append({'action': 'update_payment', 'label': 'Update payment method', 'priority': 1})
    
    elif is_expired or (is_restricted and not is_in_grace):
        state = 'expired'
        blocking_flags.append('generation_blocked')
        blocking_flags.append('features_restricted')
        banners.append({
            'type': 'subscription_expired',
            'severity': 'error',
            'title': 'Subscription Expired',
            'message': 'Your subscription has expired. Reactivate to continue generating clips.',
            'cta': {'text': 'Reactivate', 'url': '/pricing'}
        })
        allowed_actions = ['view_library', 'download_clips', 'reactivate']
        recommended_actions.append({'action': 'reactivate', 'label': 'Reactivate subscription', 'priority': 1})
    
    elif is_canceled and is_in_grace:
        state = 'canceled'
        days_left = (user.grace_period_ends_at - now).days
        banners.append({
            'type': 'subscription_expiring',
            'severity': 'warning',
            'title': 'Subscription Ending',
            'message': f'Your subscription ends in {days_left} days. Reactivate to keep creating clips.',
            'cta': {'text': 'Reactivate', 'url': '/pricing'}
        })
        allowed_actions.extend(['generate_clips', 'reactivate'])
        recommended_actions.append({'action': 'reactivate', 'label': 'Reactivate subscription', 'priority': 2})
    
    elif credits_remaining <= 0:
        state = 'credits_exhausted'
        blocking_flags.append('generation_blocked')
        banners.append({
            'type': 'credits_exhausted',
            'severity': 'warning',
            'title': 'Credits Exhausted',
            'message': "You've used all your credits for this billing period.",
            'cta': {'text': 'Get More Credits', 'url': '/billing'}
        })
        allowed_actions.extend(['refill_credits', 'upgrade_plan'])
        recommended_actions.append({'action': 'refill_credits', 'label': 'Buy more credits', 'priority': 1})
        if user.subscription_tier == 'free' or not is_paid:
            recommended_actions.append({'action': 'upgrade_plan', 'label': 'Upgrade for more credits', 'priority': 2})
    
    elif credits_percentage <= 20:
        state = 'low_credits'
        banners.append({
            'type': 'low_credits',
            'severity': 'warning',
            'title': 'Low Credits',
            'message': f'You have {credits_remaining} credits remaining ({int(credits_percentage)}% of your limit).',
            'cta': {'text': 'Get More Credits', 'url': '/billing'}
        })
        allowed_actions.extend(['generate_clips', 'refill_credits', 'upgrade_plan'])
        recommended_actions.append({'action': 'refill_credits', 'label': 'Top up credits', 'priority': 3})
    
    else:
        if not has_imported_video:
            state = 'signed_up'
            recommended_actions.append({'action': 'import_video', 'label': 'Import your first video', 'priority': 1})
        elif not has_generated_clip:
            state = 'activated'
            recommended_actions.append({'action': 'generate_clips', 'label': 'Generate your first clip', 'priority': 1})
        else:
            state = 'active'
        
        allowed_actions.extend(['generate_clips', 'import_video', 'upload_video'])
    
    if is_paid and 'generation_blocked' not in blocking_flags:
        allowed_actions.append('cancel_subscription')
    
    recommended_actions.sort(key=lambda x: x.get('priority', 99))
    
    return {
        'lifecycle_state': state,
        'state_description': LIFECYCLE_STATES.get(state, 'Unknown state'),
        'allowed_actions': list(set(allowed_actions)),
        'recommended_actions': recommended_actions,
        'blocking_flags': blocking_flags,
        'banners': banners,
        'credits': {
            'used': credits_used,
            'remaining': credits_remaining,
            'limit': credits_limit,
            'percentage': round(credits_percentage, 1)
        },
        'subscription': {
            'tier': user.subscription_tier or 'free',
            'is_paid': is_paid,
            'is_canceled': is_canceled,
            'is_in_grace': is_in_grace,
            'grace_period_ends_at': user.grace_period_ends_at.isoformat() if user.grace_period_ends_at else None
        }
    }


def log_lifecycle_event(user_id, event_name, event_category=None, metadata=None, correlation_id=None):
    """
    Log a lifecycle event for funnel analysis.
    """
    from models import db, LifecycleEvent
    
    event = LifecycleEvent(
        user_id=user_id,
        event_name=event_name,
        event_category=event_category,
        event_data=metadata or {},
        correlation_id=correlation_id
    )
    db.session.add(event)
    db.session.commit()
    
    return event


def get_cancellation_offers(user):
    """
    Generate retention offers based on user's situation.
    """
    offers = []
    
    tier = (user.subscription_tier or 'free').lower()
    
    if tier in ['pro', 'business']:
        offers.append({
            'id': 'downgrade',
            'title': 'Downgrade to Starter',
            'description': 'Keep access at a lower price - $15/month',
            'action': 'downgrade',
            'savings': 'Save up to $64/month'
        })
    
    offers.append({
        'id': 'pause',
        'title': 'Pause for 1 Month',
        'description': "Take a break and come back when you're ready",
        'action': 'pause',
        'note': 'Your content stays safe'
    })
    
    credits_remaining = (user.credits_limit or 30) - (user.credits_used or 0)
    if credits_remaining < 20:
        offers.append({
            'id': 'bonus_credits',
            'title': 'Get 50 Bonus Credits',
            'description': 'Stay and we\'ll add 50 free credits to your account',
            'action': 'bonus_credits',
            'value': '50 credits free'
        })
    
    return offers


def process_cancellation(user, reason, reason_details=None, offer_accepted=None):
    """
    Process a subscription cancellation request.
    """
    from models import db, CancellationRequest
    from datetime import datetime
    import stripe
    import os
    
    stripe.api_key = os.environ.get('STRIPE_SECRET_KEY')
    
    request = CancellationRequest(
        user_id=user.id,
        reason=reason,
        reason_details=reason_details,
        offer_shown=offer_accepted if offer_accepted else None,
        offer_accepted=offer_accepted is not None
    )
    db.session.add(request)
    
    if offer_accepted:
        request.status = 'offer_accepted'
        db.session.commit()
        return {'status': 'offer_accepted', 'offer': offer_accepted}
    
    if user.stripe_subscription_id:
        try:
            subscription = stripe.Subscription.modify(
                user.stripe_subscription_id,
                cancel_at_period_end=True
            )
            
            cancel_at = subscription.current_period_end
            user.subscription_canceled_at = datetime.now()
            user.grace_period_ends_at = datetime.fromtimestamp(cancel_at)
            request.subscription_ends_at = user.grace_period_ends_at
            request.status = 'completed'
            request.processed_at = datetime.now()
            
            log_lifecycle_event(
                user.id, 
                'cancel_completed', 
                'monetization',
                {'reason': reason, 'ends_at': user.grace_period_ends_at.isoformat()}
            )
            
            db.session.commit()
            
            return {
                'status': 'canceled',
                'ends_at': user.grace_period_ends_at.isoformat(),
                'message': f'Your subscription will end on {user.grace_period_ends_at.strftime("%B %d, %Y")}. You can still access your content after that.'
            }
            
        except stripe.error.StripeError as e:
            request.status = 'failed'
            db.session.commit()
            return {'status': 'error', 'message': str(e)}
    else:
        request.status = 'completed'
        request.processed_at = datetime.now()
        db.session.commit()
        return {'status': 'canceled', 'message': 'Subscription marked as canceled.'}


def reactivate_subscription(user):
    """
    Reactivate a canceled subscription.
    """
    from models import db
    import stripe
    import os
    
    stripe.api_key = os.environ.get('STRIPE_SECRET_KEY')
    
    if not user.stripe_subscription_id:
        return {'status': 'error', 'message': 'No subscription to reactivate'}
    
    try:
        subscription = stripe.Subscription.modify(
            user.stripe_subscription_id,
            cancel_at_period_end=False
        )
        
        user.subscription_canceled_at = None
        user.grace_period_ends_at = None
        user.is_restricted = False
        user.restriction_reason = None
        user.payment_failed_at = None
        
        log_lifecycle_event(
            user.id,
            'reactivation_completed',
            'monetization',
            {'tier': user.subscription_tier}
        )
        
        db.session.commit()
        
        return {
            'status': 'reactivated',
            'message': 'Your subscription has been reactivated!'
        }
        
    except stripe.error.StripeError as e:
        return {'status': 'error', 'message': str(e)}


def create_support_ticket(user, subject, message, category=None, context=None):
    """
    Create a support ticket with auto-attached context.
    """
    from models import db, SupportTicket
    from flask import request
    
    auto_context = {
        'user_id': user.id,
        'email': user.email,
        'tier': user.subscription_tier or 'free',
        'credits_remaining': (user.credits_limit or 30) - (user.credits_used or 0),
        'correlation_id': request.headers.get('X-Correlation-ID') if request else None
    }
    
    if context:
        auto_context.update(context)
    
    ticket = SupportTicket(
        user_id=user.id,
        subject=subject,
        message=message,
        category=category,
        context=auto_context
    )
    db.session.add(ticket)
    
    log_lifecycle_event(
        user.id,
        'ticket_created',
        'support',
        {'ticket_id': ticket.id, 'category': category}
    )
    
    db.session.commit()
    
    return ticket
