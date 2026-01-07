"""
Helius RPC Client for Solana on-chain verification
"""
import os
import logging
import requests
from typing import Dict, Any, Optional
from datetime import datetime

logger = logging.getLogger(__name__)

class HeliusClient:
    """Client for Helius Solana RPC API"""
    
    def __init__(self):
        self.api_key = os.environ.get('HELIUS_API_KEY', '')
        self.rpc_url = f"https://mainnet.helius-rpc.com/?api-key={self.api_key}"
        self.timeout = 30
    
    def _rpc_call(self, method: str, params: list) -> Dict[str, Any]:
        """Make a JSON-RPC call to Helius"""
        if not self.api_key:
            return {'error': 'HELIUS_API_KEY not configured'}
        
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params
        }
        
        try:
            response = requests.post(
                self.rpc_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=self.timeout
            )
            response.raise_for_status()
            result = response.json()
            
            if 'error' in result:
                logger.error(f"Helius RPC error: {result['error']}")
                return {'error': result['error'].get('message', 'RPC error')}
            
            return result.get('result')
            
        except requests.exceptions.Timeout:
            logger.error("Helius RPC timeout")
            return {'error': 'Request timeout'}
        except requests.exceptions.RequestException as e:
            logger.error(f"Helius RPC request failed: {e}")
            return {'error': f'Request failed: {str(e)}'}
        except Exception as e:
            logger.error(f"Helius RPC unexpected error: {e}")
            return {'error': f'Unexpected error: {str(e)}'}
    
    def get_transaction(self, signature: str) -> Dict[str, Any]:
        """Get parsed transaction details by signature"""
        params = [
            signature,
            {
                "encoding": "jsonParsed",
                "maxSupportedTransactionVersion": 0
            }
        ]
        return self._rpc_call("getTransaction", params)
    
    def get_signature_status(self, signature: str) -> Dict[str, Any]:
        """Get confirmation status for a signature"""
        params = [[signature], {"searchTransactionHistory": True}]
        result = self._rpc_call("getSignatureStatuses", params)
        
        if isinstance(result, dict) and 'error' in result:
            return result
        
        if result and 'value' in result and result['value']:
            return result['value'][0]
        
        return {'error': 'Signature not found'}
    
    def is_confirmed(self, signature: str, min_confirmations: int = 1) -> bool:
        """Check if a transaction has enough confirmations"""
        status = self.get_signature_status(signature)
        
        if isinstance(status, dict) and 'error' in status:
            return False
        
        if not status:
            return False
        
        if status.get('err'):
            return False
        
        confirmation_status = status.get('confirmationStatus', '')
        if confirmation_status in ['finalized', 'confirmed']:
            return True
        
        confirmations = status.get('confirmations')
        if confirmations and confirmations >= min_confirmations:
            return True
        
        return False


