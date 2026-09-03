import logging
import os
import string
import random
import socket as _socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from dataclasses import dataclass, field
from typing import Dict, List
from urllib.request import Request

from .balancer import balancer
from .utils import build_github_opener

log = logging.getLogger('tg-mtproto-proxy')

CFPROXY_DOMAINS_URLS = [
    "https://raw.githubusercontent.com/Flowseal/tg-ws-proxy/main/.github/cfproxy-domains.txt",
    # Add more backup URLs here if needed
]

_CFPROXY_ENC: List[str] = [
    'virkgj.com', 
    'vmmzovy.com', 
    'mkuosckvso.com', 
    'zaewayzmplad.com', 
    'twdmbzcm.com',
    'awzwsldi.com',
    'clngqrflngqin.com',
    'tjacxbqtj.com',
    'bxaxtxmrw.com',
    'dmohrsgmohcrwb.com'
    'vwbmtmoi.com',
    'khgrre.com',
    'ulihssf.com',
    'tmhqsdqmfpmk.com',
    'xwuwoqbm.com'
]
_S = ''.join(chr(c) for c in (46, 99, 111, 46, 117, 107))


def _dd(s: str) -> str:
    """Only for decoding CF proxy domains"""
    if not s[-4:] == '.com':
        return s
    p, n = s[:-4], sum(c.isalpha() for c in s[:-4])
    return ''.join(
        chr((ord(c) - (97 if c > '`' else 65) - n) % 26 + (97 if c > '`' else 65))
        if c.isalpha() else c for c in p
    ) + _S


CFPROXY_DEFAULT_DOMAINS: List[str] = [_dd(d) for d in _CFPROXY_ENC]
_CFPROXY_MIN_VALID_DOMAINS = 3


@dataclass
class ProxyConfig:
    port: int = 1443
    host: str = '0.0.0.0'
    secret: str = 'a3f5c8d1e9b2047f6a1c8e3d5b7f9024'
    dc_redirects: Dict[int, str] = field(default_factory=lambda: {2: '149.154.167.220', 4: '149.154.167.220'})
    buffer_size: int = 256 * 1024
    pool_size: int = 4
    fallback_cfproxy: bool = True
    cfproxy_user_domains: List[str] = field(default_factory=list)
    cfproxy_worker_domains: List[str] = field(default_factory=list)
    fake_tls_domain: str = ''
    proxy_protocol: bool = False


proxy_config = ProxyConfig()


def coerce_domain_list(value) -> List[str]:
    if isinstance(value, str):
        items = value.replace(',', ' ').replace(';', ' ').split()
    elif isinstance(value, (list, tuple)):
        items: List[str] = []
        for entry in value:
            if isinstance(entry, str):
                items.extend(entry.replace(',', ' ').replace(';', ' ').split())
    else:
        return []
    seen = set()
    result: List[str] = []
    for item in items:
        item = item.strip()
        if not item:
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _parse_domains_text(text: str) -> List[str]:
    encoded = [
        line.strip() for line in text.splitlines()
        if line.strip() and not line.startswith('#')
    ]
    return [_dd(d) for d in encoded]

def _fetch_from_url(url: str) -> List[str]:
    try:
        req = Request(url + "?" + "".join(random.choices(string.ascii_letters, k=7)),
                       headers={'User-Agent': 'tg-ws-proxy'})
        with build_github_opener().open(req, timeout=10) as resp:
            text = resp.read().decode('utf-8', errors='replace')
        domains = _parse_domains_text(text)
        log.debug("Fetched %d domains from %s", len(domains), url)
        return domains
    except Exception as exc:
        log.warning("Failed to fetch CF proxy domain list from %s: %s", url, repr(exc))
        return []

def _fetch_from_local_file() -> List[str]:
    # Ищем custom-domains.txt строго рядом с .exe или в корне проекта
    import sys
    from pathlib import Path
    if getattr(sys, 'frozen', False):
        base_dir = Path(sys.executable).parent
    else:
        base_dir = Path(__file__).resolve().parent.parent
    file_path = base_dir / ".github" / "custom-domains.txt"
    if not os.path.exists(file_path):
        return []
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            text = f.read()
        domains = _parse_domains_text(text)
        log.info("Loaded %d custom domains from local file %s", len(domains), file_path)
        return domains
    except Exception as exc:
        log.warning("Failed to read local custom domains from %s: %s", file_path, repr(exc))
        return []

def _fetch_cfproxy_domain_list() -> List[str]:
    all_domains = []
    
    # 1. Загружаем из локального файла (высший приоритет для пользовательских доменов)
    all_domains.extend(_fetch_from_local_file())
    
    # 2. Загружаем из удалённых URL
    for url in CFPROXY_DOMAINS_URLS:
        all_domains.extend(_fetch_from_url(url))
        
    # Дедупликация с сохранением порядка
    seen = set()
    unique_domains = []
    for d in all_domains:
        if d not in seen:
            seen.add(d)
            unique_domains.append(d)
            
    log.info("Multi-source discovery complete: %d unique domains gathered.", len(unique_domains))
    return unique_domains


def _is_valid_domain(domain: str) -> bool:
    if not domain or len(domain) > 253:
        return False
    if domain.startswith('.') or domain.endswith('.'):
        return False
    labels = domain.split('.')
    if len(labels) < 2:
        return False
    for label in labels:
        if not label or len(label) > 63:
            return False
        if label[0] == '-' or label[-1] == '-':
            return False
        if not all(ch.isalnum() or ch == '-' for ch in label):
            return False
    # TLD should contain letters and be at least 2 chars.
    tld = labels[-1]
    if len(tld) < 2 or not any(ch.isalpha() for ch in tld):
        return False
    return True


