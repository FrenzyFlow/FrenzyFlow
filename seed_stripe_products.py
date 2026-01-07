#!/usr/bin/env python3
"""
Seed script to create Frenzy subscription products and prices in Stripe.
Run this script once to set up your pricing tiers.

Usage: python seed_stripe_products.py
"""

import os
import sys

def main():
    from stripe_service import stripe_service
    
    print("Connecting to Stripe...")
    stripe = stripe_service.get_stripe_client()
    
    print("Checking for existing products...")
    existing_products = stripe.Product.list(active=True, limit=100)
    existing_names = {p.name for p in existing_products.data}
    
    products_config = [
        {
            'name': 'Starter',
            'description': 'For growing creators. 150 minutes/month, no watermark, all aspect ratios, AI voiceover.',
            'metadata': {
                'tier': 'starter',
                'minutes_limit': '150',
                'clips_per_video': '10',
                'upload_limit_mb': '500',
                'features': 'No watermark, All aspect ratios, 12 caption styles, AI voiceover, Virality scoring'
            },
            'price_monthly': 1500,
        },
        {
            'name': 'Pro',
            'description': 'For serious creators. 500 minutes/month, unlimited clips, priority processing, voice cloning.',
            'metadata': {
                'tier': 'pro',
                'minutes_limit': '500',
                'clips_per_video': 'unlimited',
                'upload_limit_mb': '2048',
                'team_seats': '2',
                'features': 'Priority processing, Voice cloning, Filler word removal, 2 team seats'
            },
            'price_monthly': 2900,
        },
        {
            'name': 'Business',
            'description': 'For teams and agencies. 2,000 minutes/month, 10 team seats, white-label exports.',
            'metadata': {
                'tier': 'business',
                'minutes_limit': '2000',
                'clips_per_video': 'unlimited',
                'upload_limit_mb': '10240',
                'team_seats': '10',
                'features': 'All Pro features, 10GB uploads, White-label exports, Priority support'
            },
            'price_monthly': 7900,
        }
    ]
    
    created_products = []
    created_prices = []
    
    for config in products_config:
        if config['name'] in existing_names:
            print(f"  Skipping '{config['name']}' - already exists")
            existing = [p for p in existing_products.data if p.name == config['name']][0]
            created_products.append(existing)
            
            existing_prices = stripe.Price.list(product=existing.id, active=True)
            if existing_prices.data:
                created_prices.append(existing_prices.data[0])
            continue
        
        print(f"  Creating product: {config['name']}")
        product = stripe.Product.create(
            name=config['name'],
            description=config['description'],
            metadata=config['metadata']
        )
        created_products.append(product)
        
        print(f"  Creating monthly price: ${config['price_monthly']/100}/month")
        price = stripe.Price.create(
            product=product.id,
            unit_amount=config['price_monthly'],
            currency='usd',
            recurring={'interval': 'month'},
            metadata={
                'tier': config['metadata']['tier'],
                'interval': 'monthly'
            }
        )
        created_prices.append(price)
    
    print("\n" + "="*60)
    print("STRIPE PRODUCTS CREATED SUCCESSFULLY!")
    print("="*60)
    print("\nUpdate your stripe_service.py with these price IDs:\n")
    
    price_map = {}
    for i, (product, price) in enumerate(zip(created_products, created_prices)):
        tier = products_config[i]['metadata']['tier']
        price_map[tier] = price.id
        print(f"  '{price.id}': '{tier}',  # {product.name} - ${price.unit_amount/100}/mo")
    
    print("\n" + "="*60)
    print("Copy the price IDs above to update get_tier_from_price_id() in stripe_service.py")
    print("="*60)
    
    return price_map


if __name__ == '__main__':
    try:
        price_map = main()
        print("\nDone!")
    except Exception as e:
        print(f"\nError: {e}")
        sys.exit(1)
