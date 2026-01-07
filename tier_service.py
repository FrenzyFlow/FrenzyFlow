"""
Tier Enforcement Service for Frenzy
Handles subscription tier limits, credits tracking, and feature gating
"""
from functools import wraps
from flask import jsonify, current_app
from flask_login import current_user

TIER_LIMITS = {
    'free': {
        'credits_limit': 60,
        'upload_limit_mb': 500,
        'clips_per_video': 3,
        'aspect_ratios': ['9:16'],
        'voiceover_voices': 5,
        'voice_cloning': False,
        'priority_processing': False,
        'watermark': True,
        'api_access': False,
        'team_seats': 1,
        'avatar_minutes_included': 0,
        'avatar_access': False,
        'features': ['60 credits/month', 'Basic captions', '9:16 aspect ratio', 'Community support']
    },
    'starter': {
        'credits_limit': 150,
        'upload_limit_mb': 1024,
        'clips_per_video': 10,
        'aspect_ratios': ['9:16', '16:9', '1:1'],
        'voiceover_voices': 20,
        'voice_cloning': False,
        'priority_processing': False,
        'watermark': False,
        'api_access': False,
        'team_seats': 1,
        'avatar_minutes_included': 0,
        'avatar_access': True,
        'price': 15,
        'features': ['150 credits/month', 'No watermark', 'All caption styles', 'All aspect ratios', 'Virality scoring', 'AI voiceover']
    },
    'pro': {
        'credits_limit': 500,
        'upload_limit_mb': 5120,
        'clips_per_video': -1,
        'aspect_ratios': ['9:16', '16:9', '1:1', '4:5', 'original'],
        'voiceover_voices': -1,
        'voice_cloning': True,
        'priority_processing': True,
        'watermark': False,
        'api_access': True,
        'team_seats': 2,
        'avatar_minutes_included': 5,
        'avatar_access': True,
        'price': 29,
        'features': ['500 credits/month', 'Priority processing', 'Voice cloning', 'Filler word removal', 'B-Roll generator', '5 Avatar minutes/mo', '2 team seats']
    },
    'business': {
        'credits_limit': 2000,
        'upload_limit_mb': 10240,
        'clips_per_video': -1,
        'aspect_ratios': ['9:16', '16:9', '1:1', '4:5', 'original'],
        'voiceover_voices': -1,
        'voice_cloning': True,
        'priority_processing': True,
        'watermark': False,
        'api_access': True,
        'team_seats': 10,
        'avatar_minutes_included': 30,
        'avatar_access': True,
        'price': 79,
        'features': ['2000 credits/month', 'Everything in Pro', '10 team seats', '30 Avatar minutes/mo', 'White-label exports', 'Dedicated support', 'API access']
    }
}

TIER_ALIASES = {
    'creator': 'starter',
    'agency': 'business'
}

# Avatar pricing constants
AVATAR_OVERAGE_RATE = 6.0  # $6 per minute overage
AVATAR_720P_MULTIPLIER = 2.0  # 720p uses 2x minutes


def normalize_tier(tier_name):
    """Normalize tier name using aliases"""
    if not tier_name:
        return 'free'
    tier_name = tier_name.lower()
    return TIER_ALIASES.get(tier_name, tier_name)


def get_user_tier(user=None):
    """Get the user's current subscription tier"""
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return 'free'
    
    tier = getattr(user, 'subscription_tier', 'free') or 'free'
    return normalize_tier(tier)


def is_user_restricted(user=None):
    """Check if user's account is restricted due to canceled subscription"""
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return False
    
    return getattr(user, 'is_restricted', False) or False


def get_restriction_info(user=None):
    """Get detailed restriction information for a user"""
    from datetime import datetime
    
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return None
    
    if not is_user_restricted(user):
        return None
    
    grace_period_ends = getattr(user, 'grace_period_ends_at', None)
    canceled_at = getattr(user, 'subscription_canceled_at', None)
    
    if not grace_period_ends:
        return None
    
    now = datetime.now()
    days_remaining = (grace_period_ends - now).days
    
    return {
        'is_restricted': True,
        'reason': getattr(user, 'restriction_reason', 'subscription_canceled'),
        'canceled_at': canceled_at.isoformat() if canceled_at else None,
        'grace_period_ends_at': grace_period_ends.isoformat() if grace_period_ends else None,
        'days_remaining': max(0, days_remaining),
        'is_expired': now > grace_period_ends,
        'urgency': 'critical' if days_remaining <= 3 else ('warning' if days_remaining <= 7 else 'info')
    }


