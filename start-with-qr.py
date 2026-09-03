import subprocess
import sys
import re
import os

try:
    import qrcode
except ImportError:
    print("❌ Библиотека qrcode не установлена! Выполни: pip install qrcode")
    input("Нажми Enter для выхода...")
    sys.exit(1)

# Определяем, как мы запущены (из исходников или как упакованный .exe)
if getattr(sys, 'frozen', False):
    # Запущено как упакованный PyInstaller .exe
    proxy_exe = sys.executable
    cmd = [proxy_exe, "--host", "0.0.0.0", "--secret", "a3f5c8d1e9b2047f6a1c8e3d5b7f9024", "--pool-size", "16", "--log-file", "proxy.log"]
else:
    # Запущено как Python скрипт из исходников
    proxy_exe = os.path.join(os.path.dirname(os.path.abspath(__file__)), "venv", "Scripts", "tg-ws-proxy.exe")
    if not os.path.exists(proxy_exe):
        proxy_exe = "tg-ws-proxy"
    cmd = [proxy_exe, "--host", "0.0.0.0", "--secret", "a3f5c8d1e9b2047f6a1c8e3d5b7f9024", "--pool-size", "16", "--log-file", "proxy.log", "-v"]

# Запускаем прокси и читаем его вывод построчно
proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, encoding='utf-8', errors='replace')

qr_printed = False
for line in proc.stdout:
    print(line, end="")
    # Ищем строку с ссылкой для подключения
    if "tg://proxy" in line and not qr_printed:
        match = re.search(r'(tg://proxy\?server=[^\s]+)', line)
        if match:
            url = match.group(1).strip()
            qr = qrcode.QRCode(box_size=1, border=2)
            qr.add_data(url)
            print("\n" + "="*55)
            print("📱 НАВЕДИ КАМЕРУ ТЕЛЕФОНА НА QR-КОД ДЛЯ ПОДКЛЮЧЕНИЯ:")
            print("="*55)
            qr.print_ascii(invert=True, out=sys.stdout)
            print("="*55 + "\n")
            qr_printed = True

proc.wait()
input("\nПрокси остановлен. Нажми Enter для выхода...")
