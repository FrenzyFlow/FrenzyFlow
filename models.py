from datetime import datetime
import uuid
from app import db
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash


class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = db.Column(db.String, unique=True, nullable=False)
    password_hash = db.Column(db.String, nullable=True)
    first_name = db.Column(db.String, nullable=True)
    last_name = db.Column(db.String, nullable=True)
    profile_image_url = db.Column(db.String, nullable=True)
    
    auth_provider = db.Column(db.String, default='email')
    email_verified = db.Column(db.Boolean, default=False)
    magic_issuer = db.Column(db.String, nullable=True)
    wallet_address = db.Column(db.String, nullable=True)
    
    subscription_tier = db.Column(db.String, default='free')
    credits_used = db.Column(db.Integer, default=0)
    credits_limit = db.Column(db.Integer, default=60)
    stripe_customer_id = db.Column(db.String, nullable=True)
    stripe_subscription_id = db.Column(db.String, nullable=True)
    
    referral_code = db.Column(db.String, unique=True, nullable=True)
    referred_by = db.Column(db.String, nullable=True)
    referral_earnings = db.Column(db.Integer, default=0)
    
    two_factor_enabled = db.Column(db.Boolean, default=False)
    two_factor_secret = db.Column(db.String, nullable=True)
    
    # Subscription lapse tracking
    subscription_canceled_at = db.Column(db.DateTime, nullable=True)
    grace_period_ends_at = db.Column(db.DateTime, nullable=True)
    is_restricted = db.Column(db.Boolean, default=False)
    restriction_reason = db.Column(db.String, nullable=True)
    last_notification_sent = db.Column(db.String, nullable=True)  # tracks which notification was last sent
    
    # Billing cycle tracking for credit reset
    billing_cycle_start = db.Column(db.DateTime, nullable=True)  # Start of current billing period
    billing_cycle_end = db.Column(db.DateTime, nullable=True)  # End of current billing period
    credits_rollover = db.Column(db.Integer, default=0)  # Rolled over credits from previous period
    
    # Avatar credits system (separate from clip credits)
    avatar_minutes_balance = db.Column(db.Float, default=0.0)  # Current available avatar minutes
    avatar_minutes_used_this_period = db.Column(db.Float, default=0.0)  # Used this billing period
    avatar_minutes_overage = db.Column(db.Float, default=0.0)  # Overage minutes (to be billed)
    
    # Video AI fractional credits ledger (syncs to credits_used when >= 1 credit accumulated)
    video_ai_credits_pending = db.Column(db.Float, default=0.0)  # Fractional credits not yet synced
    
    payment_failed_at = db.Column(db.DateTime, nullable=True)
    low_credits_notified_at = db.Column(db.DateTime, nullable=True)
    
    # Email verification
    email_verification_token = db.Column(db.String, nullable=True)
    email_verification_sent_at = db.Column(db.DateTime, nullable=True)
    
    # Password reset
    password_reset_token = db.Column(db.String, nullable=True)
    password_reset_sent_at = db.Column(db.DateTime, nullable=True)
    
    # Marketing preferences
    marketing_emails_opted_in = db.Column(db.Boolean, default=False)
    welcome_email_sent = db.Column(db.Boolean, default=False)
    
    # Custom branding
    custom_logo_path = db.Column(db.String, nullable=True)  # Path to user's custom logo for clip branding
    
    # Admin flag (preserved from production)
    is_admin = db.Column(db.Boolean, default=False)

    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)
    
    @property
    def remaining_minutes(self) -> float:
        """Calculate remaining credits (in minutes) available to user."""
        limit = self.credits_limit or 30
        used = self.credits_used or 0
        return max(0.0, float(limit - used))
    
    @remaining_minutes.setter
    def remaining_minutes(self, value: float):
        """Set remaining minutes by adjusting credits_used.
        Note: credits_used is Integer, so we round to preserve near-accuracy.
        For sub-minute precision, consider using Float column type.
        """
        limit = self.credits_limit or 30
        self.credits_used = max(0, round(limit - value))




