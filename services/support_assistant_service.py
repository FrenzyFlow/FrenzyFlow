"""
AI Support Assistant Service
Uses Claude AI with a knowledge base about the Frenzy platform to help users.
"""

import os
import json
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
from anthropic import Anthropic

KNOWLEDGE_BASE = """
# Frenzy Platform Knowledge Base

## Overview
Frenzy is an AI-powered video clipping platform that transforms long-form content into viral social media clips for TikTok, YouTube Shorts, and Instagram Reels.

## Getting Started

### How to Upload a Video
1. Click the "Add Video" button on your dashboard
2. Paste a URL from YouTube, TikTok, Instagram, Twitter/X, Vimeo, or 1000+ other platforms
3. Or click "Upload" to upload a video file directly from your device
4. Wait for the video to download and process

### How to Generate Clips
1. Select a video from your library
2. Click "Generate Clips"
3. Choose your clip length preference (15s, 30s, 60s, or Auto)
4. Select the language if it's not English
5. Wait for AI to analyze and generate viral-ready clips
6. Review and download your clips

### Clip Generation Settings
- **Language**: Select the spoken language for accurate transcription
- **Clip Length**: Choose target duration or let AI decide
- **Caption Style**: Pick from 12 modern caption styles
- **Frenzy Mode**: Add beat-synced effects for extra engagement

## Features

### AI Clip Detection
- Uses GPT-4o to identify viral moments
- Detects hooks, punchlines, and emotional peaks
- Analyzes scene changes and visual engagement
- Removes filler words automatically

### Caption Styles
12 professional caption styles available:
- Classic, Modern, Bold, Neon, Gradient, Minimal
- Gaming, Vlog, Interview, Podcast, Tutorial, Story

### Auto-Reframe
- Automatically crops videos to 9:16 for vertical formats
- Uses face detection to keep subjects centered
- Motion-aware cropping for dynamic content

### Frenzy Mode
Beat-synced visual effects:
- Zoom pulses on beat drops
- Flash effects
- Color boosts
- Camera shakes

### AI Background Music
Generate custom music for your clips:
- 18 genres available
- 9 mood options
- Automatically syncs to video length

### Video AI Agent
Natural language video editing:
- "Make it more dramatic"
- "Add subtitles in Spanish"
- "Speed up the boring parts"
- "Add a fade transition"

### AI VFX with Runway ML
Hollywood-quality video effects:
- Style transfer (anime, vintage, etc.)
- Background replacement
- AI video extension
- Text-to-video generation

## Subscription Plans

### Free Plan
- 5 minutes of video processing per month
- Basic caption styles
- Standard quality exports

### Creator Plan ($20/month)
- 60 minutes of video processing
- All caption styles
- HD exports
- Priority processing
- Email support

### Pro Plan ($50/month)
- 200 minutes of video processing
- All features included
- 4K exports
- API access
- Priority support
- Custom branding

### Business Plan ($100/month)
- 500 minutes of video processing
- Everything in Pro
- Team seats
- Dedicated support
- SLA guarantee

## Credits & Billing

### How Credits Work
- 1 credit = 1 minute of video processing
- Credits reset monthly on your billing date
- Unused credits don't roll over
- Each clip generated uses credits based on source video duration analyzed

### Adding Credits
- Upgrade your plan for more monthly credits
- Purchase credit packs for one-time use
- Use $FRENZY tokens for discounted credits

### $FRENZY Token
- SPL token on Solana blockchain
- 20% discount when paying with tokens
- Connect your Solana wallet to use
- Deposit tokens to your Frenzy wallet

## Troubleshooting

### Video Won't Download
- Check if the URL is valid and publicly accessible
- Some platforms may require the video to be public
- Try refreshing the page and resubmitting
- Private or age-restricted videos may not download

### Clips Not Generating
- Ensure you have enough credits
- Check if the video has audio (needed for transcription)
- Videos under 30 seconds may not generate clips
- Try a different language setting if transcription fails

### Low Quality Exports
- Upgrade to Creator or Pro for HD/4K exports
- Source video quality affects output quality
- Some effects may reduce quality slightly

### Payment Issues
- Check your card details are correct
- Ensure your bank allows international transactions
- Try a different payment method
- Contact support if the issue persists

### Account Access
- Use "Forgot Password" on the login page
- Check spam folder for reset emails
- Magic link logins expire after 15 minutes
- Contact support for account recovery

## Contact & Support
- Email: support@frenzyflow.app
- Response time: Within 24 hours
- Business hours: 9 AM - 6 PM EST, Monday-Friday

## Platform Requirements
- Modern web browser (Chrome, Firefox, Safari, Edge)
- Stable internet connection
- Videos must be under 4 hours long
- Supported formats: MP4, MOV, WEBM, AVI

## Privacy & Security
- Videos are encrypted during upload and storage
- We never share your content with third parties
- You retain full ownership of your videos and clips
- Delete your data anytime from Settings
"""

