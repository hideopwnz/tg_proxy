import time
import logging
from typing import Dict
from .internet_check import is_internet_available

log = logging.getLogger(__name__)

class CircuitBreaker:
    def __init__(self):
        self.failures: Dict[str, int] = {}
        self.banned_until: Dict[str, float] = {}

    def _make_key(self, dc: int, domain: str) -> str:
        return f"{dc}:{domain}"

    def is_available(self, dc: int, domain: str) -> bool:
        key = self._make_key(dc, domain)
        banned_until = self.banned_until.get(key, 0)
        if time.time() < banned_until:
            return False
        return True

    def record_failure(self, dc: int, domain: str):
        # === ИНТЕРНЕТ-ФИЛЬТР ===
        if not is_internet_available():
            log.debug(f"[CircuitBreaker] Ignored failure for {domain} (DC{dc}) - no internet connection")
            return

        key = self._make_key(dc, domain)
        fails = self.failures.get(key, 0) + 1
        self.failures[key] = fails
        
        # Exponential backoff: 60s, 120s, 240s, max 300s (5 min)
        cooldown = min(60 * (2 ** (fails - 1)), 300)
        self.banned_until[key] = time.time() + cooldown
        
        log.info(f"[CircuitBreaker] Banned {domain} for DC{dc} for {cooldown}s (fails: {fails})")

    def record_success(self, dc: int, domain: str):
        key = self._make_key(dc, domain)
        if key in self.failures or key in self.banned_until:
            self.failures.pop(key, None)
            self.banned_until.pop(key, None)
            log.info(f"[CircuitBreaker] Unbanned {domain} for DC{dc} (success)")

# Global instance
cb = CircuitBreaker()