class Video(db.Model):
    __tablename__ = 'videos'
    __table_args__ = (
        db.Index('ix_videos_user_id', 'user_id'),
        db.Index('ix_videos_status', 'status'),
        db.Index('ix_videos_created_at', 'created_at'),
        db.Index('ix_videos_user_status', 'user_id', 'status'),
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=True)
    url = db.Column(db.String, nullable=False)
    title = db.Column(db.String, nullable=True)
    filename = db.Column(db.String, nullable=True)
    file_path = db.Column(db.String, nullable=True)
    thumbnail = db.Column(db.String, nullable=True)
    duration = db.Column(db.Float, nullable=True)
    file_size_bytes = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String, default='pending')
    error_message = db.Column(db.String, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    download_progress = db.Column(db.Integer, default=0)
    download_speed = db.Column(db.String, nullable=True)
    download_eta = db.Column(db.String, nullable=True)
    downloaded_bytes = db.Column(db.BigInteger, default=0)
    total_bytes = db.Column(db.BigInteger, nullable=True)
    
    cloud_storage_key = db.Column(db.String, nullable=True)
    cloud_storage_url = db.Column(db.String, nullable=True)
    
    detected_footage_type = db.Column(db.String, nullable=True)
    footage_confidence = db.Column(db.Float, nullable=True)
    footage_signals = db.Column(db.Text, nullable=True)
    footage_override = db.Column(db.String, nullable=True)
    
    perception_analyzed = db.Column(db.Boolean, default=False)
    perception_data = db.Column(db.JSON, nullable=True)
    audio_energy_avg = db.Column(db.Float, nullable=True)
    scene_change_count = db.Column(db.Integer, nullable=True)
    filler_word_count = db.Column(db.Integer, nullable=True)
    silence_ratio = db.Column(db.Float, nullable=True)
    
    user = db.relationship(User, backref='videos')


class DownloadJob(db.Model):
    __tablename__ = 'download_jobs'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    video_id = db.Column(db.Integer, db.ForeignKey('videos.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=True)
    
    status = db.Column(db.String, default='pending')
    stage = db.Column(db.String, default='queued')
    progress = db.Column(db.Integer, default=0)
    
    downloaded_bytes = db.Column(db.BigInteger, default=0)
    total_bytes = db.Column(db.BigInteger, nullable=True)
    speed = db.Column(db.String, nullable=True)
    eta = db.Column(db.String, nullable=True)
    
    error_message = db.Column(db.Text, nullable=True)
    
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    video = db.relationship(Video, backref=db.backref('download_jobs', cascade='all, delete-orphan'))
    user = db.relationship(User, backref='download_jobs')


class JobEvent(db.Model):
    __tablename__ = 'job_events'
    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.String, db.ForeignKey('download_jobs.id', ondelete='CASCADE'), nullable=False)
    
    event_type = db.Column(db.String, nullable=False)
    data = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    job = db.relationship(DownloadJob, backref=db.backref('events', cascade='all, delete-orphan', order_by='JobEvent.created_at'))


class Analysis(db.Model):
    __tablename__ = 'analyses'
    id = db.Column(db.Integer, primary_key=True)
    video_id = db.Column(db.Integer, db.ForeignKey('videos.id', ondelete='CASCADE'), nullable=False)
    analysis_data = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    video = db.relationship(Video, backref=db.backref('analyses', cascade='all, delete-orphan', passive_deletes=True))


class Clip(db.Model):
    __tablename__ = 'clips'
    __table_args__ = (
        db.Index('ix_clips_video_id', 'video_id'),
        db.Index('ix_clips_status', 'status'),
        db.Index('ix_clips_created_at', 'created_at'),
    )
    id = db.Column(db.Integer, primary_key=True)
    video_id = db.Column(db.Integer, db.ForeignKey('videos.id', ondelete='CASCADE'), nullable=False)
    clip_number = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String, nullable=True)  # AI-generated descriptive title
    theme = db.Column(db.String, nullable=True)  # Topic category (e.g., "money tips", "motivation")
    hook_line = db.Column(db.Text, nullable=True)  # Opening hook line that grabs attention
    reasons = db.Column(db.Text, nullable=True)  # JSON array of performance reasons
    platform_fit = db.Column(db.Text, nullable=True)  # JSON object with platform scores
    file_path = db.Column(db.String, nullable=True)
    start_time = db.Column(db.Float, nullable=True)
    end_time = db.Column(db.Float, nullable=True)
    duration = db.Column(db.Float, nullable=True)
    transcript_text = db.Column(db.Text, nullable=True)
    hook_score = db.Column(db.Float, nullable=True)  # Fused viral score (0-99)
    reason = db.Column(db.String, nullable=True)
    status = db.Column(db.String, default='created')
    caption_style = db.Column(db.String, default='modern')
    aspect_ratio = db.Column(db.String, default='original')
    animated_captions = db.Column(db.Boolean, default=True)
    logo_position = db.Column(db.String, default='bottom-right')
    voiceover_path = db.Column(db.String, nullable=True)
    thumbnail_path = db.Column(db.String, nullable=True)
    # Opus-style transcript dimension scores (0.0-1.0)
    hook = db.Column(db.Float, nullable=True)
    flow = db.Column(db.Float, nullable=True)
    value = db.Column(db.Float, nullable=True)
    trend = db.Column(db.Float, nullable=True)
    # Visual analysis scores (0.0-1.0) from GPT-4 Vision
    visual_engagement = db.Column(db.Float, nullable=True)
    visual_quality = db.Column(db.Float, nullable=True)
    visual_dynamics = db.Column(db.Float, nullable=True)
    visual_score = db.Column(db.Float, nullable=True)
    visual_notes = db.Column(db.Text, nullable=True)
    # Trend analysis (Phase 3)
    trend_enhanced = db.Column(db.Float, nullable=True)  # Enhanced trend score
    best_platform = db.Column(db.String, nullable=True)  # Recommended platform
    trend_matches = db.Column(db.Text, nullable=True)    # JSON of matched trends
    trend_opportunities = db.Column(db.Text, nullable=True)  # Improvement suggestions
    # AI-detected content category for showcase
    category = db.Column(db.String(50), nullable=True)  # podcasts, gaming, music, vfx, viral, general
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    original_file_path = db.Column(db.String, nullable=True)
    rendered_file_path = db.Column(db.String, nullable=True)
    edit_hash = db.Column(db.String, nullable=True)
    
    video = db.relationship(Video, backref=db.backref('clips', cascade='all, delete-orphan', passive_deletes=True))


class ClipEdit(db.Model):
    """Non-destructive edit operation for a clip."""
    __tablename__ = 'clip_edits'
    __table_args__ = (
        db.Index('ix_clip_edits_clip_id', 'clip_id'),
        db.Index('ix_clip_edits_order', 'clip_id', 'order_index'),
    )
    id = db.Column(db.Integer, primary_key=True)
    clip_id = db.Column(db.Integer, db.ForeignKey('clips.id', ondelete='CASCADE'), nullable=False)
    
    edit_type = db.Column(db.String, nullable=False)
    params = db.Column(db.JSON, nullable=True)
    order_index = db.Column(db.Integer, default=0)
    enabled = db.Column(db.Boolean, default=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    clip = db.relationship('Clip', backref=db.backref('edits', cascade='all, delete-orphan', order_by='ClipEdit.order_index'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'edit_type': self.edit_type,
            'params': self.params or {},
            'order_index': self.order_index,
            'enabled': self.enabled,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class UserAudio(db.Model):
    """User's saved audio/music library."""
    __tablename__ = 'user_audio'
    __table_args__ = (
        db.Index('ix_user_audio_user_id', 'user_id'),
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    
    title = db.Column(db.String, nullable=False)
    file_path = db.Column(db.String, nullable=False)
    source_url = db.Column(db.String, nullable=True)
    duration = db.Column(db.Float, default=0)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship('User', backref=db.backref('audio_library', cascade='all, delete-orphan'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'file_path': self.file_path,
            'source_url': self.source_url,
            'duration': self.duration,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class ClipGenerationJob(db.Model):
    __tablename__ = 'clip_generation_jobs'
    id = db.Column(db.Integer, primary_key=True)
    video_id = db.Column(db.Integer, db.ForeignKey('videos.id', ondelete='CASCADE'), nullable=False)
    status = db.Column(db.String, default='pending')
    current_step = db.Column(db.String, nullable=True)
    progress_percent = db.Column(db.Integer, default=0)
    total_clips_estimate = db.Column(db.Integer, default=0)
    clips_completed = db.Column(db.Integer, default=0)
    message = db.Column(db.String, nullable=True)
    error_message = db.Column(db.String, nullable=True)
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    reserved_credits = db.Column(db.Float, default=0.0)
    consumed_credits = db.Column(db.Float, default=0.0)
    needs_top_up = db.Column(db.Boolean, default=False)
    terminated_reason = db.Column(db.String, nullable=True)
    budget_exceeded_at = db.Column(db.DateTime, nullable=True)
    rq_job_id = db.Column(db.String, nullable=True)
    
    video = db.relationship(Video, backref=db.backref('generation_jobs', cascade='all, delete-orphan', passive_deletes=True))


class Waitlist(db.Model):
    __tablename__ = 'waitlist'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String, unique=True, nullable=False)
    source = db.Column(db.String, default='landing_page')
    ip_address = db.Column(db.String, nullable=True)
    user_agent = db.Column(db.String, nullable=True)
    referrer = db.Column(db.String, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)


class ClipFeedback(db.Model):
    """User feedback for clips to train ranking model"""
    __tablename__ = 'clip_feedback'
    id = db.Column(db.Integer, primary_key=True)
    clip_id = db.Column(db.Integer, db.ForeignKey('clips.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.String, db.ForeignKey(User.id, ondelete='CASCADE'), nullable=False)
    
    rating = db.Column(db.Integer, nullable=False)
    feedback_type = db.Column(db.String, default='rating')
    
    hook_rating = db.Column(db.Integer, nullable=True)
    punchline_rating = db.Column(db.Integer, nullable=True)
    flow_rating = db.Column(db.Integer, nullable=True)
    visual_rating = db.Column(db.Integer, nullable=True)
    
    would_post = db.Column(db.Boolean, nullable=True)
    target_platform = db.Column(db.String, nullable=True)
    
    notes = db.Column(db.Text, nullable=True)
    
    hook_score_at_feedback = db.Column(db.Float, nullable=True)
    visual_score_at_feedback = db.Column(db.Float, nullable=True)
    perception_data_at_feedback = db.Column(db.Text, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    clip = db.relationship('Clip', backref=db.backref('feedback', cascade='all, delete-orphan', passive_deletes=True))
    user = db.relationship(User, backref=db.backref('clip_feedback', lazy='dynamic'))


class RankingWeights(db.Model):
    """Stores learned ranking weights from ClipFeedback training"""
    __tablename__ = 'ranking_weights'
    id = db.Column(db.Integer, primary_key=True)
    weights = db.Column(db.JSON, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now)


class Avatar(db.Model):
    """Stores avatar characters for Live AI Avatar feature"""
    __tablename__ = 'avatars'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=True)  # null = system avatar
    
    name = db.Column(db.String, nullable=False)
    description = db.Column(db.Text, nullable=True)
    image_path = db.Column(db.String, nullable=False)  # Path to avatar image
    thumbnail_path = db.Column(db.String, nullable=True)
    
    # Avatar type: 'system' (pre-made), 'custom' (user uploaded)
    avatar_type = db.Column(db.String, default='custom')
    
    # Category for organization (e.g., 'cartoon', 'realistic', 'anime', 'cyberpunk')
    category = db.Column(db.String, default='general')
    
    # Whether this avatar is public/available to all users
    is_public = db.Column(db.Boolean, default=False)
    
    # Usage stats
    times_used = db.Column(db.Integer, default=0)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref=db.backref('avatars', lazy='dynamic'))


class AvatarSession(db.Model):
    """Tracks live avatar animation sessions"""
    __tablename__ = 'avatar_sessions'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, unique=True, nullable=False)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    avatar_id = db.Column(db.Integer, db.ForeignKey('avatars.id'), nullable=False)
    
    # Session status: 'active', 'paused', 'completed', 'error'
    status = db.Column(db.String, default='active')
    
    # Duration tracking
    total_duration_seconds = db.Column(db.Float, default=0.0)
    segments_count = db.Column(db.Integer, default=0)
    
    # Avatar minutes consumed (accounts for resolution multiplier)
    minutes_consumed = db.Column(db.Float, default=0.0)
    
    # Output video (concatenated segments)
    output_video_path = db.Column(db.String, nullable=True)
    
    # Processing info
    resolution = db.Column(db.String, default='480p')
    mode = db.Column(db.String, default='animation')  # 'animation' or 'replacement'
    
    started_at = db.Column(db.DateTime, default=datetime.now)
    completed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    # Preserved from production
    credits_used = db.Column(db.Float, default=0.0)
    
    user = db.relationship(User, backref=db.backref('avatar_sessions', lazy='dynamic'))
    avatar = db.relationship(Avatar, backref=db.backref('sessions', lazy='dynamic'))


class AvatarSegment(db.Model):
    """Individual animated segments within an avatar session"""
    __tablename__ = 'avatar_segments'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey('avatar_sessions.id', ondelete='CASCADE'), nullable=False)
    segment_number = db.Column(db.Integer, nullable=False)
    
    # Replicate prediction ID
    prediction_id = db.Column(db.String, nullable=True)
    
    # Status: 'pending', 'processing', 'succeeded', 'failed'
    status = db.Column(db.String, default='pending')
    
    # Duration of this segment
    duration_seconds = db.Column(db.Float, nullable=True)
    
    # Input motion video (captured from user)
    motion_video_path = db.Column(db.String, nullable=True)
    
    # Output animated video
    output_video_url = db.Column(db.String, nullable=True)
    output_video_path = db.Column(db.String, nullable=True)
    
    error_message = db.Column(db.String, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    completed_at = db.Column(db.DateTime, nullable=True)
    
    session = db.relationship(AvatarSession, backref=db.backref('segments', cascade='all, delete-orphan', lazy='dynamic'))


class CreditTransaction(db.Model):
    """Tracks all credit usage and additions for audit and analytics"""
    __tablename__ = 'credit_transactions'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    # Transaction type: 'clip_generation', 'voiceover', 'monthly_reset', 'bonus', 'refund', 'purchase'
    transaction_type = db.Column(db.String, nullable=False)
    
    # Negative for usage, positive for additions
    credits_change = db.Column(db.Integer, nullable=False)
    
    # Balance after this transaction
    credits_balance = db.Column(db.Integer, nullable=False)
    
    # Reference to what caused this (e.g., clip_id, video_id, stripe_invoice_id)
    reference_type = db.Column(db.String, nullable=True)  # 'clip', 'video', 'invoice', etc.
    reference_id = db.Column(db.String, nullable=True)
    
    # Additional details
    description = db.Column(db.String, nullable=True)
    extra_data = db.Column(db.JSON, nullable=True)  # renamed from 'metadata' (reserved)
    
    # Billing period for monthly tracking
    billing_period_start = db.Column(db.DateTime, nullable=True)
    billing_period_end = db.Column(db.DateTime, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship(User, backref=db.backref('credit_transactions', lazy='dynamic'))


class TokenWallet(db.Model):
    """User's platform wallet for $FRENZY token deposits and payments"""
    __tablename__ = 'token_wallets'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id, ondelete='CASCADE'), unique=True, nullable=False)
    
    # Solana deposit address (derived from user's Magic wallet or generated)
    deposit_address = db.Column(db.String, nullable=False)
    chain = db.Column(db.String, default='solana')  # solana, ethereum, polygon
    
    # Current balance in $FRENZY tokens (or USDC equivalent)
    token_balance = db.Column(db.Float, default=0.0)
    
    # Reserved for pending subscription (not withdrawable)
    reserved_balance = db.Column(db.Float, default=0.0)
    
    # Total deposited/withdrawn all time
    total_deposited = db.Column(db.Float, default=0.0)
    total_withdrawn = db.Column(db.Float, default=0.0)
    total_spent = db.Column(db.Float, default=0.0)
    
    # Subscription payment settings
    auto_renew_enabled = db.Column(db.Boolean, default=True)
    subscription_paid_until = db.Column(db.DateTime, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref=db.backref('token_wallet', uselist=False, cascade='all, delete-orphan'))


class TokenTransaction(db.Model):
    """Ledger of all token transactions (deposits, withdrawals, payments)"""
    __tablename__ = 'token_transactions'
    id = db.Column(db.Integer, primary_key=True)
    wallet_id = db.Column(db.Integer, db.ForeignKey('token_wallets.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.String, db.ForeignKey(User.id, ondelete='CASCADE'), nullable=False)
    
    # Transaction type: deposit, withdrawal, subscription_payment, refund
    tx_type = db.Column(db.String, nullable=False)
    
    # Amount (positive for deposits, negative for payments/withdrawals)
    amount = db.Column(db.Float, nullable=False)
    
    # Token type: FRENZY, USDC, SOL
    token_symbol = db.Column(db.String, default='FRENZY')
    
    # Balance after transaction
    balance_after = db.Column(db.Float, nullable=True)
    
    # On-chain transaction details
    chain = db.Column(db.String, nullable=True)  # solana, ethereum, polygon
    tx_hash = db.Column(db.String, nullable=True)  # blockchain transaction hash
    block_number = db.Column(db.Integer, nullable=True)
    from_address = db.Column(db.String, nullable=True)
    to_address = db.Column(db.String, nullable=True)
    
    # Status: pending, confirmed, failed
    status = db.Column(db.String, default='pending')
    confirmations = db.Column(db.Integer, default=0)
    
    # Reference to subscription or other entity
    reference_type = db.Column(db.String, nullable=True)  # subscription, credit_purchase
    reference_id = db.Column(db.String, nullable=True)
    
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    confirmed_at = db.Column(db.DateTime, nullable=True)
    
    wallet = db.relationship('TokenWallet', backref=db.backref('transactions', lazy='dynamic', cascade='all, delete-orphan'))
    user = db.relationship(User, backref=db.backref('token_transactions', lazy='dynamic'))


class AvatarCreditLedger(db.Model):
    """Tracks all avatar credit usage and additions for billing and audit"""
    __tablename__ = 'avatar_credit_ledger'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    # Amount in minutes (negative for usage, positive for additions)
    delta_minutes = db.Column(db.Float, nullable=False)
    
    # Cost in dollars (for overage billing)
    delta_dollars = db.Column(db.Float, default=0.0)
    
    # Source: 'tier_allocation', 'addon_purchase', 'usage', 'overage', 'refund', 'bonus'
    source = db.Column(db.String, nullable=False)
    
    # Reference to related entity (session_id, stripe_invoice_id, etc)
    reference_type = db.Column(db.String, nullable=True)  # 'session', 'segment', 'invoice', 'addon'
    reference_id = db.Column(db.String, nullable=True)
    
    # Resolution used (affects credit multiplier)
    resolution = db.Column(db.String, nullable=True)  # '480p', '720p'
    
    # Balance after this transaction
    balance_after = db.Column(db.Float, nullable=True)
    
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship(User, backref=db.backref('avatar_credit_ledger', lazy='dynamic'))


class AvatarCreditPack(db.Model):
    """Available avatar credit add-on packs"""
    __tablename__ = 'avatar_credit_packs'
    id = db.Column(db.Integer, primary_key=True)
    
    name = db.Column(db.String, nullable=False)  # e.g., "10 Minute Pack"
    minutes = db.Column(db.Float, nullable=False)  # e.g., 10.0
    price_cents = db.Column(db.Integer, nullable=False)  # e.g., 4900 for $49
    
    # Stripe product/price IDs
    stripe_product_id = db.Column(db.String, nullable=True)
    stripe_price_id = db.Column(db.String, nullable=True)
    
    is_active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=0)
    
    created_at = db.Column(db.DateTime, default=datetime.now)


class StreamDestination(db.Model):
    """
    Persistent stream destinations (YouTube, Twitch, Facebook, LinkedIn, X, custom RTMP).
    Users connect once, stream anytime. Tokens are auto-refreshed in background.
    """
    __tablename__ = 'stream_destinations'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    name = db.Column(db.String, nullable=False)
    display_name = db.Column(db.String(200), nullable=True)
    platform = db.Column(db.String, nullable=False)
    auth_type = db.Column(db.String(20), nullable=False, default='stream_key')
    
    account_id = db.Column(db.String(200), nullable=True)
    account_name = db.Column(db.String(200), nullable=True)
    profile_image_url = db.Column(db.String(500), nullable=True)
    
    stream_key_encrypted = db.Column(db.Text, nullable=True)
    rtmp_url = db.Column(db.String, nullable=True)
    
    oauth_access_token = db.Column(db.Text, nullable=True)
    oauth_refresh_token = db.Column(db.Text, nullable=True)
    oauth_expires_at = db.Column(db.DateTime, nullable=True)
    oauth_scope = db.Column(db.String(500), nullable=True)
    
    capabilities = db.Column(db.JSON, nullable=True, default=lambda: {
        'maxResolution': '1080p',
        'supportsScheduling': False,
        'supportsComments': False,
        'supportsReplays': True
    })
    allowed_outputs = db.Column(db.JSON, nullable=True)
    max_resolution = db.Column(db.String(20), default='1080p')
    
    status = db.Column(db.String(20), nullable=False, default='connected')
    reconnect_required = db.Column(db.Boolean, default=False)
    last_error = db.Column(db.Text, nullable=True)
    last_status_check = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    last_used_at = db.Column(db.DateTime, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref=db.backref('stream_destinations', lazy='dynamic'))
    
    __table_args__ = (
        db.Index('idx_dest_user_platform', 'user_id', 'platform'),
    )
    
    def needs_token_refresh(self) -> bool:
        """Check if OAuth token needs refresh (expires in < 10 minutes)"""
        if self.auth_type != 'oauth' or not self.oauth_expires_at:
            return False
        from datetime import timedelta
        return datetime.now() >= self.oauth_expires_at - timedelta(minutes=10)
    
    def to_dict(self, include_sensitive=False):
        result = {
            'id': str(self.id),
            'userId': self.user_id,
            'platform': self.platform,
            'authType': self.auth_type,
            'displayName': self.display_name or self.name,
            'accountId': self.account_id,
            'accountName': self.account_name,
            'profileImageUrl': self.profile_image_url,
            'capabilities': self.capabilities or {},
            'allowedOutputs': self.allowed_outputs or ['16:9'],
            'maxResolution': self.max_resolution,
            'status': self.status,
            'reconnectRequired': self.reconnect_required,
            'lastError': self.last_error,
            'lastUsedAt': self.last_used_at.isoformat() if self.last_used_at else None,
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }
        if include_sensitive:
            result['rtmpUrl'] = self.rtmp_url
        return result


class SessionDestination(db.Model):
    """
    Links a Session to a StreamDestination for per-stream tracking.
    Tracks status, metrics, and errors for each destination in a stream.
    """
    __tablename__ = 'session_destinations'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    destination_id = db.Column(db.Integer, db.ForeignKey('stream_destinations.id', ondelete='CASCADE'), nullable=False)
    
    stream_status = db.Column(db.String(20), default='pending')
    
    started_at = db.Column(db.DateTime, nullable=True)
    ended_at = db.Column(db.DateTime, nullable=True)
    
    metrics = db.Column(db.JSON, nullable=True, default=lambda: {
        'droppedFrames': 0,
        'bitrate': 0,
        'viewerCount': 0,
        'duration': 0
    })
    
    error_reason = db.Column(db.Text, nullable=True)
    retry_count = db.Column(db.Integer, default=0)
    
    # Preserved from production
    enabled = db.Column(db.Boolean, default=True)
    aspect_ratio = db.Column(db.String(10), default='16:9')
    status = db.Column(db.String(20), default='pending')
    is_streaming = db.Column(db.Boolean, default=False)
    dropped_frames = db.Column(db.Integer, default=0)
    bitrate_kbps = db.Column(db.Integer, default=0)
    last_error = db.Column(db.Text, nullable=True)
    health_score = db.Column(db.Float, default=1.0)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    session = db.relationship('Session', backref=db.backref('destination_links', cascade='all, delete-orphan', lazy='dynamic'))
    destination = db.relationship('StreamDestination', backref=db.backref('session_links', lazy='dynamic'))
    
    __table_args__ = (
        db.UniqueConstraint('session_id', 'destination_id', name='uq_session_destination'),
        db.Index('idx_session_dest', 'session_id', 'destination_id'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'sessionId': self.session_id,
            'destinationId': self.destination_id,
            'destination': self.destination.to_dict() if self.destination else None,
            'streamStatus': self.stream_status,
            'startedAt': self.started_at.isoformat() if self.started_at else None,
            'endedAt': self.ended_at.isoformat() if self.ended_at else None,
            'metrics': self.metrics or {},
            'errorReason': self.error_reason,
            'retryCount': self.retry_count
        }


class LiveSession(db.Model):
    """Live streaming/recording sessions"""
    __tablename__ = 'live_sessions'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    title = db.Column(db.String, nullable=True)
    
    # Session type: 'recording', 'streaming', 'both'
    session_type = db.Column(db.String, default='recording')
    
    # Status: 'active', 'ended', 'failed'
    status = db.Column(db.String, default='active')
    
    # Recording file info
    recording_path = db.Column(db.String, nullable=True)
    recording_size = db.Column(db.Integer, nullable=True)
    
    # Stream destinations used (JSON array of destination IDs)
    stream_destination_ids = db.Column(db.Text, nullable=True)
    
    # Duration in seconds
    duration = db.Column(db.Float, nullable=True)
    
    started_at = db.Column(db.DateTime, default=datetime.now)
    ended_at = db.Column(db.DateTime, nullable=True)
    
    user = db.relationship(User, backref=db.backref('live_sessions', lazy='dynamic'))


class LiveClip(db.Model):
    """Clips captured from live sessions (AI-detected or manual)"""
    __tablename__ = 'live_clips'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey('live_sessions.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    title = db.Column(db.String, nullable=True)
    
    # Clip timing (relative to session start)
    start_time = db.Column(db.Float, nullable=False)
    end_time = db.Column(db.Float, nullable=False)
    duration = db.Column(db.Float, nullable=True)
    
    # File info
    file_path = db.Column(db.String, nullable=True)
    thumbnail_path = db.Column(db.String, nullable=True)
    
    # AI detection info
    is_ai_detected = db.Column(db.Boolean, default=False)
    hype_score = db.Column(db.Float, nullable=True)  # 0-1 hype/viral score
    detection_reason = db.Column(db.Text, nullable=True)
    
    # Status: 'pending', 'processing', 'ready', 'exported'
    status = db.Column(db.String, default='pending')
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    session = db.relationship(LiveSession, backref=db.backref('clips', cascade='all, delete-orphan', passive_deletes=True))
    user = db.relationship(User, backref=db.backref('live_clips', lazy='dynamic'))


# ============================================================================
# CLIP PIPELINE MODELS (LCM/LBC Architecture)
# ============================================================================

class ClipPipelineRun(db.Model):
    """Tracks a complete clip generation pipeline run with staged processing"""
    __tablename__ = 'clip_pipeline_runs'
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.String, unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    video_id = db.Column(db.Integer, db.ForeignKey('videos.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    # Pipeline stage: 'pending', 'timeline', 'concepts', 'candidates', 'classification', 'ranking', 'rendering', 'packaging', 'completed', 'failed'
    current_stage = db.Column(db.String, default='pending')
    
    # Status: 'pending', 'running', 'paused', 'completed', 'failed'
    status = db.Column(db.String, default='pending')
    
    # Progress tracking per stage (0-100)
    timeline_progress = db.Column(db.Integer, default=0)
    concepts_progress = db.Column(db.Integer, default=0)
    candidates_progress = db.Column(db.Integer, default=0)
    classification_progress = db.Column(db.Integer, default=0)
    ranking_progress = db.Column(db.Integer, default=0)
    rendering_progress = db.Column(db.Integer, default=0)
    packaging_progress = db.Column(db.Integer, default=0)
    
    # Artifact file paths (JSON files)
    timeline_path = db.Column(db.String, nullable=True)
    concepts_path = db.Column(db.String, nullable=True)
    candidates_path = db.Column(db.String, nullable=True)
    candidates_scored_path = db.Column(db.String, nullable=True)
    
    # Stats
    total_events = db.Column(db.Integer, default=0)
    total_concepts = db.Column(db.Integer, default=0)
    total_candidates = db.Column(db.Integer, default=0)
    clips_rendered = db.Column(db.Integer, default=0)
    
    # Configuration
    target_platforms = db.Column(db.Text, nullable=True)  # JSON array: ['tiktok', 'reels', 'shorts']
    max_clips = db.Column(db.Integer, default=10)
    min_duration = db.Column(db.Float, default=15.0)
    max_duration = db.Column(db.Float, default=60.0)
    
    # Error handling
    error_message = db.Column(db.Text, nullable=True)
    last_error_stage = db.Column(db.String, nullable=True)
    retry_count = db.Column(db.Integer, default=0)
    
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    video = db.relationship(Video, backref=db.backref('pipeline_runs', cascade='all, delete-orphan', passive_deletes=True))
    user = db.relationship(User, backref=db.backref('pipeline_runs', lazy='dynamic'))


class TimelineEvent(db.Model):
    """Individual events in the video timeline (words, speakers, scenes, OCR, audio spikes)"""
    __tablename__ = 'timeline_events'
    id = db.Column(db.Integer, primary_key=True)
    pipeline_run_id = db.Column(db.Integer, db.ForeignKey('clip_pipeline_runs.id', ondelete='CASCADE'), nullable=False)
    
    # Event type: 'word', 'speaker_change', 'scene_boundary', 'ocr_text', 'audio_spike', 'motion_spike', 'silence'
    event_type = db.Column(db.String, nullable=False)
    
    # Timing
    start_time = db.Column(db.Float, nullable=False)
    end_time = db.Column(db.Float, nullable=True)
    
    # Content (varies by type)
    content = db.Column(db.Text, nullable=True)  # word text, OCR text, speaker ID
    
    # Confidence/score
    confidence = db.Column(db.Float, nullable=True)  # ASR confidence, detection confidence
    
    # Word-specific fields
    word_index = db.Column(db.Integer, nullable=True)  # position in transcript
    speaker_id = db.Column(db.String, nullable=True)  # speaker identifier
    
    # Audio-specific fields
    audio_energy = db.Column(db.Float, nullable=True)  # energy level for audio events
    is_spike = db.Column(db.Boolean, default=False)  # whether this is a spike event
    
    # Motion-specific fields
    motion_magnitude = db.Column(db.Float, nullable=True)  # motion amount for motion events
    
    # Scene-specific fields
    scene_type = db.Column(db.String, nullable=True)  # 'cut', 'fade', 'dissolve'
    
    # OCR-specific fields
    bounding_box = db.Column(db.JSON, nullable=True)  # {x, y, width, height}
    
    # Additional data (JSON) for flexible extension
    extra_data = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    pipeline_run = db.relationship(ClipPipelineRun, backref=db.backref('timeline_events', cascade='all, delete-orphan', passive_deletes=True))


class ConceptChunk(db.Model):
    """LCM-style concept chunks representing semantic segments of the video"""
    __tablename__ = 'concept_chunks'
    id = db.Column(db.Integer, primary_key=True)
    pipeline_run_id = db.Column(db.Integer, db.ForeignKey('clip_pipeline_runs.id', ondelete='CASCADE'), nullable=False)
    concept_id = db.Column(db.String, nullable=False)  # unique within pipeline run
    
    # Timing
    start_time = db.Column(db.Float, nullable=False)
    end_time = db.Column(db.Float, nullable=False)
    
    # Concept classification
    concept_label = db.Column(db.String, nullable=False)  # 'problem_setup', 'twist', 'payoff', 'demo', 'hot_take', 'rant', 'tutorial', 'intro', 'outro'
    concept_summary = db.Column(db.Text, nullable=True)
    
    # Intent tags (JSON array)
    intent_tags = db.Column(db.Text, nullable=True)  # ['educational', 'emotional', 'controversial']
    
    # Importance score (0-1)
    importance = db.Column(db.Float, default=0.5)
    
    # Entities mentioned (JSON)
    entities = db.Column(db.JSON, nullable=True)  # ['product_name', 'person', 'place']
    
    # B-roll slots (JSON array of slot definitions)
    broll_slots = db.Column(db.JSON, nullable=True)  # [{'time': 10.5, 'query': 'show chart', 'duration': 3}]
    
    # Speaker info
    primary_speaker = db.Column(db.String, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    pipeline_run = db.relationship(ClipPipelineRun, backref=db.backref('concept_chunks', cascade='all, delete-orphan', passive_deletes=True))


class ClipCandidate(db.Model):
    """Clip candidates generated from timeline events and concepts"""
    __tablename__ = 'clip_candidates'
    id = db.Column(db.Integer, primary_key=True)
    pipeline_run_id = db.Column(db.Integer, db.ForeignKey('clip_pipeline_runs.id', ondelete='CASCADE'), nullable=False)
    candidate_id = db.Column(db.String, nullable=False)  # unique within pipeline run
    
    # Timing
    start_time = db.Column(db.Float, nullable=False)
    end_time = db.Column(db.Float, nullable=False)
    duration = db.Column(db.Float, nullable=False)
    
    # Transcript text for this segment
    transcript = db.Column(db.Text, nullable=True)
    
    # Source info
    source_type = db.Column(db.String, nullable=True)  # 'hook_phrase', 'concept_boundary', 'scene_change', 'ocr_event', 'audio_spike'
    source_concept_id = db.Column(db.String, nullable=True)
    
    # Raw features (computed from timeline)
    feature_hook_phrases = db.Column(db.Float, default=0.0)  # count of hook phrases
    feature_speaker_changes = db.Column(db.Float, default=0.0)  # count of speaker changes
    feature_scene_changes = db.Column(db.Float, default=0.0)  # count of scene boundaries
    feature_audio_energy = db.Column(db.Float, default=0.0)  # average audio energy
    feature_motion = db.Column(db.Float, default=0.0)  # average motion
    feature_word_count = db.Column(db.Float, default=0.0)  # words in segment
    feature_asr_confidence = db.Column(db.Float, default=0.0)  # average ASR confidence
    feature_ocr_events = db.Column(db.Float, default=0.0)  # count of OCR events
    
    # LBC-style classification labels
    label_is_hook = db.Column(db.Boolean, nullable=True)  # yes/no
    label_has_payoff = db.Column(db.Boolean, nullable=True)  # yes/no (within 45s)
    label_clarity_grade = db.Column(db.String, nullable=True)  # 'A', 'B', 'C'
    label_needs_broll = db.Column(db.Boolean, nullable=True)  # yes/no
    label_platform_fit = db.Column(db.String, nullable=True)  # 'shorts', 'reels', 'tiktok', 'youtube'
    label_emotion = db.Column(db.String, nullable=True)  # 'excited', 'calm', 'angry', 'funny'
    label_content_type = db.Column(db.String, nullable=True)  # 'tutorial', 'reaction', 'story', 'rant'
    
    # Normalized scores (0-1 scale)
    score_hook = db.Column(db.Float, default=0.0)
    score_payoff = db.Column(db.Float, default=0.0)
    score_clarity = db.Column(db.Float, default=0.0)
    score_visual_change = db.Column(db.Float, default=0.0)
    score_emotion = db.Column(db.Float, default=0.0)
    score_subtitle_readability = db.Column(db.Float, default=0.0)
    
    # Scoring formula version for deterministic replay
    scoring_formula_version = db.Column(db.String, default='v1')
    scoring_formula_weights = db.Column(db.JSON, nullable=True)  # stored weights used
    
    # Final composite score
    final_score = db.Column(db.Float, default=0.0)
    
    # Ranking
    rank = db.Column(db.Integer, nullable=True)
    is_selected = db.Column(db.Boolean, default=False)
    
    # Manual overrides
    is_pinned = db.Column(db.Boolean, default=False)  # force include
    is_banned = db.Column(db.Boolean, default=False)  # force exclude
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    pipeline_run = db.relationship(ClipPipelineRun, backref=db.backref('candidates', cascade='all, delete-orphan', passive_deletes=True))


class ClipPackage(db.Model):
    """Final packaged clips with LLM-generated metadata"""
    __tablename__ = 'clip_packages'
    id = db.Column(db.Integer, primary_key=True)
    pipeline_run_id = db.Column(db.Integer, db.ForeignKey('clip_pipeline_runs.id', ondelete='CASCADE'), nullable=False)
    candidate_id = db.Column(db.Integer, db.ForeignKey('clip_candidates.id', ondelete='CASCADE'), nullable=False)
    
    # Clip number in the output (1, 2, 3...)
    clip_number = db.Column(db.Integer, nullable=False)
    
    # Rank from candidate scoring (for deterministic history)
    candidate_rank = db.Column(db.Integer, nullable=True)
    
    # Timing
    start_time = db.Column(db.Float, nullable=False)
    end_time = db.Column(db.Float, nullable=False)
    duration = db.Column(db.Float, nullable=False)
    
    # Transcript text
    transcript = db.Column(db.Text, nullable=True)
    
    # LLM-generated packaging
    title = db.Column(db.String, nullable=True)
    description = db.Column(db.Text, nullable=True)
    hook_text = db.Column(db.String, nullable=True)  # on-screen hook overlay
    hashtags = db.Column(db.Text, nullable=True)  # JSON array
    
    # B-roll info
    broll_queries = db.Column(db.JSON, nullable=True)  # [{'query': 'chart animation', 'time': 5.0, 'duration': 2}]
    
    # Subtitle info
    subtitle_path = db.Column(db.String, nullable=True)  # SRT file path
    ass_subtitle_path = db.Column(db.String, nullable=True)  # ASS file path for styling
    
    # Rendered output
    file_path = db.Column(db.String, nullable=True)
    thumbnail_path = db.Column(db.String, nullable=True)
    
    # Target platform
    platform = db.Column(db.String, nullable=True)  # 'tiktok', 'reels', 'shorts'
    aspect_ratio = db.Column(db.String, default='9:16')
    
    # Scores carried over from candidate
    final_score = db.Column(db.Float, default=0.0)
    
    # Status: 'pending', 'rendering', 'completed', 'failed'
    status = db.Column(db.String, default='pending')
    
    # Error handling
    error_message = db.Column(db.Text, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    pipeline_run = db.relationship(ClipPipelineRun, backref=db.backref('packages', cascade='all, delete-orphan', passive_deletes=True))
    candidate = db.relationship(ClipCandidate, backref=db.backref('package', uselist=False))


# ============================================================================
# CREDIT RESERVATION SYSTEM (Pre-auth + Checkpoint Billing)
# ============================================================================

class CreditReservation(db.Model):
    """Pre-authorized credit holds for pipeline jobs"""
    __tablename__ = 'credit_reservations'
    id = db.Column(db.Integer, primary_key=True)
    reservation_id = db.Column(db.String, unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    video_id = db.Column(db.Integer, db.ForeignKey('videos.id', ondelete='SET NULL'), nullable=True)
    job_id = db.Column(db.Integer, db.ForeignKey('clip_generation_jobs.id', ondelete='SET NULL'), nullable=True)
    
    total_reserved = db.Column(db.Float, nullable=False)
    consumed = db.Column(db.Float, default=0.0)
    remaining = db.Column(db.Float, nullable=True)
    
    status = db.Column(db.String, default='active')
    expires_at = db.Column(db.DateTime, nullable=True)
    
    estimated_duration = db.Column(db.Float, nullable=True)
    estimated_clips = db.Column(db.Integer, nullable=True)
    
    extra_data = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref=db.backref('credit_reservations', lazy='dynamic'))
    video = db.relationship(Video, backref=db.backref('credit_reservations', lazy='dynamic'))
    job = db.relationship('ClipGenerationJob', backref=db.backref('credit_reservation', uselist=False))


class CreditReservationStage(db.Model):
    """Per-stage credit burns within a reservation"""
    __tablename__ = 'credit_reservation_stages'
    id = db.Column(db.Integer, primary_key=True)
    reservation_id = db.Column(db.Integer, db.ForeignKey('credit_reservations.id', ondelete='CASCADE'), nullable=False)
    
    stage = db.Column(db.String, nullable=False)
    reserved_amount = db.Column(db.Float, default=0.0)
    burned_amount = db.Column(db.Float, default=0.0)
    
    status = db.Column(db.String, default='pending')
    burned_at = db.Column(db.DateTime, nullable=True)
    
    checkpoint_ref = db.Column(db.String, nullable=True)
    actual_units = db.Column(db.Float, nullable=True)
    
    extra_data = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    reservation = db.relationship(CreditReservation, backref=db.backref('stages', cascade='all, delete-orphan', passive_deletes=True))


# ============================================================================
# VIDEO ASSET CACHE (URL Deduplication)
# ============================================================================

class VideoAssetCache(db.Model):
    """Cached video assets for URL deduplication and reuse"""
    __tablename__ = 'video_asset_cache'
    id = db.Column(db.Integer, primary_key=True)
    
    original_url = db.Column(db.Text, nullable=False)
    normalized_url_hash = db.Column(db.String(64), nullable=False, index=True)
    
    content_hash = db.Column(db.String(64), nullable=True)
    
    storage_path = db.Column(db.String, nullable=True)
    file_size_bytes = db.Column(db.BigInteger, nullable=True)
    duration_seconds = db.Column(db.Float, nullable=True)
    
    video_codec = db.Column(db.String, nullable=True)
    audio_codec = db.Column(db.String, nullable=True)
    resolution = db.Column(db.String, nullable=True)
    
    status = db.Column(db.String, default='pending')
    
    usage_count = db.Column(db.Integer, default=1)
    last_used_at = db.Column(db.DateTime, default=datetime.now)
    
    source_platform = db.Column(db.String, nullable=True)
    source_title = db.Column(db.String, nullable=True)
    
    expires_at = db.Column(db.DateTime, nullable=True)
    
    extra_data = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    __table_args__ = (
        db.Index('idx_asset_cache_url_hash', 'normalized_url_hash'),
        db.Index('idx_asset_cache_content_hash', 'content_hash'),
    )


# ============================================================================
# LIVE STREAMING - STREAM GRAPH & SESSION SYSTEM
# ============================================================================

class StreamGraph(db.Model):
    """
    Directed graph defining stream topology.
    Nodes are inputs/transforms/outputs; edges carry media/events.
    """
    __tablename__ = 'stream_graphs'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    name = db.Column(db.String, nullable=False, default='Untitled Stream')
    description = db.Column(db.Text, nullable=True)
    version = db.Column(db.Integer, default=1)
    
    nodes = db.Column(db.JSON, nullable=False, default=list)
    edges = db.Column(db.JSON, nullable=False, default=list)
    
    is_template = db.Column(db.Boolean, default=False)
    template_name = db.Column(db.String, nullable=True)
    
    extra_data = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref=db.backref('stream_graphs', lazy='dynamic'))


class SessionStatus:
    """Valid session status transitions: draft → running → ended → processing → ready"""
    DRAFT = 'draft'
    RUNNING = 'running'
    ENDED = 'ended'
    PROCESSING = 'processing'
    READY = 'ready'
    FAILED = 'failed'
    
    VALID_TRANSITIONS = {
        'draft': ['running'],
        'running': ['ended', 'failed'],
        'ended': ['processing', 'ready'],
        'processing': ['ready', 'failed'],
        'ready': [],
        'failed': ['draft']
    }
    
    @classmethod
    def can_transition(cls, from_status: str, to_status: str) -> bool:
        return to_status in cls.VALID_TRANSITIONS.get(from_status, [])


class Session(db.Model):
    """
    Unified session concept for live and VOD modes.
    A live session becomes a VOD session when ended.
    Status flow: draft → running → ended → processing → ready
    """
    __tablename__ = 'sessions'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    graph_id = db.Column(db.String, db.ForeignKey('stream_graphs.id'), nullable=True)
    
    name = db.Column(db.String, nullable=True)
    mode = db.Column(db.String, nullable=False, default='live')
    status = db.Column(db.String, default='draft')
    
    latency_mode = db.Column(db.String, default='balanced')
    waiting_room_enabled = db.Column(db.Boolean, default=False)
    
    started_at = db.Column(db.DateTime, nullable=True)
    ended_at = db.Column(db.DateTime, nullable=True)
    duration_seconds = db.Column(db.Float, nullable=True)
    
    primary_asset_url = db.Column(db.String, nullable=True)
    primary_asset_duration = db.Column(db.Float, nullable=True)
    recording_manifest = db.Column(db.JSON, nullable=True)
    
    credit_reservation_id = db.Column(db.Integer, db.ForeignKey('credit_reservations.id'), nullable=True)
    credits_reserved = db.Column(db.Float, default=0.0)
    credits_burned = db.Column(db.Float, default=0.0)
    burn_mode = db.Column(db.String, default='per_minute')
    
    health_metrics = db.Column(db.JSON, nullable=True)
    
    artifacts_path = db.Column(db.String, nullable=True)
    
    vod_job_id = db.Column(db.Integer, db.ForeignKey('clip_generation_jobs.id'), nullable=True)
    vod_status = db.Column(db.String, nullable=True)
    
    extra_data = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref=db.backref('sessions', lazy='dynamic'))
    graph = db.relationship(StreamGraph, backref=db.backref('sessions', lazy='dynamic'))
    credit_reservation = db.relationship(CreditReservation, backref=db.backref('session', uselist=False))
    vod_job = db.relationship('ClipGenerationJob', backref=db.backref('source_session', uselist=False), foreign_keys=[vod_job_id])
    
    __table_args__ = (
        db.Index('idx_session_user_status', 'user_id', 'status'),
        db.Index('idx_session_mode', 'mode'),
    )
    
    def can_transition_to(self, new_status: str) -> bool:
        """Check if transition to new_status is valid"""
        return SessionStatus.can_transition(self.status, new_status)
    
    def transition_to(self, new_status: str) -> bool:
        """Attempt status transition, returns True if successful"""
        if self.can_transition_to(new_status):
            self.status = new_status
            return True
        return False


class SessionEvent(db.Model):
    """
    Time-aligned event stream for sessions.
    Powers SSE feeds and persisted for VOD pipeline reuse.
    """
    __tablename__ = 'session_events'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    
    t = db.Column(db.Float, nullable=False)
    kind = db.Column(db.String, nullable=False)
    source = db.Column(db.String, nullable=True)
    
    payload = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('events', cascade='all, delete-orphan', passive_deletes=True, lazy='dynamic'))
    
    __table_args__ = (
        db.Index('idx_session_event_time', 'session_id', 't'),
        db.Index('idx_session_event_kind', 'session_id', 'kind'),
    )


class SessionOutput(db.Model):
    """
    Tracks individual output destinations for a session.
    RTMP streams, recordings, HLS previews, etc.
    """
    __tablename__ = 'session_outputs'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    
    output_type = db.Column(db.String, nullable=False)
    platform = db.Column(db.String, nullable=True)
    target_url = db.Column(db.String, nullable=True)
    
    status = db.Column(db.String, default='pending')
    
    started_at = db.Column(db.DateTime, nullable=True)
    ended_at = db.Column(db.DateTime, nullable=True)
    
    bitrate_kbps = db.Column(db.Integer, nullable=True)
    dropped_frames = db.Column(db.Integer, default=0)
    reconnect_count = db.Column(db.Integer, default=0)
    
    health = db.Column(db.JSON, nullable=True)
    last_health_check = db.Column(db.DateTime, nullable=True)
    
    storage_path = db.Column(db.String, nullable=True)
    file_size_bytes = db.Column(db.BigInteger, nullable=True)
    
    error_message = db.Column(db.Text, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('outputs', cascade='all, delete-orphan', passive_deletes=True))


class SessionMarker(db.Model):
    """
    User or auto-created markers for clip extraction.
    References time ranges on the session timeline.
    """
    __tablename__ = 'session_markers'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    
    t = db.Column(db.Float, nullable=False)
    duration = db.Column(db.Float, default=30.0)
    
    marker_type = db.Column(db.String, default='manual')
    label = db.Column(db.String, nullable=True)
    
    score = db.Column(db.Float, nullable=True)
    reason = db.Column(db.String, nullable=True)
    
    clip_extracted = db.Column(db.Boolean, default=False)
    clip_path = db.Column(db.String, nullable=True)
    
    payload = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('markers', cascade='all, delete-orphan', passive_deletes=True))


class ChatMessage(db.Model):
    """
    Ingested chat messages from live platforms.
    First-class signal data for clip ranking.
    """
    __tablename__ = 'chat_messages'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    
    platform = db.Column(db.String, nullable=False)
    
    t = db.Column(db.Float, nullable=False)
    
    sender_id = db.Column(db.String, nullable=True)
    sender_name = db.Column(db.String, nullable=True)
    sender_role = db.Column(db.String, nullable=True)
    
    message = db.Column(db.Text, nullable=False)
    
    is_highlighted = db.Column(db.Boolean, default=False)
    is_donation = db.Column(db.Boolean, default=False)
    donation_amount = db.Column(db.Float, nullable=True)
    
    features = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('chat_messages', cascade='all, delete-orphan', passive_deletes=True, lazy='dynamic'))
    
    __table_args__ = (
        db.Index('idx_chat_session_time', 'session_id', 't'),
        db.Index('idx_chat_platform', 'session_id', 'platform'),
    )


class ProducerChat(db.Model):
    """
    Private backstage chat messages between producers/hosts.
    Separate from public stream chat.
    """
    __tablename__ = 'producer_chats'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    
    sender_id = db.Column(db.String, nullable=False)
    sender_name = db.Column(db.String, nullable=False)
    sender_role = db.Column(db.String, default='producer')
    
    message = db.Column(db.Text, nullable=False)
    message_type = db.Column(db.String, default='text')
    
    is_pinned = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('producer_chats', cascade='all, delete-orphan', passive_deletes=True, lazy='dynamic'))


class LiveCreditBurn(db.Model):
    """
    Per-interval credit burns for live sessions.
    Tracks continuous burn with feature multipliers.
    """
    __tablename__ = 'live_credit_burns'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    reservation_id = db.Column(db.Integer, db.ForeignKey('credit_reservations.id'), nullable=True)
    
    interval_start = db.Column(db.DateTime, nullable=False)
    interval_end = db.Column(db.DateTime, nullable=False)
    interval_seconds = db.Column(db.Float, nullable=False)
    
    base_rate = db.Column(db.Float, nullable=False)
    multipliers = db.Column(db.JSON, nullable=True)
    total_burned = db.Column(db.Float, nullable=False)
    
    balance_after = db.Column(db.Float, nullable=True)
    
    features_active = db.Column(db.JSON, nullable=True)
    features_downgraded = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('credit_burns', cascade='all, delete-orphan', passive_deletes=True))


class SessionParticipant(db.Model):
    """
    Participant in a live session (host, producer, guest, or AI agent).
    Tracks backstage/onstage state and media status.
    participant_type: 'human' or 'agent_avatar'
    """
    __tablename__ = 'session_participants'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=True)
    
    participant_type = db.Column(db.String(20), nullable=False, default='human')
    agent_id = db.Column(db.String, nullable=True)
    
    display_name = db.Column(db.String(100), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='guest')
    state = db.Column(db.String(20), nullable=False, default='backstage')
    
    audio_state = db.Column(db.String(10), nullable=False, default='muted')
    video_state = db.Column(db.String(10), nullable=False, default='off')
    
    health_score = db.Column(db.Float, default=1.0)
    
    is_pinned = db.Column(db.Boolean, default=False)
    is_spotlight = db.Column(db.Boolean, default=False)
    stage_position = db.Column(db.Integer, nullable=True)
    
    invite_token = db.Column(db.String(500), nullable=True)
    invite_used = db.Column(db.Boolean, default=False)
    
    joined_at = db.Column(db.DateTime, nullable=True)
    left_at = db.Column(db.DateTime, nullable=True)
    last_seen_at = db.Column(db.DateTime, default=datetime.now)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('participants', cascade='all, delete-orphan', passive_deletes=True))
    user = db.relationship(User, backref=db.backref('session_participations', lazy='dynamic'))
    
    __table_args__ = (
        db.Index('idx_participant_session', 'session_id'),
        db.Index('idx_participant_state', 'session_id', 'state'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'sessionId': self.session_id,
            'userId': self.user_id,
            'participantType': self.participant_type,
            'agentId': self.agent_id,
            'displayName': self.display_name,
            'role': self.role,
            'state': self.state,
            'audioState': self.audio_state,
            'videoState': self.video_state,
            'healthScore': self.health_score,
            'isPinned': self.is_pinned,
            'isSpotlight': self.is_spotlight,
            'stagePosition': self.stage_position,
            'joinedAt': self.joined_at.isoformat() if self.joined_at else None,
            'lastSeenAt': self.last_seen_at.isoformat() if self.last_seen_at else None,
        }
    
    def is_agent(self):
        """Check if this participant is an AI agent."""
        return self.participant_type == 'agent_avatar'


class StageLayout(db.Model):
    """
    Tracks stage layout configuration for a session.
    Manages participant positions, pinned speakers, spotlight, and layout presets.
    """
    __tablename__ = 'stage_layouts'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False, unique=True)
    
    layout_type = db.Column(db.String(30), nullable=False, default='grid')
    layout_preset = db.Column(db.String(30), nullable=False, default='auto')
    auto_layout_enabled = db.Column(db.Boolean, default=True)
    max_positions = db.Column(db.Integer, default=6)
    
    positions = db.Column(db.JSON, nullable=True)
    slots = db.Column(db.JSON, nullable=True)
    
    active_aspect_ratio = db.Column(db.String(10), nullable=False, default='16:9')
    
    screen_share_active = db.Column(db.Boolean, default=False)
    screen_share_participant_id = db.Column(db.String, nullable=True)
    
    pinned_participant_id = db.Column(db.String, nullable=True)
    spotlight_participant_id = db.Column(db.String, nullable=True)
    
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('stage_layout', uselist=False, cascade='all, delete-orphan', passive_deletes=True))
    
    def to_dict(self):
        return {
            'sessionId': self.session_id,
            'layoutType': self.layout_type,
            'layoutPreset': self.layout_preset,
            'autoLayoutEnabled': self.auto_layout_enabled,
            'maxPositions': self.max_positions,
            'positions': self.positions or [],
            'slots': self.slots or [],
            'activeAspectRatio': self.active_aspect_ratio,
            'screenShareActive': self.screen_share_active,
            'screenShareParticipantId': self.screen_share_participant_id,
            'pinnedParticipantId': self.pinned_participant_id,
            'spotlightParticipantId': self.spotlight_participant_id,
        }


class SessionInvite(db.Model):
    """
    Invite links for guests to join sessions.
    Supports single-use or multi-use tokens with expiration.
    """
    __tablename__ = 'session_invites'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    
    token = db.Column(db.String(500), nullable=False, unique=True)
    role_hint = db.Column(db.String(20), default='guest')
    
    max_uses = db.Column(db.Integer, default=1)
    uses_count = db.Column(db.Integer, default=0)
    is_used = db.Column(db.Boolean, default=False)
    used_by_participant_id = db.Column(db.String, nullable=True)
    
    created_by_user_id = db.Column(db.String, nullable=True)
    label = db.Column(db.String(100), nullable=True)
    
    expires_at = db.Column(db.DateTime, nullable=False)
    revoked = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('invites', cascade='all, delete-orphan', passive_deletes=True))
    
    __table_args__ = (
        db.Index('idx_invite_token', 'token'),
    )
    
    def can_be_used(self) -> bool:
        """Check if invite can still be used."""
        if self.revoked:
            return False
        if self.expires_at < datetime.now():
            return False
        if self.max_uses > 0 and self.uses_count >= self.max_uses:
            return False
        return True
    
    def record_use(self, participant_id: str = None):
        """Record a use of this invite."""
        self.uses_count += 1
        if self.max_uses > 0 and self.uses_count >= self.max_uses:
            self.is_used = True
        if participant_id:
            self.used_by_participant_id = participant_id
    
    def to_dict(self):
        return {
            'id': self.id,
            'sessionId': self.session_id,
            'roleHint': self.role_hint,
            'maxUses': self.max_uses,
            'usesCount': self.uses_count,
            'label': self.label,
            'expiresAt': self.expires_at.isoformat() if self.expires_at else None,
            'revoked': self.revoked,
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }


# =============================================================================
# AI AVATAR AGENT MODELS
# =============================================================================

class AgentPreset(db.Model):
    """
    Reusable agent preset containing avatar, voice, and behavior configuration.
    Users can create custom presets or use system-provided ones.
    """
    __tablename__ = 'agent_presets'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=True)
    
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    is_system = db.Column(db.Boolean, default=False)
    is_public = db.Column(db.Boolean, default=False)
    
    avatar_asset_id = db.Column(db.String, nullable=True)
    avatar_asset_url = db.Column(db.String, nullable=True)
    avatar_idle_video_url = db.Column(db.String, nullable=True)
    background_asset_id = db.Column(db.String, nullable=True)
    background_asset_url = db.Column(db.String, nullable=True)
    render_mode = db.Column(db.String(30), default='realtime_30fps')
    default_expression = db.Column(db.String(30), default='neutral')
    
    voice_provider = db.Column(db.String(30), default='elevenlabs')
    voice_id = db.Column(db.String(100), nullable=True)
    voice_name = db.Column(db.String(100), nullable=True)
    voice_style = db.Column(db.JSON, nullable=True)
    
    behavior = db.Column(db.JSON, nullable=True)
    emotion_policy = db.Column(db.JSON, nullable=True)
    conversation = db.Column(db.JSON, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref=db.backref('agent_presets', lazy='dynamic'))
    
    __table_args__ = (
        db.Index('idx_agent_preset_user', 'user_id'),
        db.Index('idx_agent_preset_public', 'is_public'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'userId': self.user_id,
            'name': self.name,
            'description': self.description,
            'isSystem': self.is_system,
            'isPublic': self.is_public,
            'avatar': {
                'assetId': self.avatar_asset_id,
                'assetUrl': self.avatar_asset_url,
                'idleVideoUrl': self.avatar_idle_video_url,
                'backgroundAssetId': self.background_asset_id,
                'backgroundUrl': self.background_asset_url,
                'renderMode': self.render_mode,
                'defaultExpression': self.default_expression,
            },
            'voice': {
                'provider': self.voice_provider,
                'voiceId': self.voice_id,
                'voiceName': self.voice_name,
                'style': self.voice_style or {},
            },
            'behavior': self.behavior or {},
            'emotionPolicy': self.emotion_policy or {},
            'conversation': self.conversation or {},
            'createdAt': self.created_at.isoformat() if self.created_at else None,
            'updatedAt': self.updated_at.isoformat() if self.updated_at else None,
        }


class AgentKnowledgeSource(db.Model):
    """
    Knowledge source for RAG-based agent brain.
    Supports workspace docs, URLs, uploaded files, and structured data.
    """
    __tablename__ = 'agent_knowledge_sources'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    preset_id = db.Column(db.String, db.ForeignKey('agent_presets.id', ondelete='CASCADE'), nullable=True)
    
    name = db.Column(db.String(100), nullable=False)
    source_type = db.Column(db.String(30), nullable=False)
    source_value = db.Column(db.Text, nullable=True)
    
    content_hash = db.Column(db.String(64), nullable=True)
    chunk_count = db.Column(db.Integer, default=0)
    embedding_model = db.Column(db.String(50), default='text-embedding-3-small')
    
    is_indexed = db.Column(db.Boolean, default=False)
    last_indexed_at = db.Column(db.DateTime, nullable=True)
    index_error = db.Column(db.Text, nullable=True)
    
    extra_data = db.Column(db.JSON, nullable=True)
    source_metadata = db.Column('metadata', db.JSON, nullable=True)  # preserved from production, column name = 'metadata'
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref=db.backref('knowledge_sources', lazy='dynamic'))
    preset = db.relationship(AgentPreset, backref=db.backref('knowledge_sources', cascade='all, delete-orphan', passive_deletes=True))
    
    __table_args__ = (
        db.Index('idx_knowledge_user', 'user_id'),
        db.Index('idx_knowledge_preset', 'preset_id'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'userId': self.user_id,
            'presetId': self.preset_id,
            'name': self.name,
            'sourceType': self.source_type,
            'sourceValue': self.source_value,
            'chunkCount': self.chunk_count,
            'isIndexed': self.is_indexed,
            'lastIndexedAt': self.last_indexed_at.isoformat() if self.last_indexed_at else None,
            'indexError': self.index_error,
            'extraData': self.extra_data or {},
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }


class AgentKnowledgeChunk(db.Model):
    """
    Indexed chunk from a knowledge source with embedding vector.
    Used for RAG retrieval during agent conversations.
    """
    __tablename__ = 'agent_knowledge_chunks'
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey('agent_knowledge_sources.id', ondelete='CASCADE'), nullable=False)
    
    chunk_index = db.Column(db.Integer, nullable=False)
    content = db.Column(db.Text, nullable=False)
    token_count = db.Column(db.Integer, default=0)
    
    embedding = db.Column(db.LargeBinary, nullable=True)
    
    chunk_data = db.Column(db.JSON, nullable=True)
    chunk_metadata = db.Column('metadata', db.JSON, nullable=True)  # preserved from production
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    source = db.relationship(AgentKnowledgeSource, backref=db.backref('chunks', cascade='all, delete-orphan', passive_deletes=True))
    
    __table_args__ = (
        db.Index('idx_chunk_source', 'source_id'),
    )