def check_restriction(user=None):
    """Check if user can perform actions (not restricted or within grace period)"""
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return False, "Authentication required"
    
    restriction_info = get_restriction_info(user)
    
    if restriction_info:
        if restriction_info['is_expired']:
            return False, "Your grace period has expired. Please reactivate your subscription to continue using Frenzy."
        return False, f"Your subscription has been canceled. You have {restriction_info['days_remaining']} days remaining to download your content or reactivate."
    
    return True, None


def get_tier_limits(tier=None):
    """Get the limits for a subscription tier"""
    if tier is None:
        tier = get_user_tier()
    
    return TIER_LIMITS.get(tier, TIER_LIMITS['free'])


def get_user_credits_remaining(user=None):
    """Get the remaining credits for a user"""
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return 0
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    credits_used = getattr(user, 'credits_used', 0) or 0
    credits_limit = getattr(user, 'credits_limit', limits['credits_limit']) or limits['credits_limit']
    
    return max(0, credits_limit - credits_used)


def check_and_reset_billing_cycle(user=None):
    """Check if PAID user's billing cycle has ended and reset credits if needed.
    
    Only resets for paid tiers - free users get one-time 30 credits only.
    Paid users get automatic renewal via Stripe webhook, this is a fallback.
    """
    from datetime import datetime, timedelta
    
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return False
    
    tier = get_user_tier(user)
    if tier == 'free':
        return False
    
    now = datetime.now()
    billing_end = getattr(user, 'billing_cycle_end', None)
    
    if billing_end is None:
        return False
    
    if now >= billing_end:
        reset_monthly_credits(user)
        return True
    
    return False


def check_credits(credits_required=1):
    """Check if user has enough credits for an operation"""
    if not current_user or not current_user.is_authenticated:
        return False, "Authentication required"
    
    check_and_reset_billing_cycle(current_user)
    
    remaining = get_user_credits_remaining(current_user)
    
    if remaining < credits_required:
        return False, f"Insufficient credits. You need {credits_required} credits but only have {remaining} remaining."
    
    return True, None


def use_credits(credits_used, user=None, transaction_type='clip_generation', 
                reference_type=None, reference_id=None, description=None):
    """Deduct credits from user's account with transaction logging"""
    from models import db, CreditTransaction
    from datetime import datetime
    
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return False
    
    current_credits = getattr(user, 'credits_used', 0) or 0
    user.credits_used = current_credits + credits_used
    
    # Log the transaction
    new_balance = user.credits_limit - user.credits_used
    transaction = CreditTransaction(
        user_id=user.id,
        transaction_type=transaction_type,
        credits_change=-credits_used,  # Negative for usage
        credits_balance=new_balance,
        reference_type=reference_type,
        reference_id=str(reference_id) if reference_id else None,
        description=description or f"Used {credits_used} credits for {transaction_type}",
        billing_period_start=user.billing_cycle_start,
        billing_period_end=user.billing_cycle_end
    )
    db.session.add(transaction)
    db.session.commit()
    
    return True


def calculate_clip_credit_cost(video_duration_minutes=0, num_clips=1, has_captions=True, 
                                has_face_tracking=False, has_voiceover=False, 
                                aspect_ratio='original'):
    """Calculate credit cost based on video processing time.
    
    Credit model (matching Opus.pro):
    - 1 credit = 1 minute of video processing
    - Credits are based on INPUT video duration, not output clips
    - Minimum 1 credit per job
    - AI voiceover: +1 credit per clip (premium feature)
    
    This matches industry standard and is predictable for customers.
    """
    import math
    
    # Base cost: 1 credit per minute of input video (rounded up)
    if video_duration_minutes > 0:
        total_cost = math.ceil(video_duration_minutes)
    else:
        # Fallback to per-clip if no duration provided
        total_cost = num_clips
    
    # Minimum 1 credit per job
    total_cost = max(1, total_cost)
    
    # AI voiceover is premium feature, +1 credit per clip generated
    if has_voiceover:
        total_cost += num_clips
    
    return total_cost


