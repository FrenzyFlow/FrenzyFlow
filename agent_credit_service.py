"""
AgentCreditService - Credit management for AI avatar agents.

Handles:
- Separate credit tracking from regular streaming credits
- Per-minute burn rates for TTS, RAG, and render
- Auto-downgrade when credits get low
- Credit reservation and consumption
"""

import os
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass

from app import app, db
from models import (
    User, Session, SessionAgent, AgentCreditLedger, AgentPreset
)


@dataclass
class CreditRates:
    """Credit burn rates per minute."""
    tts_per_minute: float = 0.10
    rag_per_call: float = 0.02
    render_per_minute: float = 0.05
    base_active_per_minute: float = 0.03
    
    @classmethod
    def from_tier(cls, tier: str) -> 'CreditRates':
        """Get rates based on subscription tier."""
        if tier == 'pro':
            return cls(
                tts_per_minute=0.08,
                rag_per_call=0.015,
                render_per_minute=0.04,
                base_active_per_minute=0.02
            )
        elif tier == 'enterprise':
            return cls(
                tts_per_minute=0.05,
                rag_per_call=0.01,
                render_per_minute=0.03,
                base_active_per_minute=0.01
            )
        return cls()


@dataclass
class CreditStatus:
    """Current credit status for an agent session."""
    available: float
    used_this_session: float
    tts_seconds: float
    rag_calls: int
    render_seconds: float
    estimated_remaining_minutes: float
    warning_level: str
    
    def to_dict(self) -> Dict:
        return {
            'available': self.available,
            'usedThisSession': self.used_this_session,
            'ttsSeconds': self.tts_seconds,
            'ragCalls': self.rag_calls,
            'renderSeconds': self.render_seconds,
            'estimatedRemainingMinutes': self.estimated_remaining_minutes,
            'warningLevel': self.warning_level
        }