AI_INTEGRATIONS_ANTHROPIC_API_KEY = os.environ.get("AI_INTEGRATIONS_ANTHROPIC_API_KEY")
AI_INTEGRATIONS_ANTHROPIC_BASE_URL = os.environ.get("AI_INTEGRATIONS_ANTHROPIC_BASE_URL")

logger = logging.getLogger(__name__)


def get_anthropic_client() -> Optional[Anthropic]:
    """Get Anthropic client for AI integrations."""
    if not AI_INTEGRATIONS_ANTHROPIC_API_KEY or not AI_INTEGRATIONS_ANTHROPIC_BASE_URL:
        logger.error("Anthropic AI integration not configured")
        return None
    return Anthropic(
        api_key=AI_INTEGRATIONS_ANTHROPIC_API_KEY,
        base_url=AI_INTEGRATIONS_ANTHROPIC_BASE_URL
    )


def search_knowledge_base(query: str) -> List[Dict[str, str]]:
    """
    Search the knowledge base for relevant articles.
    Returns matched sections with titles and content.
    """
    from app import db
    from models import KnowledgeArticle
    
    results = []
    
    try:
        articles = KnowledgeArticle.query.filter(
            KnowledgeArticle.is_active == True
        ).order_by(KnowledgeArticle.priority.desc()).all()
        
        query_lower = query.lower()
        for article in articles:
            content_lower = article.content.lower()
            title_lower = article.title.lower()
            keywords = (article.keywords or '').lower()
            
            if (query_lower in content_lower or 
                query_lower in title_lower or
                any(word in content_lower or word in title_lower or word in keywords 
                    for word in query_lower.split())):
                results.append({
                    'id': article.id,
                    'title': article.title,
                    'category': article.category,
                    'content': article.content[:500] + '...' if len(article.content) > 500 else article.content
                })
                
                article.view_count = (article.view_count or 0) + 1
                
        db.session.commit()
        
    except Exception as e:
        logger.error(f"Error searching knowledge base: {e}")
    
    return results[:5]