def estimate_credit_cost(video_duration_seconds, num_clips=3, has_voiceover=False):
    """Estimate credit cost for a video before processing.
    
    Args:
        video_duration_seconds: Duration of input video in seconds
        num_clips: Number of clips to generate
        has_voiceover: Whether AI voiceover is enabled
        
    Returns:
        Estimated credit cost
    """
    import math
    video_minutes = video_duration_seconds / 60
    base_cost = math.ceil(video_minutes)
    voiceover_cost = num_clips if has_voiceover else 0
    return max(1, base_cost + voiceover_cost)


def reset_monthly_credits(user=None):
    """Reset credits at start of new billing cycle with rollover for paid tiers"""
    from models import db, CreditTransaction
    from datetime import datetime, timedelta
    
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return False
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    base_credits = limits['credits_limit']
    
    now = datetime.now()
    
    # Calculate rollover (paid tiers get 20% rollover, max 50 credits)
    rollover = 0
    if tier in ['creator', 'pro', 'agency']:
        unused_credits = max(0, user.credits_limit - user.credits_used)
        rollover = min(int(unused_credits * 0.2), 50)
    
    # Log the previous state
    old_balance = user.credits_limit - user.credits_used
    
    # Reset to base tier limit (not accumulated)
    user.credits_used = 0
    user.credits_limit = base_credits  # Always reset to tier base, not accumulated
    user.credits_rollover = rollover
    user.billing_cycle_start = now
    user.billing_cycle_end = now + timedelta(days=30)
    
    # Log reset transaction (only logs the base reset)
    reset_transaction = CreditTransaction(
        user_id=user.id,
        transaction_type='monthly_reset',
        credits_change=base_credits,  # Only the base credits restored
        credits_balance=base_credits,
        description=f"Monthly credit reset to {base_credits} base credits.",
        billing_period_start=user.billing_cycle_start,
        billing_period_end=user.billing_cycle_end,
        extra_data={
            'previous_balance': old_balance,
            'tier': tier,
            'base_credits': base_credits
        }
    )
    db.session.add(reset_transaction)
    
    # If there's rollover, add it as a separate transaction
    if rollover > 0:
        user.credits_limit += rollover  # Add rollover to limit
        rollover_transaction = CreditTransaction(
            user_id=user.id,
            transaction_type='rollover',
            credits_change=rollover,
            credits_balance=user.credits_limit,
            description=f"Rollover of {rollover} unused credits from previous period.",
            billing_period_start=user.billing_cycle_start,
            billing_period_end=user.billing_cycle_end
        )
        db.session.add(rollover_transaction)
    
    db.session.commit()
    
    return True


def add_bonus_credits(user, amount, reason="Bonus credits"):
    """Add bonus credits to user's account"""
    from models import db, CreditTransaction
    
    if not user or not user.is_authenticated:
        return False
    
    # Increase the limit (not decrease used)
    user.credits_limit = (user.credits_limit or 0) + amount
    
    new_balance = user.credits_limit - (user.credits_used or 0)
    
    transaction = CreditTransaction(
        user_id=user.id,
        transaction_type='bonus',
        credits_change=amount,
        credits_balance=new_balance,
        description=reason,
        billing_period_start=user.billing_cycle_start,
        billing_period_end=user.billing_cycle_end
    )
    db.session.add(transaction)
    db.session.commit()
    
    return True


def get_credit_history(user=None, limit=50):
    """Get credit transaction history for a user"""
    from models import CreditTransaction
    
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return []
    
    transactions = CreditTransaction.query.filter_by(
        user_id=user.id
    ).order_by(CreditTransaction.created_at.desc()).limit(limit).all()
    
    return [{
        'id': t.id,
        'type': t.transaction_type,
        'change': t.credits_change,
        'balance': t.credits_balance,
        'description': t.description,
        'created_at': t.created_at.isoformat() if t.created_at else None
    } for t in transactions]


def check_upload_size(file_size_bytes, user=None):
    """Check if file size is within tier limit"""
    if user is None:
        user = current_user
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    max_size_bytes = limits['upload_limit_mb'] * 1024 * 1024
    file_size_mb = file_size_bytes / (1024 * 1024)
    
    if file_size_bytes > max_size_bytes:
        return False, f"File too large. Your {tier.capitalize()} tier allows up to {limits['upload_limit_mb']}MB. Your file is {file_size_mb:.1f}MB."
    
    return True, None