class AgentCreditService:
    """
    Manages credit consumption for AI avatar agents.
    
    Credits are separate from regular streaming credits to
    allow fine-grained control over expensive AI features.
    """
    
    WARNING_THRESHOLDS = {
        'critical': 1.0,
        'warning': 5.0,
        'low': 10.0,
        'normal': float('inf')
    }
    
    DOWNGRADE_ORDER = [
        'pause_listening',
        'switch_to_idle_loop',
        'reduce_tts_quality',
        'remove_from_stage'
    ]
    
    def __init__(self, user: User, session: Session = None):
        self.user = user
        self.session = session
        self.rates = CreditRates.from_tier(user.subscription_tier)
    
    def get_available_credits(self) -> float:
        """Get user's available agent credits."""
        return self.user.avatar_minutes_balance or 0.0
    
    def get_session_usage(self, agent: SessionAgent) -> Dict:
        """Get usage for a specific agent in the session."""
        return {
            'ttsSeconds': agent.tts_seconds_used,
            'ragCalls': agent.rag_calls_used,
            'renderSeconds': agent.render_seconds_used
        }
    
    def calculate_session_cost(self, agent: SessionAgent) -> float:
        """Calculate total credit cost for an agent session."""
        tts_minutes = agent.tts_seconds_used / 60.0
        render_minutes = agent.render_seconds_used / 60.0
        
        cost = (
            tts_minutes * self.rates.tts_per_minute +
            agent.rag_calls_used * self.rates.rag_per_call +
            render_minutes * self.rates.render_per_minute
        )
        
        return cost
    
    def get_credit_status(self, agent: SessionAgent = None) -> CreditStatus:
        """Get comprehensive credit status."""
        available = self.get_available_credits()
        
        used = 0.0
        tts = 0.0
        rag = 0
        render = 0.0
        
        if agent:
            used = self.calculate_session_cost(agent)
            tts = agent.tts_seconds_used
            rag = agent.rag_calls_used
            render = agent.render_seconds_used
        
        burn_rate = (
            self.rates.tts_per_minute +
            self.rates.render_per_minute +
            self.rates.base_active_per_minute
        )
        
        remaining_minutes = available / burn_rate if burn_rate > 0 else 0
        
        warning = 'normal'
        for level, threshold in sorted(
            self.WARNING_THRESHOLDS.items(),
            key=lambda x: x[1]
        ):
            if available <= threshold:
                warning = level
                break
        
        return CreditStatus(
            available=available,
            used_this_session=used,
            tts_seconds=tts,
            rag_calls=rag,
            render_seconds=render,
            estimated_remaining_minutes=remaining_minutes,
            warning_level=warning
        )
    
    def charge_tts(
        self,
        agent: SessionAgent,
        duration_seconds: float,
        description: str = None
    ) -> bool:
        """
        Charge credits for TTS usage.
        
        Returns True if charge succeeded, False if insufficient credits.
        """
        minutes = duration_seconds / 60.0
        cost = minutes * self.rates.tts_per_minute
        
        return self._charge(
            agent=agent,
            amount=cost,
            entry_type='tts_usage',
            description=description or f'TTS for {duration_seconds:.1f}s'
        )
    
    def charge_rag(
        self,
        agent: SessionAgent,
        num_calls: int = 1,
        description: str = None
    ) -> bool:
        """Charge credits for RAG retrieval calls."""
        cost = num_calls * self.rates.rag_per_call
        
        return self._charge(
            agent=agent,
            amount=cost,
            entry_type='rag_usage',
            description=description or f'RAG {num_calls} call(s)'
        )
    
    def charge_render(
        self,
        agent: SessionAgent,
        duration_seconds: float,
        description: str = None
    ) -> bool:
        """Charge credits for avatar render time."""
        minutes = duration_seconds / 60.0
        cost = minutes * self.rates.render_per_minute
        
        return self._charge(
            agent=agent,
            amount=cost,
            entry_type='render_usage',
            description=description or f'Render for {duration_seconds:.1f}s'
        )
    
    def _charge(
        self,
        agent: SessionAgent,
        amount: float,
        entry_type: str,
        description: str
    ) -> bool:
        """Internal method to charge credits and log."""
        if amount <= 0:
            return True
        
        available = self.get_available_credits()
        
        if available < amount:
            return False
        
        new_balance = available - amount
        
        self.user.avatar_minutes_balance = new_balance
        self.user.avatar_minutes_used_this_period += amount
        
        ledger = AgentCreditLedger(
            user_id=self.user.id,
            session_id=self.session.id if self.session else None,
            agent_id=agent.id,
            entry_type=entry_type,
            amount=-amount,
            balance_after=new_balance,
            description=description
        )
        db.session.add(ledger)
        db.session.commit()
        
        return True
    
    def add_credits(
        self,
        amount: float,
        description: str = None,
        entry_type: str = 'credit_add'
    ) -> float:
        """Add credits to user's balance."""
        current = self.get_available_credits()
        new_balance = current + amount
        
        self.user.avatar_minutes_balance = new_balance
        
        ledger = AgentCreditLedger(
            user_id=self.user.id,
            entry_type=entry_type,
            amount=amount,
            balance_after=new_balance,
            description=description or f'Added {amount} credits'
        )
        db.session.add(ledger)
        db.session.commit()
        
        return new_balance
    
    def get_downgrade_recommendation(self, agent: SessionAgent) -> Optional[str]:
        """
        Get recommended downgrade action based on credit status.
        
        Returns the next downgrade action to take, or None if no action needed.
        """
        status = self.get_credit_status(agent)
        
        if status.warning_level == 'normal':
            return None
        
        runtime_config = agent.runtime_config or {}
        downgrades_applied = runtime_config.get('downgrades_applied', [])
        
        for action in self.DOWNGRADE_ORDER:
            if action not in downgrades_applied:
                return action
        
        return None
    
    def apply_downgrade(
        self,
        agent: SessionAgent,
        action: str
    ) -> Dict:
        """
        Apply a downgrade action to the agent.
        
        Returns the new runtime config.
        """
        runtime_config = agent.runtime_config or {}
        downgrades = runtime_config.get('downgrades_applied', [])
        
        if action not in downgrades:
            downgrades.append(action)
        
        if action == 'pause_listening':
            runtime_config['listening_enabled'] = False
        elif action == 'switch_to_idle_loop':
            runtime_config['render_mode'] = 'idle_loop'
        elif action == 'reduce_tts_quality':
            runtime_config['tts_quality'] = 'low'
        elif action == 'remove_from_stage':
            runtime_config['force_backstage'] = True
        
        runtime_config['downgrades_applied'] = downgrades
        agent.runtime_config = runtime_config
        db.session.commit()
        
        return runtime_config
    
    def get_ledger_history(
        self,
        limit: int = 50,
        agent_id: str = None
    ) -> List[Dict]:
        """Get credit ledger history."""
        query = AgentCreditLedger.query.filter_by(user_id=self.user.id)
        
        if agent_id:
            query = query.filter_by(agent_id=agent_id)
        
        entries = query.order_by(
            AgentCreditLedger.created_at.desc()
        ).limit(limit).all()
        
        return [e.to_dict() for e in entries]


def get_agent_credit_service(
    user_id: str,
    session_id: str = None
) -> Optional[AgentCreditService]:
    """Create an AgentCreditService for a user."""
    user = User.query.get(user_id)
    if not user:
        return None
    
    session = None
    if session_id:
        session = Session.query.get(session_id)
    
    return AgentCreditService(user, session)


def check_agent_credits(user_id: str, min_credits: float = 1.0) -> bool:
    """Quick check if user has sufficient agent credits."""
    user = User.query.get(user_id)
    if not user:
        return False
    return (user.avatar_minutes_balance or 0.0) >= min_credits
