import sqlite3
import time
import logging
import threading
from typing import Optional, Dict, Tuple
from pathlib import Path
from .internet_check import is_internet_available

log = logging.getLogger(__name__)

import sys

def _get_app_dir() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

# Путь к базе данных (строго рядом с .exe или в корне проекта)
DB_DIR = _get_app_dir() / ".data"
DB_PATH = DB_DIR / "metrics.db"

# Глобальная блокировка для потокобезопасности
_lock = threading.Lock()


def _get_connection() -> sqlite3.Connection:
    """Создаёт подключение к SQLite базе."""
    DB_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")  # Write-Ahead Logging для производительности
    conn.execute("PRAGMA synchronous=NORMAL")  # Баланс между скоростью и надёжностью
    return conn


def _init_db():
    """Инициализирует базу данных и создаёт таблицу, если её нет."""
    conn = _get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS connections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp REAL NOT NULL,
            domain TEXT NOT NULL,
            dc INTEGER NOT NULL,
            is_media INTEGER NOT NULL,
            latency_ms REAL,
            success INTEGER NOT NULL,
            bytes_up INTEGER DEFAULT 0,
            bytes_down INTEGER DEFAULT 0,
            duration_sec REAL DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_domain_dc ON connections(domain, dc, is_media)
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_timestamp ON connections(timestamp)
    """)
    conn.commit()
    conn.close()
    log.info("Metrics DB initialized at %s", DB_PATH)


# Инициализация при первом импорте модуля
_init_db()


def record_connection(
    domain: str,
    dc: int,
    is_media: bool,
    latency_ms: Optional[float],
    success: bool,
    bytes_up: int = 0,
    bytes_down: int = 0,
    duration_sec: float = 0.0
):
    # === ИНТЕРНЕТ-ФИЛЬТР ===
    # Если подключение упало (success=False), проверяем глобальный интернет
    if not success and not is_internet_available():
        log.debug("Ignoring failed metric for %s (DC%d) - no internet", domain, dc)
        return

    with _lock:
        try:
            conn = _get_connection()
            conn.execute("""
                INSERT INTO connections 
                (timestamp, domain, dc, is_media, latency_ms, success, bytes_up, bytes_down, duration_sec)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                time.time(),
                domain,
                dc,
                1 if is_media else 0,
                latency_ms,
                1 if success else 0,
                bytes_up,
                bytes_down,
                duration_sec
            ))
            conn.commit()
            conn.close()
        except Exception as e:
            log.warning("Failed to record connection metric: %s", e)


def get_domain_stats(domain: str, dc: int, is_media: bool) -> Optional[Dict]:
    """
    Возвращает агрегированную статистику по домену за последний год.
    
    Returns:
        Dict с полями:
        - success_rate: float (0..1)
        - avg_latency_ms: float
        - avg_throughput_bps: float (bytes per second)
        - total_connections: int
        Или None если данных нет.
    """
    with _lock:
        try:
            conn = _get_connection()
            cursor = conn.execute("""
                SELECT 
                    COUNT(*) as total,
                    SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) as successes,
                    AVG(latency_ms) as avg_latency,
                    SUM(bytes_down) as total_bytes_down,
                    SUM(duration_sec) as total_duration
                FROM connections
                WHERE domain = ? AND dc = ? AND is_media = ?
                  AND timestamp > ?
            """, (domain, dc, 1 if is_media else 0, time.time() - 365 * 24 * 3600))
            
            row = cursor.fetchone()
            conn.close()
            
            if not row or row[0] == 0:
                return None
            
            total, successes, avg_latency, total_bytes_down, total_duration = row
            
            # Вычисляем throughput (bytes per second)
            avg_throughput_bps = 0.0
            if total_duration and total_duration > 0:
                avg_throughput_bps = total_bytes_down / total_duration
            
            return {
                'success_rate': successes / total if total > 0 else 0.0,
                'avg_latency_ms': avg_latency if avg_latency else 0.0,
                'avg_throughput_bps': avg_throughput_bps,
                'total_connections': total
            }
        except Exception as e:
            log.warning("Failed to get domain stats: %s", e)
            return None


def cleanup_old_metrics():
    """Удаляет записи старше 365 дней."""
    with _lock:
        try:
            conn = _get_connection()
            cutoff = time.time() - 365 * 24 * 3600
            cursor = conn.execute("DELETE FROM connections WHERE timestamp < ?", (cutoff,))
            deleted = cursor.rowcount
            conn.commit()
            conn.close()
            if deleted > 0:
                log.info("Cleaned up %d old metrics (>365 days)", deleted)
        except Exception as e:
            log.warning("Failed to cleanup old metrics: %s", e)


def get_all_domain_stats(dc: int, is_media: bool) -> Dict[str, Dict]:
    """
    Возвращает статистику по всем доменам для указанного DC.
    
    Returns:
        Dict[domain, stats_dict]
    """
    with _lock:
        try:
            conn = _get_connection()
            cursor = conn.execute("""
                SELECT domain,
                       COUNT(*) as total,
                       SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) as successes,
                       AVG(latency_ms) as avg_latency,
                       SUM(bytes_down) as total_bytes_down,
                       SUM(duration_sec) as total_duration
                FROM connections
                WHERE dc = ? AND is_media = ?
                  AND timestamp > ?
                GROUP BY domain
            """, (dc, 1 if is_media else 0, time.time() - 365 * 24 * 3600))
            
            results = {}
            for row in cursor.fetchall():
                domain, total, successes, avg_latency, total_bytes_down, total_duration = row
                avg_throughput_bps = 0.0
                if total_duration and total_duration > 0:
                    avg_throughput_bps = total_bytes_down / total_duration
                
                results[domain] = {
                    'success_rate': successes / total if total > 0 else 0.0,
                    'avg_latency_ms': avg_latency if avg_latency else 0.0,
                    'avg_throughput_bps': avg_throughput_bps,
                    'total_connections': total
                }
            
            conn.close()
            return results
        except Exception as e:
            log.warning("Failed to get all domain stats: %s", e)
            return {}