def check_aspect_ratio(aspect_ratio, user=None):
    """Check if aspect ratio is available for user's tier"""
    if user is None:
        user = current_user
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    allowed_ratios = limits['aspect_ratios']
    
    if aspect_ratio not in allowed_ratios:
        return False, f"The {aspect_ratio} aspect ratio requires {get_min_tier_for_ratio(aspect_ratio)} tier or higher."
    
    return True, None


def get_min_tier_for_ratio(ratio):
    """Get the minimum tier required for an aspect ratio"""
    for tier_name in ['free', 'creator', 'pro', 'agency']:
        if ratio in TIER_LIMITS[tier_name]['aspect_ratios']:
            return tier_name.capitalize()
    return 'Agency'


def check_clips_limit(current_clips_count, user=None):
    """Check if user can generate more clips for a video"""
    if user is None:
        user = current_user
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    clips_limit = limits['clips_per_video']
    
    if clips_limit == -1:
        return True, None
    
    if current_clips_count >= clips_limit:
        return False, f"Your {tier.capitalize()} tier allows {clips_limit} clips per video. Upgrade to generate more."
    
    return True, None


def check_voice_access(voice_index=0, user=None):
    """Check if user can access a specific voice"""
    if user is None:
        user = current_user
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    voice_limit = limits['voiceover_voices']
    
    if voice_limit == -1:
        return True, None
    
    if voice_index >= voice_limit:
        return False, f"Your {tier.capitalize()} tier allows access to {voice_limit} voices. Upgrade for more options."
    
    return True, None


def has_feature(feature_name, user=None):
    """Check if user's tier includes a specific feature"""
    if user is None:
        user = current_user
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    feature_checks = {
        'voice_cloning': limits.get('voice_cloning', False),
        'priority_processing': limits.get('priority_processing', False),
        'api_access': limits.get('api_access', False),
        'no_watermark': not limits.get('watermark', True),
        'watermark': limits.get('watermark', True)
    }
    
    return feature_checks.get(feature_name, False)


def require_credits(credits_required=1):
    """Decorator to check credits before executing a route"""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user or not current_user.is_authenticated:
                return jsonify({'error': 'Authentication required'}), 401
            
            has_credits, error = check_credits(credits_required)
            if not has_credits:
                return jsonify({
                    'error': error,
                    'credits_required': credits_required,
                    'credits_remaining': get_user_credits_remaining(),
                    'upgrade_url': '/pricing'
                }), 402
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def require_tier(min_tier):
    """Decorator to require a minimum subscription tier"""
    tier_order = ['free', 'creator', 'pro', 'agency']
    
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user or not current_user.is_authenticated:
                return jsonify({'error': 'Authentication required'}), 401
            
            user_tier = get_user_tier()
            user_tier_index = tier_order.index(user_tier) if user_tier in tier_order else 0
            min_tier_index = tier_order.index(min_tier) if min_tier in tier_order else 0
            
            if user_tier_index < min_tier_index:
                return jsonify({
                    'error': f'This feature requires {min_tier.capitalize()} tier or higher',
                    'current_tier': user_tier,
                    'required_tier': min_tier,
                    'upgrade_url': '/pricing'
                }), 403
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def get_tier_info_for_user(user=None):
    """Get complete tier information for a user"""
    if user is None:
        user = current_user
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    credits_used = getattr(user, 'credits_used', 0) or 0 if user and user.is_authenticated else 0
    credits_limit = getattr(user, 'credits_limit', limits['credits_limit']) or limits['credits_limit'] if user and user.is_authenticated else limits['credits_limit']
    
    return {
        'tier': tier,
        'tier_name': tier.capitalize(),
        'credits_used': credits_used,
        'credits_limit': credits_limit,
        'credits_remaining': max(0, credits_limit - credits_used),
        'upload_limit_mb': limits['upload_limit_mb'],
        'clips_per_video': limits['clips_per_video'],
        'aspect_ratios': limits['aspect_ratios'],
        'voiceover_voices': limits['voiceover_voices'],
        'voice_cloning': limits['voice_cloning'],
        'priority_processing': limits['priority_processing'],
        'watermark': limits['watermark'],
        'api_access': limits['api_access'],
        'team_seats': limits['team_seats'],
        'features': limits['features'],
        'avatar_minutes_included': limits.get('avatar_minutes_included', 0),
        'avatar_access': limits.get('avatar_access', False)
    }