def get_chat_response(
    user_message: str,
    session_id: str,
    user_id: str,
    conversation_history: Optional[List[Dict[str, str]]] = None
) -> Dict[str, Any]:
    """
    Get AI response for a user message.
    Uses Claude with tool calling for real diagnostics.
    """
    from app import db
    from models import SupportSession, SupportMessage, User
    from services.support_diagnostics_service import SUPPORT_TOOLS, execute_tool
    
    client = get_anthropic_client()
    if not client:
        return {
            'success': False,
            'error': 'AI assistant is temporarily unavailable',
            'should_escalate': True
        }
    
    try:
        user = User.query.get(user_id)
        user_context = ""
        if user:
            user_context = f"""
User Context:
- Name: {user.name or 'Unknown'}
- Subscription: {user.subscription_tier or 'free'}
- Credits: {user.credits_used or 0}/{user.credits_limit or 60} used
- Member Since: {user.created_at.strftime('%B %Y') if user.created_at else 'Unknown'}
"""

        kb_results = search_knowledge_base(user_message)
        kb_context = ""
        kb_citations = []
        if kb_results:
            kb_context = "\n\nRelevant Knowledge Base Articles:\n"
            for article in kb_results:
                kb_context += f"\n### {article['title']}\n{article['content']}\n"
                kb_citations.append({'id': article['id'], 'title': article['title']})
        
        system_prompt = f"""You are Frenzy's AI Support Assistant - a helpful, capable support agent for the Frenzy video clipping platform.

You have access to REAL tools to help users. USE THEM to actually diagnose and solve problems:
- get_user_account: Check user's credits, subscription, and usage
- get_recent_activity: See user's recent videos and jobs
- check_video_status: Check status of a specific video or their latest one
- validate_url: Test if a video URL is accessible and why it might fail
- check_system_status: Check if Frenzy systems are operational

IMPORTANT: Always use tools to get real data before answering. Don't guess or deflect to tickets.

{user_context}

{kb_context}

{KNOWLEDGE_BASE}

Guidelines:
- Use tools proactively to diagnose issues
- Give specific, actionable answers based on real data
- Only suggest creating a ticket if you genuinely cannot solve the problem
- For billing/refund requests, offer to escalate (you can't process those)
- Be concise and friendly
- Keep responses under 150 words unless explaining complex steps
"""

        messages = []
        if conversation_history:
            for msg in conversation_history[-10:]:
                messages.append({
                    'role': msg['role'],
                    'content': msg['content']
                })
        
        messages.append({
            'role': 'user',
            'content': user_message
        })
        
        response = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=1024,
            system=system_prompt,
            messages=messages,
            tools=SUPPORT_TOOLS
        )
        
        max_tool_iterations = 3
        iteration = 0
        
        while response.stop_reason == "tool_use" and iteration < max_tool_iterations:
            iteration += 1
            
            assistant_content = []
            tool_results = []
            
            for block in response.content:
                if block.type == "tool_use":
                    assistant_content.append({
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input or {}
                    })
                    
                    logger.info(f"Executing support tool: {block.name}")
                    result = execute_tool(block.name, user_id, block.input or {})
                    
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result)
                    })
                elif block.type == "text":
                    assistant_content.append({
                        "type": "text",
                        "text": block.text
                    })
            
            messages.append({"role": "assistant", "content": assistant_content})
            messages.append({"role": "user", "content": tool_results})
            
            response = client.messages.create(
                model="claude-sonnet-4-5",
                max_tokens=1024,
                system=system_prompt,
                messages=messages,
                tools=SUPPORT_TOOLS
            )
        
        assistant_message = ""
        for block in response.content:
            if hasattr(block, 'text'):
                assistant_message += block.text
        
        if not assistant_message:
            assistant_message = "I'm having trouble responding right now. Would you like me to create a support ticket so our team can help you?"
        
        should_escalate = any(phrase in assistant_message.lower() for phrase in [
            'create a support ticket',
            'escalate to human',
            'contact support',
            'support team will',
            'human agent',
            'refund'
        ])
        
        session = SupportSession.query.get(session_id)
        if session:
            user_msg = SupportMessage(
                session_id=session_id,
                role='user',
                content=user_message
            )
            db.session.add(user_msg)
            
            assistant_msg = SupportMessage(
                session_id=session_id,
                role='assistant',
                content=assistant_message,
                kb_citations=json.dumps(kb_citations) if kb_citations else None
            )
            db.session.add(assistant_msg)
            
            session.updated_at = datetime.now()
            db.session.commit()
        
        return {
            'success': True,
            'message': assistant_message,
            'should_escalate': should_escalate,
            'kb_citations': kb_citations,
            'session_id': session_id
        }
        
    except Exception as e:
        logger.error(f"Error getting chat response: {e}")
        return {
            'success': False,
            'error': str(e),
            'should_escalate': True
        }


def create_support_session(user_id: str) -> Optional[str]:
    """Create a new support chat session."""
    from app import db
    from models import SupportSession
    
    try:
        session = SupportSession(
            user_id=user_id,
            status='active'
        )
        db.session.add(session)
        db.session.commit()
        return session.id
    except Exception as e:
        logger.error(f"Error creating support session: {e}")
        db.session.rollback()
        return None


def get_session_history(session_id: str) -> List[Dict[str, Any]]:
    """Get conversation history for a session."""
    from models import SupportMessage
    
    try:
        messages = SupportMessage.query.filter_by(
            session_id=session_id
        ).order_by(SupportMessage.created_at.asc()).all()
        
        return [msg.to_dict() for msg in messages]
    except Exception as e:
        logger.error(f"Error getting session history: {e}")
        return []