class SessionAgent(db.Model):
    """
    An AI agent instance spawned in a live session.
    Tracks agent state, speaking status, and credit consumption.
    """
    __tablename__ = 'session_agents'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    participant_id = db.Column(db.String, db.ForeignKey('session_participants.id', ondelete='SET NULL'), nullable=True)
    preset_id = db.Column(db.String, db.ForeignKey('agent_presets.id'), nullable=True)
    
    display_name = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(20), default='idle')
    
    current_emotion = db.Column(db.String(30), default='neutral')
    emotion_intensity = db.Column(db.Float, default=0.5)
    
    speaking_state = db.Column(db.String(20), default='silent')
    current_text = db.Column(db.Text, nullable=True)
    
    response_mode = db.Column(db.String(30), default='push_to_talk')
    language_code = db.Column(db.String(10), default='en')
    
    tts_seconds_used = db.Column(db.Float, default=0.0)
    rag_calls_used = db.Column(db.Integer, default=0)
    render_seconds_used = db.Column(db.Float, default=0.0)
    
    runtime_config = db.Column(db.JSON, nullable=True)
    
    spawned_at = db.Column(db.DateTime, default=datetime.now)
    last_spoke_at = db.Column(db.DateTime, nullable=True)
    removed_at = db.Column(db.DateTime, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    session = db.relationship(Session, backref=db.backref('agents', cascade='all, delete-orphan', passive_deletes=True))
    preset = db.relationship(AgentPreset, backref=db.backref('session_instances', lazy='dynamic'))
    
    __table_args__ = (
        db.Index('idx_session_agent_session', 'session_id'),
        db.Index('idx_session_agent_status', 'session_id', 'status'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'sessionId': self.session_id,
            'participantId': self.participant_id,
            'presetId': self.preset_id,
            'displayName': self.display_name,
            'status': self.status,
            'emotion': {
                'current': self.current_emotion,
                'intensity': self.emotion_intensity,
            },
            'speaking': {
                'state': self.speaking_state,
                'currentText': self.current_text,
            },
            'responseMode': self.response_mode,
            'languageCode': self.language_code,
            'usage': {
                'ttsSeconds': self.tts_seconds_used,
                'ragCalls': self.rag_calls_used,
                'renderSeconds': self.render_seconds_used,
            },
            'runtimeConfig': self.runtime_config or {},
            'spawnedAt': self.spawned_at.isoformat() if self.spawned_at else None,
            'lastSpokeAt': self.last_spoke_at.isoformat() if self.last_spoke_at else None,
            'removedAt': self.removed_at.isoformat() if self.removed_at else None,
        }


class AgentConversationTurn(db.Model):
    """
    A single turn in an agent conversation for logging and replay.
    Stores input context, brain output, and TTS result.
    """
    __tablename__ = 'agent_conversation_turns'
    id = db.Column(db.Integer, primary_key=True)
    agent_id = db.Column(db.String, db.ForeignKey('session_agents.id', ondelete='CASCADE'), nullable=False)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    
    turn_index = db.Column(db.Integer, nullable=False)
    trigger_type = db.Column(db.String(30), nullable=False)
    trigger_content = db.Column(db.Text, nullable=True)
    
    rag_context = db.Column(db.JSON, nullable=True)
    brain_response = db.Column(db.Text, nullable=True)
    emotion_output = db.Column(db.JSON, nullable=True)
    
    tts_duration_ms = db.Column(db.Integer, nullable=True)
    tts_audio_url = db.Column(db.String, nullable=True)
    
    caption_text = db.Column(db.Text, nullable=True)
    translated_captions = db.Column(db.JSON, nullable=True)
    
    latency_brain_ms = db.Column(db.Integer, nullable=True)
    latency_tts_ms = db.Column(db.Integer, nullable=True)
    latency_total_ms = db.Column(db.Integer, nullable=True)
    
    error = db.Column(db.Text, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    agent = db.relationship(SessionAgent, backref=db.backref('conversation_turns', cascade='all, delete-orphan', passive_deletes=True))
    session = db.relationship(Session, backref=db.backref('agent_conversation_turns', lazy='dynamic'))
    
    __table_args__ = (
        db.Index('idx_turn_agent', 'agent_id'),
        db.Index('idx_turn_session', 'session_id'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'agentId': self.agent_id,
            'turnIndex': self.turn_index,
            'trigger': {
                'type': self.trigger_type,
                'content': self.trigger_content,
            },
            'response': {
                'text': self.brain_response,
                'emotion': self.emotion_output,
            },
            'tts': {
                'durationMs': self.tts_duration_ms,
                'audioUrl': self.tts_audio_url,
            },
            'captions': {
                'original': self.caption_text,
                'translations': self.translated_captions or {},
            },
            'latency': {
                'brainMs': self.latency_brain_ms,
                'ttsMs': self.latency_tts_ms,
                'totalMs': self.latency_total_ms,
            },
            'error': self.error,
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }


class AgentCreditLedger(db.Model):
    """
    Credit tracking for agent usage during live sessions.
    Separate from regular streaming credits.
    """
    __tablename__ = 'agent_credit_ledger'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='SET NULL'), nullable=True)
    agent_id = db.Column(db.String, db.ForeignKey('session_agents.id', ondelete='SET NULL'), nullable=True)
    
    entry_type = db.Column(db.String(30), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    balance_after = db.Column(db.Float, nullable=True)
    
    description = db.Column(db.String(200), nullable=True)
    ledger_data = db.Column(db.JSON, nullable=True)
    ledger_metadata = db.Column('metadata', db.JSON, nullable=True)  # preserved from production
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship(User, backref=db.backref('agent_credit_entries', lazy='dynamic'))
    
    __table_args__ = (
        db.Index('idx_agent_credit_user', 'user_id'),
        db.Index('idx_agent_credit_session', 'session_id'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'userId': self.user_id,
            'sessionId': self.session_id,
            'agentId': self.agent_id,
            'entryType': self.entry_type,
            'amount': self.amount,
            'balanceAfter': self.balance_after,
            'description': self.description,
            'ledgerData': self.ledger_data or {},
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }


# Emotion preset constants for avatar rendering
EMOTION_PRESETS = {
    'neutral': {
        'browUp': 0.10, 'browDown': 0.05, 'browInnerUp': 0.05,
        'eyeOpen': 0.60, 'squint': 0.10, 'blinkRate': 12, 'gazeJitter': 0.15,
        'mouthWide': 0.10, 'mouthNarrow': 0.10, 'mouthFrown': 0.05, 'lipPucker': 0.05,
        'headMotionAmp': 0.15, 'headNodRate': 4, 'headShakeRate': 0, 'headTilt': 0
    },
    'happy': {
        'browUp': 0.25, 'browDown': 0.00, 'browInnerUp': 0.00,
        'eyeOpen': 0.65, 'squint': 0.20, 'blinkRate': 14, 'gazeJitter': 0.18,
        'mouthWide': 0.45, 'mouthNarrow': 0.05, 'mouthFrown': 0.00, 'lipPucker': 0.00,
        'headMotionAmp': 0.25, 'headNodRate': 10, 'headShakeRate': 0, 'headTilt': 0.05
    },
    'excited': {
        'browUp': 0.40, 'browDown': 0.00, 'browInnerUp': 0.00,
        'eyeOpen': 0.80, 'squint': 0.05, 'blinkRate': 18, 'gazeJitter': 0.30,
        'mouthWide': 0.50, 'mouthNarrow': 0.00, 'mouthFrown': 0.00, 'lipPucker': 0.00,
        'headMotionAmp': 0.45, 'headNodRate': 18, 'headShakeRate': 2, 'headTilt': 0.10
    },
    'angry': {
        'browUp': 0.00, 'browDown': 0.55, 'browInnerUp': 0.00,
        'eyeOpen': 0.55, 'squint': 0.35, 'blinkRate': 10, 'gazeJitter': 0.12,
        'mouthWide': 0.05, 'mouthNarrow': 0.55, 'mouthFrown': 0.40, 'lipPucker': 0.00,
        'headMotionAmp': 0.35, 'headNodRate': 4, 'headShakeRate': 10, 'headTilt': -0.05
    },
    'sarcastic': {
        'browUp': 0.20, 'browDown': 0.10, 'browInnerUp': 0.00,
        'eyeOpen': 0.55, 'squint': 0.25, 'blinkRate': 12, 'gazeJitter': 0.20,
        'mouthWide': 0.20, 'mouthNarrow': 0.25, 'mouthFrown': 0.10, 'lipPucker': 0.10,
        'headMotionAmp': 0.20, 'headNodRate': 6, 'headShakeRate': 4, 'headTilt': 0.15
    },
    'confused': {
        'browUp': 0.15, 'browDown': 0.05, 'browInnerUp': 0.35,
        'eyeOpen': 0.60, 'squint': 0.15, 'blinkRate': 16, 'gazeJitter': 0.25,
        'mouthWide': 0.05, 'mouthNarrow': 0.15, 'mouthFrown': 0.10, 'lipPucker': 0.10,
        'headMotionAmp': 0.20, 'headNodRate': 2, 'headShakeRate': 6, 'headTilt': 0.20
    },
    'sad': {
        'browUp': 0.05, 'browDown': 0.05, 'browInnerUp': 0.50,
        'eyeOpen': 0.50, 'squint': 0.10, 'blinkRate': 10, 'gazeJitter': 0.08,
        'mouthWide': 0.00, 'mouthNarrow': 0.10, 'mouthFrown': 0.55, 'lipPucker': 0.05,
        'headMotionAmp': 0.12, 'headNodRate': 2, 'headShakeRate': 0, 'headTilt': -0.10
    },
    'fear': {
        'browUp': 0.45, 'browDown': 0.05, 'browInnerUp': 0.25,
        'eyeOpen': 0.85, 'squint': 0.05, 'blinkRate': 20, 'gazeJitter': 0.40,
        'mouthWide': 0.10, 'mouthNarrow': 0.10, 'mouthFrown': 0.15, 'lipPucker': 0.15,
        'headMotionAmp': 0.30, 'headNodRate': 6, 'headShakeRate': 2, 'headTilt': 0.00
    },
    'manic': {
        'browUp': 0.50, 'browDown': 0.10, 'browInnerUp': 0.00,
        'eyeOpen': 0.90, 'squint': 0.00, 'blinkRate': 26, 'gazeJitter': 0.75,
        'mouthWide': 0.60, 'mouthNarrow': 0.00, 'mouthFrown': 0.00, 'lipPucker': 0.00,
        'headMotionAmp': 0.70, 'headNodRate': 22, 'headShakeRate': 14, 'headTilt': 0.25
    }
}

# ==========================================
# STUDIO MEDIA LIBRARY MODELS
# ==========================================

class StudioMediaAsset(db.Model):
    """Media assets for live studio (intros, outros, overlays, backgrounds, sounds)"""
    __tablename__ = 'studio_media_assets'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    # Asset type: video, image, audio, overlay, lower_third, background, stinger
    asset_type = db.Column(db.String(50), nullable=False)
    name = db.Column(db.String(255), nullable=False)
    
    # Storage
    storage_path = db.Column(db.String(500), nullable=False)
    thumbnail_path = db.Column(db.String(500), nullable=True)
    
    # Metadata
    duration_ms = db.Column(db.Integer, nullable=True)  # For video/audio
    width = db.Column(db.Integer, nullable=True)
    height = db.Column(db.Integer, nullable=True)
    fps = db.Column(db.Float, nullable=True)
    file_size_bytes = db.Column(db.BigInteger, nullable=True)
    mime_type = db.Column(db.String(100), nullable=True)
    
    # Organization
    folder_id = db.Column(db.String, nullable=True)
    tags = db.Column(db.Text, nullable=True)  # JSON array
    color_label = db.Column(db.String(20), nullable=True)
    
    # Usage tracking
    use_count = db.Column(db.Integer, default=0)
    last_used_at = db.Column(db.DateTime, nullable=True)
    
    is_deleted = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref='studio_media_assets')


class StudioPlaylist(db.Model):
    """Playlists for intro/outro sequences and media queues"""
    __tablename__ = 'studio_playlists'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    session_id = db.Column(db.String, nullable=True)  # Optional session binding
    
    name = db.Column(db.String(255), nullable=False)
    # Kind: intro, outro, stinger_queue, media_queue, loop
    kind = db.Column(db.String(50), nullable=False)
    
    # Autoplay rules: JSON with triggers and conditions
    autoplay_rules = db.Column(db.Text, nullable=True)
    
    is_default = db.Column(db.Boolean, default=False)
    is_deleted = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship(User, backref='studio_playlists')


class StudioPlaylistItem(db.Model):
    """Items in a studio playlist"""
    __tablename__ = 'studio_playlist_items'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    playlist_id = db.Column(db.String, db.ForeignKey('studio_playlists.id', ondelete='CASCADE'), nullable=False)
    asset_id = db.Column(db.String, db.ForeignKey('studio_media_assets.id', ondelete='CASCADE'), nullable=False)
    
    sort_order = db.Column(db.Integer, default=0)
    
    # Playback settings
    trigger_type = db.Column(db.String(50), default='auto')  # auto, manual, on_event
    transition = db.Column(db.String(50), default='cut')  # cut, fade, dissolve
    transition_duration_ms = db.Column(db.Integer, default=500)
    
    # Audio ducking
    ducking_level = db.Column(db.Float, default=0.0)  # 0-1, how much to duck other audio
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    playlist = db.relationship('StudioPlaylist', backref='items')
    asset = db.relationship('StudioMediaAsset', backref='playlist_items')


class SoundboardPreset(db.Model):
    """Soundboard sounds for quick audio triggers"""
    __tablename__ = 'soundboard_presets'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    asset_id = db.Column(db.String, db.ForeignKey('studio_media_assets.id', ondelete='CASCADE'), nullable=False)
    
    label = db.Column(db.String(50), nullable=False)
    color = db.Column(db.String(20), default='#00D4FF')
    hotkey = db.Column(db.String(10), nullable=True)  # e.g., '1', 'Q', 'F1'
    
    volume = db.Column(db.Float, default=1.0)
    ducking_db = db.Column(db.Float, default=-12.0)  # How much to duck other audio
    
    sort_order = db.Column(db.Integer, default=0)
    is_deleted = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship(User, backref='soundboard_presets')
    asset = db.relationship('StudioMediaAsset', backref='soundboard_uses')


class BackgroundMusicTrack(db.Model):
    """Background music tracks with ducking settings"""
    __tablename__ = 'background_music_tracks'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    asset_id = db.Column(db.String, db.ForeignKey('studio_media_assets.id', ondelete='CASCADE'), nullable=False)
    
    name = db.Column(db.String(255), nullable=False)
    
    # Playback settings
    volume = db.Column(db.Float, default=0.3)  # Default low for background
    loop = db.Column(db.Boolean, default=True)
    fade_in_ms = db.Column(db.Integer, default=2000)
    fade_out_ms = db.Column(db.Integer, default=2000)
    
    # Ducking configuration (JSON)
    # e.g., {"on_mic_active": -18, "on_soundboard": -12, "on_intro": "pause"}
    duck_on_events = db.Column(db.Text, nullable=True)
    
    sort_order = db.Column(db.Integer, default=0)
    is_deleted = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship(User, backref='background_music_tracks')
    asset = db.relationship('StudioMediaAsset', backref='bgm_uses')


# Supported languages for TTS and translation
SUPPORTED_LANGUAGES = {
    'en': {'name': 'English', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'es': {'name': 'Spanish', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'fr': {'name': 'French', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'de': {'name': 'German', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'it': {'name': 'Italian', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'pt': {'name': 'Portuguese', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'pl': {'name': 'Polish', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'tr': {'name': 'Turkish', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'ru': {'name': 'Russian', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'nl': {'name': 'Dutch', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'cs': {'name': 'Czech', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'ar': {'name': 'Arabic', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'zh': {'name': 'Chinese', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'ja': {'name': 'Japanese', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'ko': {'name': 'Korean', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'hi': {'name': 'Hindi', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'id': {'name': 'Indonesian', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'fil': {'name': 'Filipino', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'ms': {'name': 'Malay', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'vi': {'name': 'Vietnamese', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'th': {'name': 'Thai', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'uk': {'name': 'Ukrainian', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'el': {'name': 'Greek', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'sv': {'name': 'Swedish', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'da': {'name': 'Danish', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'fi': {'name': 'Finnish', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'bg': {'name': 'Bulgarian', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'hr': {'name': 'Croatian', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'sk': {'name': 'Slovak', 'elevenlabs_model': 'eleven_multilingual_v2'},
    'ta': {'name': 'Tamil', 'elevenlabs_model': 'eleven_multilingual_v2'},
}


class StudioScene(db.Model):
    """
    Scene configuration for Live Studio.
    Each session can have multiple scenes with different layouts, overlays, and media.
    Scenes can be switched during a live stream for professional broadcasting.
    """
    __tablename__ = 'studio_scenes'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = db.Column(db.String, db.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    name = db.Column(db.String(100), nullable=False)
    layout_preset = db.Column(db.String(50), default='auto')
    
    overlays = db.Column(db.JSON, nullable=True, default=lambda: {
        'lower_third': None,
        'banner': None,
        'ticker': None,
        'logo_position': None
    })
    
    intro_media_id = db.Column(db.String, db.ForeignKey('studio_media_assets.id', ondelete='SET NULL'), nullable=True)
    outro_media_id = db.Column(db.String, db.ForeignKey('studio_media_assets.id', ondelete='SET NULL'), nullable=True)
    
    background_color = db.Column(db.String(20), default='#0a0a14')
    background_media_id = db.Column(db.String, db.ForeignKey('studio_media_assets.id', ondelete='SET NULL'), nullable=True)
    
    is_active = db.Column(db.Boolean, default=False)
    sort_order = db.Column(db.Integer, default=0)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    session = db.relationship('Session', backref=db.backref('scenes', cascade='all, delete-orphan', lazy='dynamic'))
    user = db.relationship('User', backref=db.backref('studio_scenes', lazy='dynamic'))
    intro_media = db.relationship('StudioMediaAsset', foreign_keys=[intro_media_id])
    outro_media = db.relationship('StudioMediaAsset', foreign_keys=[outro_media_id])
    background_media = db.relationship('StudioMediaAsset', foreign_keys=[background_media_id])
    
    __table_args__ = (
        db.Index('idx_scene_session', 'session_id'),
        db.Index('idx_scene_user', 'user_id'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'session_id': self.session_id,
            'name': self.name,
            'layout_preset': self.layout_preset,
            'overlays': self.overlays or {},
            'intro_media_id': self.intro_media_id,
            'outro_media_id': self.outro_media_id,
            'background_color': self.background_color,
            'background_media_id': self.background_media_id,
            'is_active': self.is_active,
            'sort_order': self.sort_order,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class StudioBrandKit(db.Model):
    """
    Brand kit configuration for Live Studio.
    Stores fonts, colors, logo, and other brand assets for consistent styling.
    """
    __tablename__ = 'studio_brand_kits'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    name = db.Column(db.String(100), nullable=False, default='Default Brand')
    
    font_display = db.Column(db.String(100), default='Space Grotesk')
    font_body = db.Column(db.String(100), default='Inter')
    
    color_primary = db.Column(db.String(20), default='#00D4FF')
    color_secondary = db.Column(db.String(20), default='#FF0080')
    color_accent = db.Column(db.String(20), default='#7c3aed')
    color_background = db.Column(db.String(20), default='#0a0a14')
    color_text = db.Column(db.String(20), default='#ffffff')
    
    logo_media_id = db.Column(db.String, db.ForeignKey('studio_media_assets.id', ondelete='SET NULL'), nullable=True)
    
    overlay_style = db.Column(db.JSON, nullable=True, default=lambda: {
        'lower_third_template': 'default',
        'banner_template': 'default',
        'ticker_speed': 50,
        'show_logo': True
    })
    
    is_default = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship('User', backref=db.backref('brand_kits', lazy='dynamic'))
    logo_media = db.relationship('StudioMediaAsset', foreign_keys=[logo_media_id])
    
    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'font_display': self.font_display,
            'font_body': self.font_body,
            'color_primary': self.color_primary,
            'color_secondary': self.color_secondary,
            'color_accent': self.color_accent,
            'color_background': self.color_background,
            'color_text': self.color_text,
            'logo_media_id': self.logo_media_id,
            'overlay_style': self.overlay_style or {},
            'is_default': self.is_default,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class LifecycleEvent(db.Model):
    """
    Tracks customer lifecycle events for funnel analysis.
    Events include signup, activation, engagement, monetization, and support actions.
    """
    __tablename__ = 'lifecycle_events'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    event_name = db.Column(db.String(100), nullable=False)
    event_category = db.Column(db.String(50), nullable=True)
    event_data = db.Column(db.JSON, nullable=True)
    correlation_id = db.Column(db.String(50), nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship('User', backref=db.backref('lifecycle_events', lazy='dynamic'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'event_name': self.event_name,
            'event_category': self.event_category,
            'event_data': self.event_data or {},
            'correlation_id': self.correlation_id,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class SupportTicket(db.Model):
    """
    Customer support tickets with auto-attached context and AI chat session linking.
    """
    __tablename__ = 'support_tickets'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    session_id = db.Column(db.String, db.ForeignKey('support_sessions.id'), nullable=True)
    
    status = db.Column(db.String(20), default='open')
    priority = db.Column(db.String(20), default='medium')
    category = db.Column(db.String(50), nullable=True)
    subject = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    
    context = db.Column(db.JSON, nullable=True)
    transcript = db.Column(db.Text, nullable=True)
    
    response = db.Column(db.Text, nullable=True)
    responded_at = db.Column(db.DateTime, nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)
    email_sent = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship('User', backref=db.backref('support_tickets', lazy='dynamic'))
    session = db.relationship('SupportSession', backref=db.backref('ticket', uselist=False))
    
    def to_dict(self):
        import json
        return {
            'id': self.id,
            'user_id': self.user_id,
            'session_id': self.session_id,
            'status': self.status,
            'priority': self.priority,
            'category': self.category,
            'subject': self.subject,
            'message': self.message,
            'context': self.context or {},
            'transcript': json.loads(self.transcript) if self.transcript else None,
            'response': self.response,
            'email_sent': self.email_sent,
            'responded_at': self.responded_at.isoformat() if self.responded_at else None,
            'resolved_at': self.resolved_at.isoformat() if self.resolved_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class CancellationRequest(db.Model):
    """
    Tracks subscription cancellation requests with reasons and offers made.
    """
    __tablename__ = 'cancellation_requests'
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    reason = db.Column(db.String(100), nullable=True)
    reason_details = db.Column(db.Text, nullable=True)
    offer_shown = db.Column(db.String(50), nullable=True)
    offer_accepted = db.Column(db.Boolean, default=False)
    
    status = db.Column(db.String(20), default='pending')
    subscription_ends_at = db.Column(db.DateTime, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    processed_at = db.Column(db.DateTime, nullable=True)
    
    user = db.relationship('User', backref=db.backref('cancellation_requests', lazy='dynamic'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'reason': self.reason,
            'reason_details': self.reason_details,
            'offer_shown': self.offer_shown,
            'offer_accepted': self.offer_accepted,
            'status': self.status,
            'subscription_ends_at': self.subscription_ends_at.isoformat() if self.subscription_ends_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'processed_at': self.processed_at.isoformat() if self.processed_at else None
        }


class CommunityShowcase(db.Model):
    """
    Community showcase for users to share their rendered content (like Suno/Sora galleries).
    """
    __tablename__ = 'community_showcase'
    __table_args__ = (
        db.Index('ix_showcase_featured', 'is_featured'),
        db.Index('ix_showcase_created', 'created_at'),
        db.Index('ix_showcase_views', 'view_count'),
        db.Index('ix_showcase_likes', 'like_count'),
    )
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    clip_id = db.Column(db.Integer, db.ForeignKey('clips.id'), nullable=True)
    
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    prompt_used = db.Column(db.Text, nullable=True)
    
    video_url = db.Column(db.String, nullable=False)
    thumbnail_url = db.Column(db.String, nullable=True)
    duration = db.Column(db.Float, nullable=True)
    
    category = db.Column(db.String(50), default='general')
    tags = db.Column(db.JSON, default=list)
    
    view_count = db.Column(db.Integer, default=0)
    like_count = db.Column(db.Integer, default=0)
    share_count = db.Column(db.Integer, default=0)
    
    is_featured = db.Column(db.Boolean, default=False)
    is_approved = db.Column(db.Boolean, default=True)
    is_nsfw = db.Column(db.Boolean, default=False)
    
    effects_used = db.Column(db.JSON, default=list)
    ai_model_used = db.Column(db.String(100), nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship('User', backref=db.backref('showcase_items', lazy='dynamic'))
    clip = db.relationship('Clip', backref=db.backref('showcase_entry', uselist=False))
    
    def to_dict(self, include_user=True):
        data = {
            'id': self.id,
            'user_id': self.user_id,
            'clip_id': self.clip_id,
            'title': self.title,
            'description': self.description,
            'prompt_used': self.prompt_used,
            'video_url': self.video_url,
            'thumbnail_url': self.thumbnail_url,
            'duration': self.duration,
            'category': self.category,
            'tags': self.tags or [],
            'view_count': self.view_count,
            'like_count': self.like_count,
            'share_count': self.share_count,
            'is_featured': self.is_featured,
            'effects_used': self.effects_used or [],
            'ai_model_used': self.ai_model_used,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }
        if include_user and self.user:
            data['creator'] = {
                'id': self.user.id,
                'first_name': self.user.first_name,
                'profile_image_url': self.user.profile_image_url
            }
        return data


class ReplicateJob(db.Model):
    """
    Tracks Replicate API predictions for progress monitoring and recovery.
    Enables real-time progress updates and page refresh recovery.
    """
    __tablename__ = 'replicate_jobs'
    __table_args__ = (
        db.Index('ix_replicate_jobs_user_id', 'user_id'),
        db.Index('ix_replicate_jobs_status', 'status'),
        db.Index('ix_replicate_jobs_created_at', 'created_at'),
    )
    
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    
    prediction_id = db.Column(db.String, nullable=True)
    model = db.Column(db.String, nullable=False)
    job_type = db.Column(db.String, nullable=False)
    
    status = db.Column(db.String, default='pending')
    progress = db.Column(db.Integer, default=0)
    message = db.Column(db.String, nullable=True)
    
    replicate_status = db.Column(db.String, nullable=True)
    replicate_logs = db.Column(db.Text, nullable=True)
    
    output_url = db.Column(db.String, nullable=True)
    output_path = db.Column(db.String, nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    
    input_data = db.Column(db.JSON, nullable=True)
    job_metadata = db.Column(db.JSON, nullable=True)
    
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    last_updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship(User, backref=db.backref('replicate_jobs', lazy='dynamic'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'prediction_id': self.prediction_id,
            'model': self.model,
            'job_type': self.job_type,
            'status': self.status,
            'progress': self.progress,
            'message': self.message,
            'replicate_status': self.replicate_status,
            'output_url': self.output_url,
            'output_path': self.output_path,
            'error_message': self.error_message,
            'started_at': self.started_at.isoformat() if self.started_at else None,
            'completed_at': self.completed_at.isoformat() if self.completed_at else None,
            'last_updated_at': self.last_updated_at.isoformat() if self.last_updated_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class ShowcaseLike(db.Model):
    """
    Tracks user likes on showcase items.
    """
    __tablename__ = 'showcase_likes'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'showcase_id', name='uq_user_showcase_like'),
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    showcase_id = db.Column(db.String, db.ForeignKey('community_showcase.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship('User', backref=db.backref('showcase_likes', lazy='dynamic'))
    showcase = db.relationship('CommunityShowcase', backref=db.backref('likes', lazy='dynamic'))


class AIEditorUsage(db.Model):
    """
    Tracks AI Editor usage per user for rate limiting and cost control.
    Used to enforce tier-based limits and maintain profit margins on Replicate API costs.
    """
    __tablename__ = 'ai_editor_usage'
    __table_args__ = (
        db.Index('ix_ai_editor_usage_user_id', 'user_id'),
        db.Index('ix_ai_editor_usage_occurred_at', 'occurred_at'),
        db.Index('ix_ai_editor_usage_user_month', 'user_id', 'billing_month'),
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    clip_id = db.Column(db.Integer, db.ForeignKey('clips.id'), nullable=True)
    
    operation_type = db.Column(db.String, nullable=False)
    duration_seconds = db.Column(db.Float, default=0.0)
    estimated_cost_usd = db.Column(db.Float, default=0.0)
    
    billing_month = db.Column(db.String, nullable=False)
    status = db.Column(db.String, default='completed')
    
    occurred_at = db.Column(db.DateTime, default=datetime.now)
    
    user = db.relationship('User', backref=db.backref('ai_editor_usage', lazy='dynamic'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'clip_id': self.clip_id,
            'operation_type': self.operation_type,
            'duration_seconds': self.duration_seconds,
            'estimated_cost_usd': self.estimated_cost_usd,
            'billing_month': self.billing_month,
            'status': self.status,
            'occurred_at': self.occurred_at.isoformat() if self.occurred_at else None
        }


class MediaAsset(db.Model):
    """
    Tracks media files stored in cloud object storage (Cloudflare R2).
    Replaces local file storage for videos, clips, renders, and audio.
    """
    __tablename__ = 'media_assets'
    __table_args__ = (
        db.Index('ix_media_assets_user_id', 'user_id'),
        db.Index('ix_media_assets_asset_type', 'asset_type'),
        db.Index('ix_media_assets_storage_key', 'storage_key'),
        db.Index('ix_media_assets_created_at', 'created_at'),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=True)
    
    asset_type = db.Column(db.String, nullable=False)
    storage_key = db.Column(db.String, nullable=False, unique=True)
    storage_url = db.Column(db.String, nullable=True)
    
    original_filename = db.Column(db.String, nullable=True)
    content_type = db.Column(db.String, nullable=True)
    size_bytes = db.Column(db.BigInteger, default=0)
    checksum = db.Column(db.String, nullable=True)
    
    video_id = db.Column(db.Integer, db.ForeignKey('videos.id'), nullable=True)
    clip_id = db.Column(db.Integer, db.ForeignKey('clips.id'), nullable=True)
    
    status = db.Column(db.String, default='active')
    expires_at = db.Column(db.DateTime, nullable=True)
    
    metadata_json = db.Column(db.Text, nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship('User', backref=db.backref('media_assets', lazy='dynamic'))
    video = db.relationship('Video', backref=db.backref('media_assets', lazy='dynamic'))
    clip = db.relationship('Clip', backref=db.backref('media_assets', lazy='dynamic'))
    
    def to_dict(self):
        import json
        return {
            'id': self.id,
            'user_id': self.user_id,
            'asset_type': self.asset_type,
            'storage_key': self.storage_key,
            'storage_url': self.storage_url,
            'original_filename': self.original_filename,
            'content_type': self.content_type,
            'size_bytes': self.size_bytes,
            'video_id': self.video_id,
            'clip_id': self.clip_id,
            'status': self.status,
            'metadata': json.loads(self.metadata_json) if self.metadata_json else None,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }
    
    def get_download_url(self, expires_in: int = 3600) -> str:
        """Get a presigned download URL for this asset."""
        from services.replit_storage_service import get_r2_storage
        r2 = get_r2_storage()
        if r2.is_enabled():
            url = r2.get_presigned_download_url(self.storage_key, expires_in)
            if url:
                return url
        return self.storage_url or ''


class KnowledgeArticle(db.Model):
    """Knowledge base articles for AI support assistant."""
    __tablename__ = 'knowledge_articles'
    __table_args__ = (
        db.Index('ix_knowledge_articles_category', 'category'),
        db.Index('ix_knowledge_articles_is_active', 'is_active'),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String, nullable=False)
    slug = db.Column(db.String, unique=True, nullable=False)
    category = db.Column(db.String, nullable=False)
    content = db.Column(db.Text, nullable=False)
    keywords = db.Column(db.Text, nullable=True)
    priority = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=True)
    view_count = db.Column(db.Integer, default=0)
    helpful_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'slug': self.slug,
            'category': self.category,
            'content': self.content,
            'keywords': self.keywords,
            'priority': self.priority,
            'view_count': self.view_count,
            'helpful_count': self.helpful_count,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class SupportSession(db.Model):
    """Chat sessions with the AI support assistant."""
    __tablename__ = 'support_sessions'
    __table_args__ = (
        db.Index('ix_support_sessions_user_id', 'user_id'),
        db.Index('ix_support_sessions_status', 'status'),
        db.Index('ix_support_sessions_created_at', 'created_at'),
    )
    
    id = db.Column(db.String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String, db.ForeignKey(User.id), nullable=False)
    status = db.Column(db.String, default='active')
    resolved = db.Column(db.Boolean, default=False)
    escalated = db.Column(db.Boolean, default=False)
    summary = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    user = db.relationship('User', backref=db.backref('support_sessions', lazy='dynamic'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'status': self.status,
            'resolved': self.resolved,
            'escalated': self.escalated,
            'summary': self.summary,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class SupportMessage(db.Model):
    """Individual messages in a support chat session."""
    __tablename__ = 'support_messages'
    __table_args__ = (
        db.Index('ix_support_messages_session_id', 'session_id'),
        db.Index('ix_support_messages_created_at', 'created_at'),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String, db.ForeignKey('support_sessions.id'), nullable=False)
    role = db.Column(db.String, nullable=False)
    content = db.Column(db.Text, nullable=False)
    kb_citations = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    session = db.relationship('SupportSession', backref=db.backref('messages', lazy='dynamic', order_by='SupportMessage.created_at'))
    
    def to_dict(self):
        import json
        return {
            'id': self.id,
            'session_id': self.session_id,
            'role': self.role,
            'content': self.content,
            'kb_citations': json.loads(self.kb_citations) if self.kb_citations else None,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