# ============================================
# Avatar Credits System
# ============================================

def get_avatar_allowance(user=None):
    """Get the monthly avatar minutes allowance for a user's tier"""
    if user is None:
        user = current_user
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    return limits.get('avatar_minutes_included', 0)


def get_avatar_balance(user=None):
    """Get the current avatar minutes balance for a user"""
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return 0.0
    
    return getattr(user, 'avatar_minutes_balance', 0.0) or 0.0


def get_avatar_credits_info(user=None):
    """Get complete avatar credits information for a user"""
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return {
            'has_access': False,
            'balance': 0.0,
            'included_monthly': 0,
            'used_this_period': 0.0,
            'overage_minutes': 0.0,
            'overage_cost': 0.0,
            'can_use_720p': False
        }
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    balance = getattr(user, 'avatar_minutes_balance', 0.0) or 0.0
    used_this_period = getattr(user, 'avatar_minutes_used_this_period', 0.0) or 0.0
    overage = getattr(user, 'avatar_minutes_overage', 0.0) or 0.0
    
    return {
        'has_access': limits.get('avatar_access', False),
        'balance': round(balance, 2),
        'included_monthly': limits.get('avatar_minutes_included', 0),
        'used_this_period': round(used_this_period, 2),
        'overage_minutes': round(overage, 2),
        'overage_cost': round(overage * AVATAR_OVERAGE_RATE, 2),
        'can_use_720p': balance >= AVATAR_720P_MULTIPLIER,  # Need at least 2 min for 720p
        'billing_cycle_end': user.billing_cycle_end.isoformat() if user.billing_cycle_end else None
    }


def check_avatar_access(user=None):
    """Check if user has access to Avatar Studio"""
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return False, "Please log in to use Avatar Studio"
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    
    if not limits.get('avatar_access', False):
        return False, "Avatar Studio requires Creator tier or higher. Please upgrade to access this feature."
    
    return True, None


def calculate_avatar_minutes_cost(duration_seconds, resolution='480p'):
    """Calculate the avatar minutes cost for a segment based on resolution"""
    base_minutes = duration_seconds / 60.0
    
    if resolution == '720p':
        return base_minutes * AVATAR_720P_MULTIPLIER
    
    return base_minutes


def check_avatar_minutes(minutes_needed, resolution='480p', user=None):
    """Check if user has enough avatar minutes for an operation"""
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return False, "Authentication required"
    
    # Check tier access first
    has_access, error = check_avatar_access(user)
    if not has_access:
        return False, error
    
    # Calculate actual cost based on resolution
    actual_cost = calculate_avatar_minutes_cost(minutes_needed * 60, resolution)
    balance = get_avatar_balance(user)
    
    # Allow usage even without balance (goes to overage)
    # But warn if going into overage
    if balance < actual_cost:
        overage_amount = actual_cost - balance
        overage_cost = overage_amount * AVATAR_OVERAGE_RATE
        return True, f"Warning: This will use {actual_cost:.1f} minutes. You have {balance:.1f} available. {overage_amount:.1f} minutes (${overage_cost:.2f}) will be charged as overage."
    
    return True, None


