import os
import sys
import subprocess
import ctypes

def is_admin():
    """Проверяет, запущен ли процесс с правами администратора."""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False

def ensure_firewall_rule():
    """Проверяет и создаёт правило фаервола при необходимости."""
    rule_name = "tg-ws-proxy"
    port = 1443
    
    # 1. Проверяем, существует ли уже правило
    check = subprocess.run(
        f'netsh advfirewall firewall show rule name="{rule_name}"',
        shell=True, capture_output=True, text=True
    )
    
    if check.returncode == 0 and "Enabled:                              Yes" in check.stdout:
        return True  # Правило уже есть
    
    # 2. Правила нет. Нужны права админа?
    if not is_admin():
        # Перезапускаем себя от имени администратора
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, " ".join(sys.argv), None, 1
        )
        sys.exit(0)  # Закрываем текущий процесс без прав
    
    # 3. У нас есть права админа — создаём правило
    add_cmd = (
        f'netsh advfirewall firewall add rule '
        f'name="{rule_name}" dir=in action=allow protocol=TCP localport={port} '
        f'profile=any description="tg-ws-proxy: allow incoming connections"'
    )
    result = subprocess.run(add_cmd, shell=True, capture_output=True)
    return result.returncode == 0

def main():
    # Определяем папку, где лежит сам лаунчер
    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))
    
    proxy_exe = os.path.join(base_dir, "TgWsProxy.exe")
    
    if not os.path.exists(proxy_exe):
        ctypes.windll.user32.MessageBoxW(
            0, f"TgWsProxy.exe not found in:\n{base_dir}", "Launcher Error", 0x10
        )
        sys.exit(1)
    
    # Обеспечиваем наличие правила фаервола
    ensure_firewall_rule()
    
    # Запускаем основной прокси
    subprocess.Popen([proxy_exe], cwd=base_dir)

if __name__ == "__main__":
    main()
