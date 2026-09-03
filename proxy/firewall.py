import subprocess
import logging
import sys

log = logging.getLogger(__name__)

def ensure_firewall_rule(port: int, rule_name: str = "tg-ws-proxy"):
    """
    Пытается создать правило фаервола Windows для входящих TCP-подключений.
    Требует прав администратора при первом запуске.
    """
    if sys.platform != "win32":
        return
    
    try:
        # Проверяем, существует ли уже такое правило
        check_cmd = f'netsh advfirewall firewall show rule name="{rule_name}"'
        result = subprocess.run(check_cmd, shell=True, capture_output=True, text=True)
        
        if result.returncode == 0 and "Enabled:                              Yes" in result.stdout:
            log.debug("Firewall rule '%s' already exists and enabled", rule_name)
            return
        
        # Создаем правило
        add_cmd = (
            f'netsh advfirewall firewall add rule '
            f'name="{rule_name}" '
            f'dir=in action=allow protocol=TCP localport={port} '
            f'profile=any description="tg-ws-proxy: allow incoming connections"'
        )
        result = subprocess.run(add_cmd, shell=True, capture_output=True, text=True)
        
        if result.returncode == 0:
            log.info("✅ Firewall rule '%s' created for port %d", rule_name, port)
        else:
            log.warning(
                "⚠️ Failed to create firewall rule (need admin rights?): %s",
                result.stderr.strip() or result.stdout.strip()
            )
    except Exception as e:
        log.warning("⚠️ Firewall rule check failed: %s", e)