def deduct_avatar_minutes(user, duration_seconds, resolution='480p', 
                          source='usage', reference_type=None, reference_id=None):
    """Deduct avatar minutes from user's account with ledger logging"""
    from models import db, AvatarCreditLedger
    
    if not user or not user.is_authenticated:
        return False, "Authentication required"
    
    # Calculate cost
    minutes_cost = calculate_avatar_minutes_cost(duration_seconds, resolution)
    
    current_balance = getattr(user, 'avatar_minutes_balance', 0.0) or 0.0
    current_used = getattr(user, 'avatar_minutes_used_this_period', 0.0) or 0.0
    current_overage = getattr(user, 'avatar_minutes_overage', 0.0) or 0.0
    
    # Deduct from balance first, overflow to overage
    if current_balance >= minutes_cost:
        user.avatar_minutes_balance = current_balance - minutes_cost
        overage_added = 0
    else:
        overage_added = minutes_cost - current_balance
        user.avatar_minutes_balance = 0
        user.avatar_minutes_overage = current_overage + overage_added
    
    user.avatar_minutes_used_this_period = current_used + minutes_cost
    
    # Log to ledger
    ledger_entry = AvatarCreditLedger(
        user_id=user.id,
        delta_minutes=-minutes_cost,
        delta_dollars=overage_added * AVATAR_OVERAGE_RATE if overage_added > 0 else 0,
        source=source,
        reference_type=reference_type,
        reference_id=str(reference_id) if reference_id else None,
        resolution=resolution,
        balance_after=user.avatar_minutes_balance,
        notes=f"Used {minutes_cost:.2f} min at {resolution}" + (f" ({overage_added:.2f} min overage)" if overage_added > 0 else "")
    )
    db.session.add(ledger_entry)
    db.session.commit()
    
    return True, {
        'minutes_used': minutes_cost,
        'new_balance': user.avatar_minutes_balance,
        'overage_added': overage_added,
        'overage_cost': overage_added * AVATAR_OVERAGE_RATE
    }


def add_avatar_minutes(user, minutes, source='addon_purchase', 
                       reference_type=None, reference_id=None, notes=None):
    """Add avatar minutes to user's account"""
    from models import db, AvatarCreditLedger
    
    if not user or not user.is_authenticated:
        return False
    
    current_balance = getattr(user, 'avatar_minutes_balance', 0.0) or 0.0
    user.avatar_minutes_balance = current_balance + minutes
    
    # Log to ledger
    ledger_entry = AvatarCreditLedger(
        user_id=user.id,
        delta_minutes=minutes,
        delta_dollars=0,
        source=source,
        reference_type=reference_type,
        reference_id=str(reference_id) if reference_id else None,
        balance_after=user.avatar_minutes_balance,
        notes=notes or f"Added {minutes} avatar minutes"
    )
    db.session.add(ledger_entry)
    db.session.commit()
    
    return True


def refresh_avatar_balance(user, prorate=False):
    """Reset avatar minutes at start of new billing cycle"""
    from models import db, AvatarCreditLedger
    
    if not user or not user.is_authenticated:
        return False
    
    tier = get_user_tier(user)
    limits = get_tier_limits(tier)
    included_minutes = limits.get('avatar_minutes_included', 0)
    
    if included_minutes <= 0:
        return True  # No included minutes for this tier
    
    # Reset period usage
    user.avatar_minutes_used_this_period = 0.0
    
    # Add included minutes (don't roll over - fresh allocation)
    user.avatar_minutes_balance = float(included_minutes)
    
    # Log the allocation
    ledger_entry = AvatarCreditLedger(
        user_id=user.id,
        delta_minutes=included_minutes,
        delta_dollars=0,
        source='tier_allocation',
        balance_after=user.avatar_minutes_balance,
        notes=f"Monthly allocation of {included_minutes} avatar minutes for {tier} tier"
    )
    db.session.add(ledger_entry)
    db.session.commit()
    
    return True


def get_avatar_credit_history(user=None, limit=50):
    """Get avatar credit transaction history for a user"""
    from models import AvatarCreditLedger
    
    if user is None:
        user = current_user
    
    if not user or not user.is_authenticated:
        return []
    
    entries = AvatarCreditLedger.query.filter_by(
        user_id=user.id
    ).order_by(AvatarCreditLedger.created_at.desc()).limit(limit).all()
    
    return [{
        'id': e.id,
        'delta_minutes': e.delta_minutes,
        'delta_dollars': e.delta_dollars,
        'source': e.source,
        'resolution': e.resolution,
        'balance_after': e.balance_after,
        'notes': e.notes,
        'created_at': e.created_at.isoformat() if e.created_at else None
    } for e in entries]


def require_avatar_access():
    """Decorator to check avatar access before executing a route"""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user or not current_user.is_authenticated:
                return jsonify({'error': 'Authentication required'}), 401
            
            has_access, error = check_avatar_access(current_user)
            if not has_access:
                return jsonify({
                    'error': error,
                    'upgrade_url': '/pricing'
                }), 403
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator
