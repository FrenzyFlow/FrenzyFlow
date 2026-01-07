import os
import stripe
import requests
from typing import Optional, Dict, Any, Literal

class StripeService:
    def __init__(self):
        self._stripe = None
        self._publishable_key = None
        self._webhook_secret = None
    
    def _get_credentials(self) -> Dict[str, str]:
        """Fetch Stripe credentials from environment or Replit connection API"""
        publishable = os.environ.get('STRIPE_PUBLISHABLE_KEY') or os.environ.get('STRIPE_PUBLISHABLE_KEYS')
        secret = os.environ.get('STRIPE_SECRET_KEY') or os.environ.get('STRIPE_SECRET_KEYS')
        webhook_secret = os.environ.get('STRIPE_WEBHOOK_SECRET') or os.environ.get('SIGNING_SECRET')
        
        if publishable and secret:
            return {
                'publishable_key': publishable,
                'secret_key': secret,
                'webhook_secret': webhook_secret or ''
            }
        
        hostname = os.environ.get('REPLIT_CONNECTORS_HOSTNAME')
        
        repl_identity = os.environ.get('REPL_IDENTITY')
        web_repl_renewal = os.environ.get('WEB_REPL_RENEWAL')
        
        if repl_identity:
            x_replit_token = f'repl {repl_identity}'
        elif web_repl_renewal:
            x_replit_token = f'depl {web_repl_renewal}'
        else:
            raise ValueError('Stripe credentials not found. Set STRIPE_PUBLISHABLE_KEY and STRIPE_SECRET_KEY.')
        
        is_production = os.environ.get('REPLIT_DEPLOYMENT') == '1'
        target_environment = 'production' if is_production else 'development'
        
        url = f"https://{hostname}/api/v2/connection"
        params = {
            'include_secrets': 'true',
            'connector_names': 'stripe',
            'environment': target_environment
        }
        
        response = requests.get(url, params=params, headers={
            'Accept': 'application/json',
            'X_REPLIT_TOKEN': x_replit_token
        })
        
        data = response.json()
        connection = data.get('items', [{}])[0]
        settings = connection.get('settings', {})
        
        if not settings.get('publishable') or not settings.get('secret'):
            raise ValueError(f'Stripe {target_environment} connection not found')
        
        return {
            'publishable_key': settings['publishable'],
            'secret_key': settings['secret'],
            'webhook_secret': settings.get('webhook_secret', '')
        }
    
    def get_stripe_client(self):
        """Get configured Stripe client"""
        if not self._stripe:
            credentials = self._get_credentials()
            stripe.api_key = credentials['secret_key']
            self._stripe = stripe
            self._publishable_key = credentials['publishable_key']
            self._webhook_secret = credentials.get('webhook_secret', '')
        return self._stripe
    
    def get_publishable_key(self) -> str:
        """Get publishable key for frontend"""
        if not self._publishable_key:
            credentials = self._get_credentials()
            self._publishable_key = credentials['publishable_key']
        return self._publishable_key
    
    def create_customer(self, email: str, user_id: str, name: str = "") -> stripe.Customer:
        """Create a Stripe customer"""
        client = self.get_stripe_client()
        return client.Customer.create(
            email=email,
            name=name,
            metadata={'user_id': user_id}
        )
    
    def create_checkout_session(
        self, 
        customer_id: str, 
        price_id: str, 
        success_url: str, 
        cancel_url: str,
        mode: Literal['payment', 'setup', 'subscription'] = 'subscription'
    ) -> stripe.checkout.Session:
        """Create a checkout session for subscription"""
        client = self.get_stripe_client()
        return client.checkout.Session.create(
            customer=customer_id,
            payment_method_types=['card'],
            line_items=[{'price': price_id, 'quantity': 1}],
            mode=mode,
            success_url=success_url,
            cancel_url=cancel_url,
            allow_promotion_codes=True
        )
    
    def create_customer_portal_session(self, customer_id: str, return_url: str) -> stripe.billing_portal.Session:
        """Create a customer portal session for managing subscription"""
        client = self.get_stripe_client()
        return client.billing_portal.Session.create(
            customer=customer_id,
            return_url=return_url
        )
    
    def get_subscription(self, subscription_id: str) -> Optional[stripe.Subscription]:
        """Get subscription details"""
        client = self.get_stripe_client()
        try:
            return client.Subscription.retrieve(subscription_id)
        except stripe.error.StripeError:
            return None
    
    def cancel_subscription(self, subscription_id: str, at_period_end: bool = True) -> stripe.Subscription:
        """Cancel a subscription"""
        client = self.get_stripe_client()
        return client.Subscription.modify(
            subscription_id,
            cancel_at_period_end=at_period_end
        )
    
    def list_products(self, active: bool = True) -> list:
        """List all products"""
        client = self.get_stripe_client()
        products = client.Product.list(active=active, limit=100)
        return products.data
    
    def list_prices(self, active: bool = True) -> list:
        """List all prices"""
        client = self.get_stripe_client()
        prices = client.Price.list(active=active, limit=100, expand=['data.product'])
        return prices.data
    
    def construct_webhook_event(self, payload: bytes, sig_header: str) -> Optional[stripe.Event]:
        """Construct and verify webhook event"""
        client = self.get_stripe_client()
        if self._webhook_secret:
            try:
                return client.Webhook.construct_event(
                    payload, sig_header, self._webhook_secret
                )
            except stripe.error.SignatureVerificationError:
                return None
        return None
    
    def handle_webhook_event(self, event: stripe.Event) -> Dict[str, Any]:
        """Handle different webhook events and return user updates"""
        event_type = event['type']
        data = event['data']['object']
        
        result = {'event_type': event_type, 'handled': False}
        
        if event_type == 'checkout.session.completed':
            customer_id = data.get('customer')
            subscription_id = data.get('subscription')
            metadata = data.get('metadata', {})
            
            if metadata.get('type') == 'credit_refill':
                result.update({
                    'handled': True,
                    'customer_id': customer_id,
                    'user_id': metadata.get('user_id'),
                    'credits': int(metadata.get('credits', 0)),
                    'action': 'credit_refill'
                })
            else:
                result.update({
                    'handled': True,
                    'customer_id': customer_id,
                    'subscription_id': subscription_id,
                    'action': 'subscription_created'
                })
        
        elif event_type == 'customer.subscription.updated':
            subscription_id = data.get('id')
            status = data.get('status')
            customer_id = data.get('customer')
            
            price_id = None
            if data.get('items') and data['items'].get('data'):
                price_id = data['items']['data'][0].get('price', {}).get('id')
            
            result.update({
                'handled': True,
                'subscription_id': subscription_id,
                'customer_id': customer_id,
                'status': status,
                'price_id': price_id,
                'action': 'subscription_updated'
            })
        
        elif event_type == 'customer.subscription.deleted':
            subscription_id = data.get('id')
            customer_id = data.get('customer')
            result.update({
                'handled': True,
                'subscription_id': subscription_id,
                'customer_id': customer_id,
                'action': 'subscription_cancelled'
            })
        
        elif event_type == 'invoice.payment_failed':
            customer_id = data.get('customer')
            subscription_id = data.get('subscription')
            next_attempt = data.get('next_payment_attempt')
            result.update({
                'handled': True,
                'customer_id': customer_id,
                'subscription_id': subscription_id,
                'next_payment_attempt': next_attempt,
                'action': 'payment_failed'
            })
        
        elif event_type == 'invoice.paid':
            customer_id = data.get('customer')
            subscription_id = data.get('subscription')
            amount_paid = data.get('amount_paid', 0)
            period_end = data.get('lines', {}).get('data', [{}])[0].get('period', {}).get('end')
            result.update({
                'handled': True,
                'customer_id': customer_id,
                'subscription_id': subscription_id,
                'amount_paid': amount_paid,
                'period_end': period_end,
                'action': 'payment_succeeded'
            })
        
        return result


stripe_service = StripeService()


TIER_LIMITS = {
    'free': {'minutes': 60, 'clips_per_video': 3, 'upload_mb': 500},
    'starter': {'minutes': 150, 'clips_per_video': 10, 'upload_mb': 1024},
    'pro': {'minutes': 500, 'clips_per_video': -1, 'upload_mb': 5120},
    'business': {'minutes': 2000, 'clips_per_video': -1, 'upload_mb': 10240}
}

AI_EDITOR_LIMITS = {
    'free': {'monthly_minutes': 0, 'daily_minutes': 0},
    'starter': {'monthly_minutes': 20, 'daily_minutes': 6},
    'pro': {'monthly_minutes': 45, 'daily_minutes': 12},
    'business': {'monthly_minutes': 120, 'daily_minutes': 30}
}

def get_ai_editor_limits(tier: str) -> dict:
    """Get AI Editor usage limits for a tier (based on 65% margin target)"""
    if not tier:
        return AI_EDITOR_LIMITS['free']
    tier_lower = tier.lower()
    tier_aliases = {'creator': 'starter', 'agency': 'business'}
    normalized = tier_aliases.get(tier_lower, tier_lower)
    return AI_EDITOR_LIMITS.get(normalized, AI_EDITOR_LIMITS['free'])