def get_user_sessions(user_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Get recent support sessions for a user."""
    from models import SupportSession
    
    try:
        sessions = SupportSession.query.filter_by(
            user_id=user_id
        ).order_by(SupportSession.updated_at.desc()).limit(limit).all()
        
        return [session.to_dict() for session in sessions]
    except Exception as e:
        logger.error(f"Error getting user sessions: {e}")
        return []


def create_support_ticket(
    user_id: str,
    subject: str,
    message: str,
    session_id: Optional[str] = None,
    category: str = 'general',
    priority: str = 'medium'
) -> Optional[Dict[str, Any]]:
    """Create a support ticket and notify the team."""
    from app import db
    from models import SupportTicket, SupportSession, SupportMessage, User
    
    try:
        user = User.query.get(user_id)
        
        transcript = None
        if session_id:
            messages = SupportMessage.query.filter_by(
                session_id=session_id
            ).order_by(SupportMessage.created_at.asc()).all()
            
            if messages:
                transcript = json.dumps([{
                    'role': msg.role,
                    'content': msg.content,
                    'timestamp': msg.created_at.isoformat() if msg.created_at else None
                } for msg in messages])
        
        ticket = SupportTicket(
            user_id=user_id,
            session_id=session_id,
            subject=subject,
            message=message,
            category=category,
            priority=priority,
            context={
                'subscription': user.subscription_tier if user else 'unknown',
                'email': user.email if user else 'unknown',
                'created_at': datetime.now().isoformat()
            },
            transcript=transcript
        )
        db.session.add(ticket)
        
        if session_id:
            session = SupportSession.query.get(session_id)
            if session:
                session.escalated = True
        
        db.session.commit()
        
        send_ticket_notification(ticket, user)
        
        return ticket.to_dict()
        
    except Exception as e:
        logger.error(f"Error creating support ticket: {e}")
        db.session.rollback()
        return None


def send_ticket_notification(ticket, user) -> bool:
    """Send email notification for new support ticket via Resend."""
    import resend
    
    resend_api_key = os.environ.get('RESEND_API_KEY')
    if not resend_api_key:
        logger.warning("Resend API key not configured, skipping ticket notification")
        return False
    
    try:
        resend.api_key = resend_api_key
        
        transcript_html = ""
        if ticket.transcript:
            try:
                messages = json.loads(ticket.transcript)
                transcript_html = "<h3>Chat Transcript:</h3><div style='background: #f5f5f5; padding: 15px; border-radius: 8px;'>"
                for msg in messages:
                    role = "User" if msg['role'] == 'user' else "AI Assistant"
                    transcript_html += f"<p><strong>{role}:</strong> {msg['content']}</p>"
                transcript_html += "</div>"
            except:
                pass
        
        html_content = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
            <h1 style="color: #FF0080;">New Support Ticket</h1>
            
            <div style="background: #f0f0f0; padding: 20px; border-radius: 8px; margin: 20px 0;">
                <p><strong>Ticket ID:</strong> {ticket.id}</p>
                <p><strong>Priority:</strong> <span style="color: {'#ff4444' if ticket.priority == 'high' else '#ff9800' if ticket.priority == 'medium' else '#4caf50'};">{ticket.priority.upper()}</span></p>
                <p><strong>Category:</strong> {ticket.category}</p>
                <p><strong>User Email:</strong> {user.email if user else 'Unknown'}</p>
                <p><strong>Subscription:</strong> {user.subscription_tier if user else 'Unknown'}</p>
                <p><strong>Created:</strong> {ticket.created_at.strftime('%Y-%m-%d %H:%M:%S UTC') if ticket.created_at else 'Unknown'}</p>
            </div>
            
            <h2>Subject: {ticket.subject}</h2>
            
            <div style="background: #fff; border: 1px solid #ddd; padding: 15px; border-radius: 8px;">
                <p>{ticket.message}</p>
            </div>
            
            {transcript_html}
            
            <p style="margin-top: 30px; color: #666;">
                Reply to this email to respond to the customer.
            </p>
        </div>
        """
        
        r = resend.Emails.send({
            "from": "Frenzy Support <support@frenzyflow.app>",
            "to": ["support@frenzyflow.app"],
            "subject": f"[{ticket.priority.upper()}] New Ticket: {ticket.subject}",
            "html": html_content,
            "reply_to": user.email if user else None
        })
        
        ticket.email_sent = True
        from app import db
        db.session.commit()
        
        logger.info(f"Sent ticket notification for ticket {ticket.id}")
        return True
        
    except Exception as e:
        logger.error(f"Failed to send ticket notification: {e}")
        return False


def seed_knowledge_base():
    """Seed the knowledge base with initial articles."""
    from app import db
    from models import KnowledgeArticle
    
    articles = [
        {
            'title': 'Getting Started with Frenzy',
            'slug': 'getting-started',
            'category': 'basics',
            'priority': 100,
            'keywords': 'start, begin, new, tutorial, how to',
            'content': '''Welcome to Frenzy! Here's how to get started:

1. **Upload a Video**: Click "Add Video" and paste a URL from YouTube, TikTok, Instagram, or upload directly.

2. **Generate Clips**: Select your video and click "Generate Clips". Our AI will find the best moments.

3. **Customize**: Choose caption styles, add effects, and adjust clip length.

4. **Export**: Download your viral-ready clips in HD or 4K quality.

Need more help? Chat with our AI assistant or contact support@frenzyflow.app'''
        },
        {
            'title': 'Understanding Credits',
            'slug': 'credits',
            'category': 'billing',
            'priority': 90,
            'keywords': 'credits, minutes, billing, cost, price, limit',
            'content': '''Credits in Frenzy work on a per-minute basis:

- 1 credit = 1 minute of video processing
- Credits are based on source video duration analyzed
- Credits reset monthly on your billing date
- Unused credits don't roll over

**Credit Limits by Plan:**
- Free: 5 minutes/month
- Creator ($20/mo): 60 minutes/month
- Pro ($50/mo): 200 minutes/month
- Business ($100/mo): 500 minutes/month

You can purchase additional credit packs or use $FRENZY tokens for a 20% discount.'''
        },
        {
            'title': 'Video Download Issues',
            'slug': 'download-issues',
            'category': 'troubleshooting',
            'priority': 80,
            'keywords': 'download, error, not working, failed, url',
            'content': '''If your video won't download, try these steps:

1. **Check the URL**: Make sure it's a valid, public video URL
2. **Try Again**: Refresh and resubmit - temporary issues happen
3. **Platform Support**: We support YouTube, TikTok, Instagram, Twitter/X, Vimeo, and 1000+ sites
4. **Private Videos**: Private or age-restricted videos may not work
5. **Length Limits**: Videos must be under 4 hours

Still not working? Our AI couldn't access the video. Try uploading directly instead.'''
        },
        {
            'title': 'Clip Generation Problems',
            'slug': 'clip-generation',
            'category': 'troubleshooting',
            'priority': 80,
            'keywords': 'clips, generate, not working, failed, transcription',
            'content': '''If clips aren't generating properly:

1. **Check Credits**: Ensure you have enough credits remaining
2. **Audio Required**: Videos need clear audio for transcription
3. **Minimum Length**: Source video should be at least 30 seconds
4. **Language Setting**: Select the correct spoken language
5. **Wait Time**: Complex videos may take 5-10 minutes

If transcription fails, try selecting a different language or ensure the audio is clear.'''
        },
        {
            'title': 'Account and Login Help',
            'slug': 'account-help',
            'category': 'account',
            'priority': 70,
            'keywords': 'login, password, account, reset, access, email',
            'content': '''Having trouble accessing your account?

**Forgot Password:**
1. Click "Forgot Password" on the login page
2. Enter your email address
3. Check your inbox (and spam folder) for the reset link
4. Reset link expires in 15 minutes

**Magic Link Login:**
- Check spam folder for login email
- Links expire after 15 minutes
- Try again if expired

**Still Can't Access?**
Contact support@frenzyflow.app with your account email for manual recovery.'''
        },
        {
            'title': 'Subscription and Billing',
            'slug': 'subscription-billing',
            'category': 'billing',
            'priority': 85,
            'keywords': 'subscription, payment, cancel, refund, charge, invoice',
            'content': '''Managing your Frenzy subscription:

**Change Plan:**
Go to Settings > Subscription to upgrade or downgrade. Changes take effect immediately.

**Cancel Subscription:**
Cancel anytime from Settings > Subscription. You'll retain access until the billing period ends.

**Payment Issues:**
- Verify card details are correct
- Ensure international transactions are enabled
- Try a different payment method

**Billing Questions:**
For refunds or billing disputes, please contact support@frenzyflow.app with your account email.

Note: Our support team handles refund requests on a case-by-case basis.'''
        }
    ]
    
    try:
        for article_data in articles:
            existing = KnowledgeArticle.query.filter_by(slug=article_data['slug']).first()
            if not existing:
                article = KnowledgeArticle(**article_data)
                db.session.add(article)
                logger.info(f"Added knowledge article: {article_data['title']}")
        
        db.session.commit()
        logger.info("Knowledge base seeded successfully")
        return True
    except Exception as e:
        logger.error(f"Error seeding knowledge base: {e}")
        db.session.rollback()
        return False
