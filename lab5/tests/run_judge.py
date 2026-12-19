"""驱动离线公开评测器（lab5.py --port 8080），在 P5 提示时自动重启本机服务以验证同卷重建。"""
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
LAB5 = os.path.dirname(BASE)
CODE = os.path.join(LAB5, 'code')
DATA = os.path.join(LAB5, '_selftest', 'data')
PKG = r'C:\Users\marcus\AppData\Local\Temp\opencode\lab5_pkg'
PY = 'py'
PY_VER = '-3.12'


def start_server(env):
    p = subprocess.Popen([PY, PY_VER, '-m', 'app.main'], cwd=CODE, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8080/v1/ready', timeout=1) as r:
                if r.status == 200:
                    return p
        except Exception:
            time.sleep(0.1)
    raise SystemExit('server did not start')


def main():
    if os.path.isdir(DATA):
        shutil.rmtree(DATA)
    os.makedirs(DATA, exist_ok=True)
    token = secrets.token_urlsafe(32)
    env = dict(os.environ, COURSE_BOOTSTRAP_TOKEN=token, LAB5_DATA_DIR=DATA,
               PORT='8080', PYTHONIOENCODING='utf-8')
    server = start_server(env)
    log = []
    judge = subprocess.Popen([PY, PY_VER, 'lab5.py', '--port', '8080', '--report',
                              os.path.join(DATA, '..', 'report.html'), '--json',
                              os.path.join(DATA, '..', 'report.json')],
                             cwd=PKG, env=env, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def reader():
        for line in iter(judge.stdout.readline, b''):
            text = line.decode('utf-8', 'replace')
            log.append(text)
            sys.stdout.write(text)
            sys.stdout.flush()

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    restarted = False
    while judge.poll() is None:
        time.sleep(0.5)
        joined = ''.join(log)
        if not restarted and '准备 P5' in joined:
            # 等待提示出现后重建服务（同数据目录、同令牌、同端口）
            time.sleep(1.5)
            server.terminate()
            server.wait(timeout=10)
            server = start_server(env)
            judge.stdin.write(b'YES\n')
            judge.stdin.flush()
            restarted = True
            print('[driver] restarted server, sent YES', flush=True)
    t.join(timeout=5)
    server.terminate()
    try:
        server.wait(timeout=10)
    except Exception:
        server.kill()
    print('[driver] judge exit code', judge.returncode, 'restarted', restarted)
    return judge.returncode


if __name__ == '__main__':
    sys.exit(main())
