# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
فتح البرنامج تلقائياً في نافذة متصفح خاصة به (وضع الحاسوب فقط)
================================================================
لماذا نافذة خاصة؟
المتصفحات تمنع الصفحة من إغلاق تبويب لم تفتحه هي بنفسها، لذلك لا ينجح
window.close() في التبويبات العادية. أما إذا فتح البرنامج بنفسه نافذة
Chrome أو Edge (بوضع التطبيق --app وبملف تعريف مستقل)، فإنه يستطيع إغلاقها
عند الضغط على «إيقاف النظام».

إذا لم يوجد Chrome ولا Edge، أو وُضع UNIPLAN_BROWSER=default في ملف .env،
يُفتح البرنامج في المتصفح الافتراضي كتبويب عادي (ولا يمكن إغلاقه آلياً).
"""
import os
import sys
import atexit
import shutil
import subprocess
import threading
import webbrowser

_browser_process = None
_browser_started = None   # لحظة فتح النافذة (لمراقبة إغلاقها في desktop_lifecycle)


def _candidate_browsers():
    """مسارات Chrome ثم Edge المعتادة على ويندوز، ثم ما هو موجود في PATH."""
    paths = []
    if sys.platform.startswith('win'):
        roots = [os.environ.get('PROGRAMFILES'), os.environ.get('PROGRAMFILES(X86)'), os.environ.get('LOCALAPPDATA')]
        for root in roots:
            if root:
                paths.append(os.path.join(root, 'Google', 'Chrome', 'Application', 'chrome.exe'))
        for root in roots:
            if root:
                paths.append(os.path.join(root, 'Microsoft', 'Edge', 'Application', 'msedge.exe'))
    for name in ('chrome', 'google-chrome', 'chromium', 'chromium-browser', 'msedge', 'microsoft-edge'):
        found = shutil.which(name)
        if found:
            paths.append(found)
    return [p for p in paths if p and os.path.exists(p)]


def open_app_window(url, profile_dir):
    """يفتح الرابط في نافذة خاصة بالبرنامج، أو في المتصفح الافتراضي عند التعذر."""
    global _browser_process, _browser_started

    if os.environ.get('UNIPLAN_BROWSER', '').lower() != 'default':
        for exe in _candidate_browsers():
            try:
                os.makedirs(profile_dir, exist_ok=True)
                flags = 0
                if sys.platform.startswith('win'):
                    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
                _browser_process = subprocess.Popen(
                    [exe,
                     '--app=' + url,
                     '--user-data-dir=' + profile_dir,   # ملف تعريف مستقل: نافذة مستقلة يمكن إغلاقها
                     '--no-first-run',
                     '--no-default-browser-check',
                     '--start-maximized'],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=flags)
                import time
                _browser_started = time.monotonic()
                return True
            except Exception:
                _browser_process = None
                continue

    # البديل: المتصفح الافتراضي (تبويب عادي)
    try:
        webbrowser.open_new(url)
    except Exception:
        pass
    return False


def open_app_window_later(url, profile_dir, delay=1.5):
    """ينتظر قليلاً حتى يقلع الخادم ثم يفتح النافذة."""
    t = threading.Timer(delay, open_app_window, args=(url, profile_dir))
    t.daemon = True
    t.start()


def close_app_window():
    """يغلق نافذة البرنامج إن كان البرنامج هو الذي فتحها."""
    global _browser_process
    proc = _browser_process
    _browser_process = None
    if proc is None or proc.poll() is not None:
        return
    try:
        if sys.platform.startswith('win'):
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        else:
            proc.terminate()
    except Exception:
        pass


# عند إيقاف البرنامج من VS Code (Ctrl+C) تُغلق النافذة أيضاً
atexit.register(close_app_window)
