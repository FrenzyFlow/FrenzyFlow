"""
Wallet Service - Manages $FRENZY token deposits, withdrawals, and subscription payments

Implements a Polymarket-style deposit system where users deposit tokens to their
platform wallet address and use the balance to pay for subscriptions.
"""

import os
import logging
import hashlib
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List
from dataclasses import dataclass

logger = logging.getLogger(__name__)

FRENZY_TOKEN_MINT = os.environ.get('FRENZY_TOKEN_MINT', '')
FRENZY_TREASURY_ADDRESS = os.environ.get('FRENZY_TREASURY_ADDRESS', 'FrenzyTreasury...placeholder')
WITHDRAWAL_LIMIT_PER_DAY = 1000.0
WITHDRAWAL_APPROVAL_REQUIRED = True

SUBSCRIPTION_PRICES_FRENZY = {
    'starter': 15.0,
    'creator': 35.0,
    'pro': 75.0,
    'agency': 150.0
}

FRENZY_DISCOUNT_PERCENT = 20

SUPPORTED_CHAINS = {
    'solana': {
        'name': 'Solana',
        'tokens': ['FRENZY', 'USDC', 'SOL'],
        'explorer_url': 'https://solscan.io/tx/',
        'confirmations_required': 1
    },
    'ethereum': {
        'name': 'Ethereum',
        'tokens': ['USDC', 'ETH'],
        'explorer_url': 'https://etherscan.io/tx/',
        'confirmations_required': 12
    },
    'polygon': {
        'name': 'Polygon',
        'tokens': ['USDC', 'MATIC'],
        'explorer_url': 'https://polygonscan.com/tx/',
        'confirmations_required': 128
    }
}


@dataclass
class DepositAddress:
    """Generated deposit address for a user"""
    address: str
    chain: str
    token_symbol: str
    qr_data: str


