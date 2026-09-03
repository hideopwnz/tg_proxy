import time
import threading
import logging
import urllib.request

log = logging.getLogger(__name__)

_internet_available = True
_last_check_time = 0.0
_check_lock = threading.Lock()

CHECK_URL = "https://ya.ru"
CHECK_TIMEOUT = 2.5  # Ждем ответ от Яндекса максимум 2.5 сек
CHECK_INTERVAL = 5.0 # Кэшируем результат на 5 секунд (для синхронных вызовов)
BG_CHECK_INTERVAL = 30.0 # Фоновая проверка каждые 30 секунд

def _do_check() -> bool:
    """Сама функция проверки Яндекса."""
    try:
        req = urllib.request.Request(
            CHECK_URL, 
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        )
        with urllib.request.urlopen(req, timeout=CHECK_TIMEOUT) as response:
            if response.status == 200:
                return True
    except Exception:
        return False
    return False

def _background_monitor():
    """Фоновый поток, который следит за интернетом."""
    global _internet_available, _last_check_time
    
    # Ждем 10 секунд после старта, чтобы не мешать инициализации прокси
    time.sleep(10)
    log.info("[InternetCheck] Background monitor started")
    
    while True:
        time.sleep(BG_CHECK_INTERVAL)
        
        was_available = _internet_available
        is_up = _do_check()
        
        with _check_lock:
            _internet_available = is_up
            _last_check_time = time.monotonic()
            
        if was_available and not is_up:
            log.warning("[InternetCheck] 🌐 ❌ Internet connection LOST")
        elif not was_available and is_up:
            log.info("[InternetCheck] 🌐 ✅ Internet connection RESTORED")

# Запускаем фоновый поток при импорте модуля
_thread = threading.Thread(target=_background_monitor, daemon=True, name="internet-monitor")
_thread.start()


def is_internet_available() -> bool:
    """
    Возвращает актуальный статус интернета.
    Если кэш устарел (прошло больше CHECK_INTERVAL), делает быструю проверку.
    """
    global _internet_available, _last_check_time
    
    now = time.monotonic()
    with _check_lock:
        if now - _last_check_time < CHECK_INTERVAL:
            return _internet_available
        _last_check_time = now

    # Если кэш протух, делаем синхронную проверку (на случай частых вызовов)
    is_up = _do_check()
    with _check_lock:
        _internet_available = is_up
        
    return is_up