TIER_FEATURES = {
    'free': {
        'max_resolution': '720p',
        'caption_styles': ['basic', 'minimal'],
        'frenzy_mode': False,
        'ai_music': False,
        'smart_vfx': False,
        'vfx_packs': [],
        'speed_control': False,
        'voice_cloning': False,
        'voice_transformation': False,
        'watermark_removal': False,
        'custom_logo': False,
        'ai_reframe': False,
        'batch_export': False,
        'priority_rendering': False,
        'ai_editor': False,
    },
    'starter': {
        'max_resolution': '1080p',
        'caption_styles': ['basic', 'minimal', 'bold', 'neon', 'gradient', 'outline'],
        'frenzy_mode': True,
        'ai_music': True,
        'smart_vfx': False,
        'vfx_packs': ['cinematic'],
        'speed_control': True,
        'voice_cloning': False,
        'voice_transformation': False,
        'watermark_removal': True,
        'custom_logo': False,
        'ai_reframe': True,
        'batch_export': False,
        'priority_rendering': False,
        'ai_editor': True,
    },
    'pro': {
        'max_resolution': '4k',
        'caption_styles': 'all',
        'frenzy_mode': True,
        'ai_music': True,
        'smart_vfx': True,
        'vfx_packs': ['cinematic', 'anime', 'hollywood', 'energy'],
        'speed_control': True,
        'voice_cloning': True,
        'voice_transformation': True,
        'watermark_removal': True,
        'custom_logo': False,
        'ai_reframe': True,
        'batch_export': True,
        'priority_rendering': True,
        'ai_editor': True,
    },
    'business': {
        'max_resolution': '4k',
        'caption_styles': 'all',
        'frenzy_mode': True,
        'ai_music': True,
        'smart_vfx': True,
        'vfx_packs': 'all',
        'speed_control': True,
        'voice_cloning': True,
        'voice_transformation': True,
        'watermark_removal': True,
        'custom_logo': True,
        'ai_reframe': True,
        'batch_export': True,
        'priority_rendering': True,
        'ai_editor': True,
    }
}

def get_tier_features(tier: str) -> dict:
    """Get feature permissions for a tier"""
    normalized = normalize_tier(tier)
    return TIER_FEATURES.get(normalized, TIER_FEATURES['free'])

TIER_ALIASES = {
    'creator': 'starter',
    'agency': 'business'
}