class WalletService:
    """Manages user token wallets and transactions"""
    
    def __init__(self):
        self.treasury_address = FRENZY_TREASURY_ADDRESS
        self.token_mint = FRENZY_TOKEN_MINT
    
    def get_or_create_wallet(self, user_id: str, user_wallet_address: Optional[str] = None) -> Dict[str, Any]:
        """Get or create a token wallet for a user"""
        from app import db
        from models import TokenWallet, User
        
        user = User.query.get(user_id)
        if not user:
            return {'error': 'User not found'}
        
        wallet = TokenWallet.query.filter_by(user_id=user_id).first()
        
        if not wallet:
            deposit_address = user_wallet_address or user.wallet_address
            if not deposit_address:
                deposit_address = self._generate_deposit_address(user_id)
            
            wallet = TokenWallet(
                user_id=user_id,
                deposit_address=deposit_address,
                chain='solana'
            )
            db.session.add(wallet)
            db.session.commit()
            logger.info(f"Created token wallet for user {user_id}")
        
        return {
            'wallet_id': wallet.id,
            'deposit_address': wallet.deposit_address,
            'chain': wallet.chain,
            'token_balance': wallet.token_balance,
            'reserved_balance': wallet.reserved_balance,
            'available_balance': wallet.token_balance - wallet.reserved_balance,
            'auto_renew_enabled': wallet.auto_renew_enabled,
            'subscription_paid_until': wallet.subscription_paid_until.isoformat() if wallet.subscription_paid_until else None
        }
    
    def _generate_deposit_address(self, user_id: str) -> str:
        """Generate a deterministic deposit address for a user
        
        In production, this would derive a Solana address from a master key.
        For now, we use the user's Magic wallet address or generate a placeholder.
        """
        from models import User
        user = User.query.get(user_id)
        if user and user.wallet_address:
            return user.wallet_address
        
        seed = f"frenzy_deposit_{user_id}"
        hash_bytes = hashlib.sha256(seed.encode()).hexdigest()
        return f"Frenzy{hash_bytes[:40]}"
    
    def get_deposit_info(self, user_id: str, chain: str = 'solana') -> Dict[str, Any]:
        """Get deposit instructions for a user
        
        IMPORTANT: Users send tokens to the PLATFORM TREASURY address, not their personal address.
        The user's wallet ID is included in the memo/reference field for tracking.
        """
        wallet_info = self.get_or_create_wallet(user_id)
        if 'error' in wallet_info:
            return wallet_info
        
        chain_info = SUPPORTED_CHAINS.get(chain, SUPPORTED_CHAINS['solana'])
        
        return {
            'deposit_address': self.treasury_address,
            'chain': chain,
            'chain_name': chain_info['name'],
            'supported_tokens': chain_info['tokens'],
            'recommended_token': 'FRENZY' if chain == 'solana' else 'USDC',
            'current_balance': wallet_info['token_balance'],
            'instructions': self._get_deposit_instructions(chain),
            'qr_data': f"solana:{self.treasury_address}?spl-token={self.token_mint}&memo={user_id[:8]}" if chain == 'solana' else self.treasury_address,
            'memo_required': user_id[:8],
            'memo_instructions': f"Include memo: {user_id[:8]} to identify your deposit"
        }
    
    def _get_deposit_instructions(self, chain: str) -> List[str]:
        """Get deposit instructions for a chain"""
        if chain == 'solana':
            return [
                "Copy the deposit address above",
                "Open your Solana wallet (Phantom, Solflare, etc.)",
                "Send $FRENZY or USDC to the deposit address",
                "Your balance will update within 1 minute after confirmation"
            ]
        elif chain == 'ethereum':
            return [
                "Copy the deposit address above",
                "Open your Ethereum wallet (MetaMask, etc.)",
                "Send USDC (ERC-20) to the deposit address",
                "Your balance will update after 12 confirmations (~3 minutes)"
            ]
        elif chain == 'polygon':
            return [
                "Copy the deposit address above",
                "Open your Polygon wallet",
                "Send USDC to the deposit address",
                "Your balance will update after confirmation (~2 minutes)"
            ]
        return ["Copy the deposit address and send tokens from your wallet"]
    
    def record_deposit(self, user_id: str, amount: float, tx_hash: str,
                       chain: str = 'solana', token_symbol: str = 'FRENZY',
                       from_address: str = None, admin_user_id: str = None) -> Dict[str, Any]:
        """Record a confirmed deposit to user's wallet
        
        ADMIN-ONLY: This should only be called by admin after verifying
        the transaction on-chain. Fails without admin_user_id.
        """
        from app import db
        from models import TokenWallet, TokenTransaction
        
        if not admin_user_id:
            logger.error("record_deposit attempted without admin_user_id - BLOCKED")
            return {'error': 'Admin authorization required to credit deposits'}
        
        wallet = TokenWallet.query.filter_by(user_id=user_id).with_for_update().first()
        if not wallet:
            wallet_info = self.get_or_create_wallet(user_id)
            wallet = TokenWallet.query.filter_by(user_id=user_id).with_for_update().first()
        
        existing = TokenTransaction.query.filter_by(tx_hash=tx_hash, status='confirmed').first()
        if existing:
            return {'error': 'Transaction already confirmed', 'tx_id': existing.id}
        
        pending = TokenTransaction.query.filter_by(tx_hash=tx_hash, status='pending_verification').first()
        
        wallet.token_balance += amount
        wallet.total_deposited += amount
        new_balance = wallet.token_balance
        
        if pending:
            pending.amount = amount
            pending.balance_after = new_balance
            pending.status = 'confirmed'
            pending.confirmed_at = datetime.now()
            pending.from_address = from_address
            pending.to_address = self.treasury_address
            pending.notes = f'Verified by admin {admin_user_id}'
            tx = pending
        else:
            tx = TokenTransaction(
                wallet_id=wallet.id,
                user_id=user_id,
                tx_type='deposit',
                amount=amount,
                token_symbol=token_symbol,
                balance_after=new_balance,
                chain=chain,
                tx_hash=tx_hash,
                from_address=from_address,
                to_address=self.treasury_address,
                status='confirmed',
                confirmed_at=datetime.now(),
                notes=f'Direct deposit by admin {admin_user_id}'
            )
            db.session.add(tx)
        
        db.session.commit()
        
        logger.info(f"Recorded deposit: {amount} {token_symbol} for user {user_id}, tx: {tx_hash}, admin: {admin_user_id}")
        
        return {
            'success': True,
            'tx_id': tx.id,
            'amount': amount,
            'new_balance': new_balance,
            'token_symbol': token_symbol
        }
    
    def approve_withdrawal(self, tx_id: int, admin_user_id: str, on_chain_tx_hash: str = None) -> Dict[str, Any]:
        """Admin approves and processes a pending withdrawal
        
        This should be called after the admin has sent the on-chain transaction.
        """
        from app import db
        from models import TokenTransaction, TokenWallet
        
        tx = TokenTransaction.query.filter_by(id=tx_id, tx_type='withdrawal').first()
        if not tx:
            return {'error': 'Withdrawal not found'}
        
        if tx.status not in ['pending_approval', 'pending']:
            return {'error': f'Withdrawal is not pending (status: {tx.status})'}
        
        wallet = TokenWallet.query.filter_by(id=tx.wallet_id).with_for_update().first()
        if not wallet:
            return {'error': 'Wallet not found'}
        
        amount = abs(tx.amount)
        wallet.token_balance -= amount
        wallet.reserved_balance -= amount
        wallet.total_withdrawn += amount
        
        tx.status = 'confirmed'
        tx.confirmed_at = datetime.now()
        tx.tx_hash = on_chain_tx_hash
        tx.notes = f'Approved by admin {admin_user_id}'
        tx.balance_after = wallet.token_balance
        
        db.session.commit()
        
        logger.info(f"Withdrawal {tx_id} approved by admin {admin_user_id}, tx_hash: {on_chain_tx_hash}")
        
        return {
            'success': True,
            'tx_id': tx_id,
            'amount': amount,
            'status': 'confirmed'
        }
    
    def reject_withdrawal(self, tx_id: int, admin_user_id: str, reason: str = None) -> Dict[str, Any]:
        """Admin rejects a pending withdrawal, releasing reserved balance"""
        from app import db
        from models import TokenTransaction, TokenWallet
        
        tx = TokenTransaction.query.filter_by(id=tx_id, tx_type='withdrawal').first()
        if not tx:
            return {'error': 'Withdrawal not found'}
        
        if tx.status not in ['pending_approval', 'pending']:
            return {'error': f'Withdrawal is not pending (status: {tx.status})'}
        
        wallet = TokenWallet.query.filter_by(id=tx.wallet_id).with_for_update().first()
        if not wallet:
            return {'error': 'Wallet not found'}
        
        amount = abs(tx.amount)
        wallet.reserved_balance -= amount
        
        tx.status = 'rejected'
        tx.notes = f'Rejected by admin {admin_user_id}: {reason or "No reason provided"}'
        
        db.session.commit()
        
        logger.info(f"Withdrawal {tx_id} rejected by admin {admin_user_id}")
        
        return {
            'success': True,
            'tx_id': tx_id,
            'amount_released': amount,
            'status': 'rejected'
        }
    
    def request_withdrawal(self, user_id: str, amount: float,
                           to_address: str, token_symbol: str = 'FRENZY') -> Dict[str, Any]:
        """Request a withdrawal from user's wallet
        
        Withdrawals require admin approval and are processed manually from treasury.
        This ensures funds are verified before release.
        """
        from app import db
        from models import TokenWallet, TokenTransaction
        from datetime import datetime, timedelta
        
        wallet = TokenWallet.query.filter_by(user_id=user_id).first()
        if not wallet:
            return {'error': 'Wallet not found'}
        
        available = wallet.token_balance - wallet.reserved_balance
        if amount > available:
            return {'error': f'Insufficient balance. Available: {available} {token_symbol}'}
        
        if amount <= 0:
            return {'error': 'Amount must be positive'}
        
        if amount < 10:
            return {'error': 'Minimum withdrawal is 10 tokens'}
        
        today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        daily_withdrawals = TokenTransaction.query.filter(
            TokenTransaction.user_id == user_id,
            TokenTransaction.tx_type == 'withdrawal',
            TokenTransaction.created_at >= today_start
        ).all()
        daily_total = sum(abs(tx.amount) for tx in daily_withdrawals)
        
        if daily_total + amount > WITHDRAWAL_LIMIT_PER_DAY:
            return {'error': f'Daily withdrawal limit ({WITHDRAWAL_LIMIT_PER_DAY} tokens) exceeded'}
        
        wallet.reserved_balance += amount
        
        tx = TokenTransaction(
            wallet_id=wallet.id,
            user_id=user_id,
            tx_type='withdrawal',
            amount=-amount,
            token_symbol=token_symbol,
            balance_after=wallet.token_balance - amount,
            chain=wallet.chain,
            to_address=to_address,
            from_address=self.treasury_address,
            status='pending_approval' if WITHDRAWAL_APPROVAL_REQUIRED else 'pending',
            notes='Withdrawal requested - awaiting admin approval'
        )
        db.session.add(tx)
        db.session.commit()
        
        logger.info(f"Withdrawal requested: {amount} {token_symbol} for user {user_id} to {to_address}")
        
        return {
            'success': True,
            'tx_id': tx.id,
            'amount': amount,
            'to_address': to_address,
            'status': 'pending_approval',
            'reserved_balance': wallet.reserved_balance,
            'message': 'Withdrawal request submitted. Admin approval required. Processing within 24-48 hours.'
        }
    
    def pay_subscription(self, user_id: str, tier: str) -> Dict[str, Any]:
        """Pay for subscription using token balance
        
        Uses atomic balance update with row-level locking to prevent race conditions.
        """
        from app import db
        from models import TokenWallet, TokenTransaction, User
        from sqlalchemy import text
        
        if tier not in SUBSCRIPTION_PRICES_FRENZY:
            return {'error': f'Invalid tier: {tier}'}
        
        price = SUBSCRIPTION_PRICES_FRENZY[tier]
        discounted_price = price * (1 - FRENZY_DISCOUNT_PERCENT / 100)
        
        try:
            wallet = TokenWallet.query.filter_by(user_id=user_id).with_for_update().first()
            if not wallet:
                return {'error': 'Wallet not found. Please set up your wallet first.'}
            
            available = wallet.token_balance - wallet.reserved_balance
            if available < discounted_price:
                db.session.rollback()
                return {
                    'error': 'Insufficient balance',
                    'required': discounted_price,
                    'available': available,
                    'deposit_needed': discounted_price - available
                }
            
            wallet.token_balance -= discounted_price
            wallet.total_spent += discounted_price
            
            now = datetime.now()
            if wallet.subscription_paid_until and wallet.subscription_paid_until > now:
                wallet.subscription_paid_until = wallet.subscription_paid_until + timedelta(days=30)
            else:
                wallet.subscription_paid_until = now + timedelta(days=30)
            
            tx = TokenTransaction(
                wallet_id=wallet.id,
                user_id=user_id,
                tx_type='subscription_payment',
                amount=-discounted_price,
                token_symbol='FRENZY',
                balance_after=wallet.token_balance,
                chain=wallet.chain,
                status='confirmed',
                confirmed_at=now,
                reference_type='subscription',
                reference_id=tier,
                notes=f'{tier.title()} monthly subscription'
            )
            db.session.add(tx)
            
            user = User.query.get(user_id)
            if user:
                user.subscription_tier = tier
                user.is_restricted = False
                from stripe_service import TIER_LIMITS
                if tier in TIER_LIMITS:
                    user.credits_limit = TIER_LIMITS[tier]['credits']
            
            db.session.commit()
            
            logger.info(f"Subscription payment: {discounted_price} FRENZY for {tier} by user {user_id}")
            
            return {
                'success': True,
                'tier': tier,
                'amount_paid': discounted_price,
                'original_price': price,
                'discount_percent': FRENZY_DISCOUNT_PERCENT,
                'new_balance': wallet.token_balance,
                'subscription_paid_until': wallet.subscription_paid_until.isoformat()
            }
        except Exception as e:
            db.session.rollback()
            logger.error(f"Subscription payment failed: {e}")
            return {'error': 'Payment failed. Please try again.'}
    
    def get_subscription_prices(self) -> Dict[str, Any]:
        """Get subscription prices with token discount"""
        prices = {}
        for tier, price in SUBSCRIPTION_PRICES_FRENZY.items():
            discounted = price * (1 - FRENZY_DISCOUNT_PERCENT / 100)
            prices[tier] = {
                'stripe_price': price,
                'token_price': discounted,
                'discount_percent': FRENZY_DISCOUNT_PERCENT,
                'savings': price - discounted
            }
        return prices
    
    def get_transaction_history(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Get transaction history for a user (sanitized, no internal notes)"""
        from models import TokenTransaction
        
        limit = min(limit, 100)
        
        transactions = TokenTransaction.query.filter_by(user_id=user_id)\
            .order_by(TokenTransaction.created_at.desc())\
            .limit(limit)\
            .all()
        
        return [{
            'id': tx.id,
            'type': tx.tx_type,
            'amount': tx.amount,
            'token_symbol': tx.token_symbol,
            'balance_after': tx.balance_after,
            'chain': tx.chain,
            'tx_hash': tx.tx_hash,
            'status': tx.status,
            'created_at': tx.created_at.isoformat() if tx.created_at else None,
            'confirmed_at': tx.confirmed_at.isoformat() if tx.confirmed_at else None,
            'description': self._get_transaction_description(tx)
        } for tx in transactions]
    
    def _get_transaction_description(self, tx) -> str:
        """Generate user-friendly transaction description (no internal notes)"""
        if tx.tx_type == 'deposit':
            return f"Deposit of {abs(tx.amount):.2f} {tx.token_symbol}"
        elif tx.tx_type == 'withdrawal':
            return f"Withdrawal of {abs(tx.amount):.2f} {tx.token_symbol}"
        elif tx.tx_type == 'subscription_payment':
            ref = tx.reference_id or 'subscription'
            return f"{ref.title()} subscription payment"
        elif tx.tx_type == 'refund':
            return f"Refund of {abs(tx.amount):.2f} {tx.token_symbol}"
        return tx.tx_type.replace('_', ' ').title()
    
    def check_auto_renewal(self, user_id: str) -> Dict[str, Any]:
        """Check if user needs auto-renewal and process if enabled"""
        from models import TokenWallet, User
        
        wallet = TokenWallet.query.filter_by(user_id=user_id).first()
        if not wallet or not wallet.auto_renew_enabled:
            return {'auto_renewed': False, 'reason': 'Auto-renew not enabled'}
        
        if not wallet.subscription_paid_until:
            return {'auto_renewed': False, 'reason': 'No active subscription'}
        
        days_until_expiry = (wallet.subscription_paid_until - datetime.now()).days
        if days_until_expiry > 3:
            return {'auto_renewed': False, 'reason': f'Subscription valid for {days_until_expiry} more days'}
        
        user = User.query.get(user_id)
        if not user or not user.subscription_tier:
            return {'auto_renewed': False, 'reason': 'No subscription tier'}
        
        result = self.pay_subscription(user_id, user.subscription_tier)
        if result.get('success'):
            return {'auto_renewed': True, 'tier': user.subscription_tier, 'details': result}
        else:
            return {'auto_renewed': False, 'reason': result.get('error', 'Payment failed')}


class DepositMonitor:
    """Monitors blockchain for incoming deposits to user wallets
    
    In production, this would connect to Solana/Ethereum RPC nodes.
    For now, it provides the structure for manual verification and testing.
    """
    
    def __init__(self):
        self.solana_rpc = os.environ.get('SOLANA_RPC_URL', 'https://api.mainnet-beta.solana.com')
        self.wallet_service = WalletService()
    
    def verify_solana_transaction(self, tx_hash: str, user_id: str) -> Dict[str, Any]:
        """Verify a Solana transaction and credit user wallet if valid
        
        In production, this would:
        1. Fetch transaction from Solana RPC
        2. Verify it's to the user's deposit address
        3. Extract amount and token type
        4. Credit the wallet
        """
        from models import TokenWallet, TokenTransaction
        
        wallet = TokenWallet.query.filter_by(user_id=user_id).first()
        if not wallet:
            return {'error': 'Wallet not found'}
        
        existing = TokenTransaction.query.filter_by(tx_hash=tx_hash).first()
        if existing:
            return {'error': 'Transaction already processed', 'tx_id': existing.id}
        
        return {
            'verified': False,
            'message': 'Manual verification required - Solana RPC integration pending',
            'tx_hash': tx_hash,
            'deposit_address': wallet.deposit_address
        }
    
    def check_pending_deposits(self, user_id: str) -> List[Dict[str, Any]]:
        """Check for any pending deposits for a user
        
        In production, this would poll the blockchain for recent transactions
        to the user's deposit address.
        """
        from models import TokenWallet
        
        wallet = TokenWallet.query.filter_by(user_id=user_id).first()
        if not wallet:
            return []
        
        return []
    
    def manually_credit_deposit(self, admin_user_id: str, target_user_id: str,
                                 amount: float, tx_hash: str,
                                 token_symbol: str = 'FRENZY',
                                 notes: str = None) -> Dict[str, Any]:
        """Admin function to manually credit a deposit after verification
        
        This is used when automatic verification isn't available,
        or for testing purposes.
        """
        from models import User
        
        admin = User.query.get(admin_user_id)
        if not admin or admin.subscription_tier != 'admin':
            return {'error': 'Admin access required'}
        
        result = self.wallet_service.record_deposit(
            user_id=target_user_id,
            amount=amount,
            tx_hash=tx_hash,
            chain='solana',
            token_symbol=token_symbol
        )
        
        if result.get('success'):
            from models import TokenTransaction
            tx = TokenTransaction.query.get(result['tx_id'])
            if tx:
                tx.notes = notes or f'Manually credited by admin {admin_user_id}'
                from app import db
                db.session.commit()
        
        return result


deposit_monitor = DepositMonitor()
wallet_service = WalletService()