class DepositVerifier:
    """Verify Solana deposits using Helius RPC"""
    
    def __init__(self):
        self.helius = HeliusClient()
        self.treasury_address = os.environ.get('FRENZY_TREASURY_ADDRESS', '')
        self.frenzy_token_mint = os.environ.get('FRENZY_TOKEN_MINT', '')
    
    def verify_deposit(self, tx_signature: str, expected_memo: str) -> Dict[str, Any]:
        """
        Verify a deposit transaction on-chain
        
        Returns:
            {
                'valid': bool,
                'amount': float (if valid),
                'from_address': str (if valid),
                'error': str (if invalid),
                'tx_data': dict (raw transaction for audit)
            }
        """
        if not self.treasury_address:
            return {'valid': False, 'error': 'Treasury address not configured'}
        
        if not self.helius.is_confirmed(tx_signature):
            return {'valid': False, 'error': 'Transaction not confirmed or not found'}
        
        tx_data = self.helius.get_transaction(tx_signature)
        
        if isinstance(tx_data, dict) and 'error' in tx_data:
            return {'valid': False, 'error': tx_data['error']}
        
        if not tx_data:
            return {'valid': False, 'error': 'Transaction not found'}
        
        if tx_data.get('meta', {}).get('err'):
            return {'valid': False, 'error': 'Transaction failed on-chain'}
        
        memo = self._extract_memo(tx_data)
        transfer = self._extract_token_transfer(tx_data)
        
        if not transfer:
            sol_transfer = self._extract_sol_transfer(tx_data)
            if sol_transfer:
                transfer = sol_transfer
        
        if not transfer:
            return {'valid': False, 'error': 'No transfer found in transaction'}
        
        if transfer['to_address'].lower() != self.treasury_address.lower():
            return {
                'valid': False, 
                'error': f"Transfer not to treasury. Got: {transfer['to_address'][:8]}..."
            }
        
        if not memo:
            return {
                'valid': False,
                'error': 'Transaction missing memo - cannot verify ownership'
            }
        
        if expected_memo not in memo:
            return {
                'valid': False,
                'error': f"Memo mismatch. Expected to contain: {expected_memo}"
            }
        
        if transfer.get('token_symbol') == 'FRENZY':
            if self.frenzy_token_mint:
                transfer_mint = transfer.get('mint', '')
                if not transfer_mint:
                    return {
                        'valid': False,
                        'error': 'Could not determine token mint from transaction'
                    }
                if transfer_mint != self.frenzy_token_mint:
                    return {
                        'valid': False,
                        'error': f'Invalid token mint - not FRENZY token. Got: {transfer_mint[:8]}...'
                    }
        
        return {
            'valid': True,
            'amount': transfer['amount'],
            'from_address': transfer['from_address'],
            'token_symbol': transfer.get('token_symbol', 'SOL'),
            'memo': memo,
            'tx_data': tx_data
        }
    
    def _extract_memo(self, tx_data: dict) -> Optional[str]:
        """Extract memo from transaction instructions"""
        try:
            message = tx_data.get('transaction', {}).get('message', {})
            instructions = message.get('instructions', [])
            
            for ix in instructions:
                if isinstance(ix, dict):
                    program = ix.get('program', '')
                    if program == 'spl-memo' or 'Memo' in ix.get('programId', ''):
                        parsed = ix.get('parsed', '')
                        if isinstance(parsed, str):
                            return parsed
                        if isinstance(parsed, dict):
                            return parsed.get('info', {}).get('memo', '')
            
            inner_instructions = tx_data.get('meta', {}).get('innerInstructions', [])
            for inner in inner_instructions:
                for ix in inner.get('instructions', []):
                    if isinstance(ix, dict):
                        if 'Memo' in ix.get('programId', ''):
                            return ix.get('parsed', '')
            
            return None
        except Exception as e:
            logger.error(f"Error extracting memo: {e}")
            return None
    
    def _extract_token_transfer(self, tx_data: dict) -> Optional[Dict[str, Any]]:
        """Extract SPL token transfer from transaction"""
        try:
            message = tx_data.get('transaction', {}).get('message', {})
            instructions = message.get('instructions', [])
            meta = tx_data.get('meta', {})
            
            post_balances = meta.get('postTokenBalances', [])
            pre_balances = meta.get('preTokenBalances', [])
            
            for ix in instructions:
                if isinstance(ix, dict):
                    program = ix.get('program', '')
                    if program == 'spl-token':
                        parsed = ix.get('parsed', {})
                        if isinstance(parsed, dict):
                            ix_type = parsed.get('type', '')
                            if ix_type in ['transfer', 'transferChecked']:
                                info = parsed.get('info', {})
                                
                                destination = info.get('destination', '')
                                
                                mint = info.get('mint', '')
                                
                                if not mint:
                                    for bal in post_balances:
                                        if bal.get('owner') == self.treasury_address:
                                            mint = bal.get('mint', '')
                                            break
                                    if not mint:
                                        for bal in post_balances:
                                            mint = bal.get('mint', '')
                                            if mint:
                                                break
                                
                                if ix_type == 'transferChecked':
                                    amount = float(info.get('tokenAmount', {}).get('uiAmount', 0))
                                else:
                                    amount = float(info.get('amount', 0)) / 1e9
                                
                                return {
                                    'from_address': info.get('source', info.get('authority', '')),
                                    'to_address': destination,
                                    'amount': amount,
                                    'token_symbol': 'FRENZY',
                                    'mint': mint
                                }
            
            return None
        except Exception as e:
            logger.error(f"Error extracting token transfer: {e}")
            return None
    
    def _extract_sol_transfer(self, tx_data: dict) -> Optional[Dict[str, Any]]:
        """Extract native SOL transfer from transaction"""
        try:
            message = tx_data.get('transaction', {}).get('message', {})
            instructions = message.get('instructions', [])
            
            for ix in instructions:
                if isinstance(ix, dict):
                    program = ix.get('program', '')
                    if program == 'system':
                        parsed = ix.get('parsed', {})
                        if isinstance(parsed, dict):
                            ix_type = parsed.get('type', '')
                            if ix_type == 'transfer':
                                info = parsed.get('info', {})
                                return {
                                    'from_address': info.get('source', ''),
                                    'to_address': info.get('destination', ''),
                                    'amount': float(info.get('lamports', 0)) / 1e9,
                                    'token_symbol': 'SOL'
                                }
            
            return None
        except Exception as e:
            logger.error(f"Error extracting SOL transfer: {e}")
            return None


helius_client = HeliusClient()
deposit_verifier = DepositVerifier()