def normalize_tier(tier_name: str) -> str:
    """Normalize tier name using aliases"""
    if not tier_name:
        return 'free'
    tier_name = tier_name.lower()
    return TIER_ALIASES.get(tier_name, tier_name)

def get_tier_from_price_id(price_id: str) -> str:
    """Map Stripe price ID to subscription tier"""
    price_tier_map = {
        'price_1SjLo2R4i579sFayCGqrf9lD': 'starter',
        'price_1SjLo1R4i579sFayhyWmtXG7': 'pro',
        'price_1SjLo0R4i579sFayRgSlW5He': 'business',
    }
    return price_tier_map.get(price_id, 'free')

def get_credits_limit(tier: str) -> int:
    """Get credits limit in minutes for a tier"""
    normalized = normalize_tier(tier)
    return TIER_LIMITS.get(normalized, TIER_LIMITS['free'])['minutes']


# Avatar Credit Pack Prices (configured in Stripe)
# These should match Stripe price IDs after creating products
AVATAR_CREDIT_PACKS = {
    '10_minutes': {
        'name': '10 Avatar Minutes',
        'minutes': 10,
        'price_cents': 4900,  # $49
        'stripe_price_id': os.environ.get('STRIPE_AVATAR_10MIN_PRICE_ID', '')
    },
    '30_minutes': {
        'name': '30 Avatar Minutes',
        'minutes': 30,
        'price_cents': 12900,  # $129
        'stripe_price_id': os.environ.get('STRIPE_AVATAR_30MIN_PRICE_ID', '')
    }
}


def create_avatar_pack_checkout(
    customer_id: str,
    pack_key: str,
    success_url: str,
    cancel_url: str,
    user_id: str
) -> Optional[stripe.checkout.Session]:
    """Create checkout session for avatar credit pack purchase"""
    pack = AVATAR_CREDIT_PACKS.get(pack_key)
    if not pack:
        return None
    
    price_id = pack.get('stripe_price_id')
    
    # If no Stripe price ID configured, create inline price
    if not price_id:
        client = stripe_service.get_stripe_client()
        return client.checkout.Session.create(
            customer=customer_id,
            payment_method_types=['card'],
            line_items=[{
                'price_data': {
                    'currency': 'usd',
                    'product_data': {
                        'name': pack['name'],
                        'description': f'Add {pack["minutes"]} minutes to your Avatar Studio balance'
                    },
                    'unit_amount': pack['price_cents']
                },
                'quantity': 1
            }],
            mode='payment',
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={
                'user_id': user_id,
                'pack_key': pack_key,
                'minutes': str(pack['minutes']),
                'type': 'avatar_credit_pack'
            }
        )
    
    # Use configured price ID
    client = stripe_service.get_stripe_client()
    return client.checkout.Session.create(
        customer=customer_id,
        payment_method_types=['card'],
        line_items=[{'price': price_id, 'quantity': 1}],
        mode='payment',
        success_url=success_url,
        cancel_url=cancel_url,
        metadata={
            'user_id': user_id,
            'pack_key': pack_key,
            'minutes': str(pack['minutes']),
            'type': 'avatar_credit_pack'
        }
    )


def handle_avatar_pack_purchase(checkout_session: dict) -> Dict[str, Any]:
    """Handle successful avatar credit pack purchase from webhook"""
    metadata = checkout_session.get('metadata', {})
    
    if metadata.get('type') != 'avatar_credit_pack':
        return {'handled': False}
    
    user_id = metadata.get('user_id')
    pack_key = metadata.get('pack_key')
    minutes = float(metadata.get('minutes', 0))
    
    if not user_id or minutes <= 0:
        return {'handled': False, 'error': 'Invalid metadata'}
    
    return {
        'handled': True,
        'user_id': user_id,
        'pack_key': pack_key,
        'minutes': minutes,
        'action': 'avatar_pack_purchased',
        'session_id': checkout_session.get('id'),
        'payment_intent': checkout_session.get('payment_intent')
    }