def _normalize_domain_pool(domains: List[str]) -> List[str]:
    seen = set()
    normalized: List[str] = []
    for domain in domains:
        item = domain.strip().lower()
        if not _is_valid_domain(item):
            continue
        if item in seen:
            continue
        seen.add(item)
        normalized.append(item)
    return normalized


def _check_single_domain(domain: str) -> tuple:
    """Check if domain is alive by TLS handshake with SNI. Returns (domain, latency_ms, alive)"""
    import ssl
    # The proxy connects to kws{dc}.{domain}, not the bare domain.
    test_host = f"kws2.{domain}"
    try:
        start = time.time()
        sock = _socket.create_connection((test_host, 443), timeout=3.0)
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        tls_sock = context.wrap_socket(sock, server_hostname=test_host)
        latency = (time.time() - start) * 1000
        tls_sock.close()
        return (domain, latency, True)
    except Exception as e:
        log.debug("Health-check failed for %s: %s", test_host, repr(e))
        return (domain, 0, False)


def healthcheck_domains_sync(domains: List[str]) -> List[str]:
    """
    Synchronously health-check domains by TCP ping to 443 port.
    Returns sorted list of alive domains by latency (fastest first).
    """
    if not domains:
        return []
    
    log.info("Health-checking %d CF proxy domains...", len(domains))
    
    # Check all domains in parallel using thread pool
    with ThreadPoolExecutor(max_workers=min(len(domains), 20)) as executor:
        results = list(executor.map(_check_single_domain, domains))
    
    # Filter alive domains and sort by latency
    alive = [(domain, latency) for domain, latency, is_alive in results if is_alive]
    alive.sort(key=lambda x: x[1])  # Sort by latency (fastest first)
    
    # Save latencies for Adaptive Router (Cold Start fallback)
    balancer.healthcheck_latencies = {domain: latency for domain, latency in alive}
    
    dead_count = len(domains) - len(alive)
    if alive:
        avg_latency = sum(lat for _, lat in alive) / len(alive)
        log.info(
            "Health-check complete: %d alive, %d dead. Avg latency: %.0fms. Fastest: %s (%.0fms)",
            len(alive), dead_count, avg_latency, alive[0][0], alive[0][1]
        )
    else:
        log.warning("Health-check: ALL %d domains are DEAD! Using original list as fallback", len(domains))
        return domains  # Fallback to original list if all dead
    
    return [domain for domain, _ in alive]

def refresh_cfproxy_domains() -> None:
    if proxy_config.cfproxy_user_domains:
        return

    fetched = _fetch_cfproxy_domain_list()
    pool = _normalize_domain_pool(fetched)
    if len(pool) >= _CFPROXY_MIN_VALID_DOMAINS:
        # === HEALTH-CHECK: Filter and sort by latency ===
        healthy_pool = healthcheck_domains_sync(pool)
        if len(healthy_pool) >= _CFPROXY_MIN_VALID_DOMAINS:
            balancer.update_domains_list(healthy_pool)
            log.info("CF proxy domain pool updated: %d total, %d healthy (sorted by latency)", len(pool), len(healthy_pool))
        else:
            log.warning("Health-check failed for %d/%d domains. Using unfiltered list as fallback", len(pool) - len(healthy_pool), len(pool))
            balancer.update_domains_list(pool)
            log.info("CF proxy domain pool updated: %d domains (unfiltered fallback)", len(pool))
        return

    if fetched:
        log.warning(
            "Ignoring fetched CF proxy domains due to low-quality payload "
            "(total=%d, valid=%d, required>=%d); keeping current domain pool",
            len(fetched), len(pool), _CFPROXY_MIN_VALID_DOMAINS,
        )
    else:
        log.warning(
            "CF proxy domain refresh failed or empty response; "
            "keeping current domain pool",
        )


_refresh_stop: threading.Event = threading.Event()


def start_cfproxy_domain_refresh() -> None:
    global _refresh_stop
    _refresh_stop.set()
    _refresh_stop = threading.Event()
    stop = _refresh_stop

    # Cleanup old metrics on startup (Rotation: >365 days)
    from .metrics import cleanup_old_metrics
    cleanup_old_metrics()

    balancer.update_domains_list(CFPROXY_DEFAULT_DOMAINS)

    def _loop():
        refresh_cfproxy_domains()
        while not stop.wait(timeout=3600):
            refresh_cfproxy_domains()

    threading.Thread(target=_loop, daemon=True, name='cfproxy-domains-refresh').start()


def parse_dc_ip_list(dc_ip_list: List[str]) -> Dict[int, str]:
    dc_redirects: Dict[int, str] = {}
    for entry in dc_ip_list:
        if ':' not in entry:
            raise ValueError(
                f"Invalid --dc-ip format {entry!r}, expected DC:IP")
        dc_s, ip_s = entry.split(':', 1)
        try:
            dc_n = int(dc_s)
            _socket.inet_aton(ip_s)
        except (ValueError, OSError):
            raise ValueError(f"Invalid --dc-ip {entry!r}")
        dc_redirects[dc_n] = ip_s
    return dc_redirects




