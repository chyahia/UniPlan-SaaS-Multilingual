# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
إغلاق نسخة الحاسوب تلقائياً عند إغلاق نافذتها
==============================================
طريقتان تكمل إحداهما الأخرى:
1. مراقبة نافذة البرنامج (Chrome أو Edge) التي فتحها المشغّل بملف تعريف مستقل:
   إذا أُغلقت ولم تتصل أي صفحة بعدها خلال SHORT_GRACE ثانية، يتوقف البرنامج.
   (المهلة تحتمل تحديث الصفحة.)
2. نبضة من كل صفحة كل 20 ثانية: إذا فُتح البرنامج في المتصفح الافتراضي (فلا نافذة نعرفها)،
   أو فُتحت نافذة أخرى بعد إغلاق الأولى، يتوقف البرنامج إذا انقطعت النبضات LONG_TIMEOUT ثانية.
   المهلة طويلة لأن المتصفحات تبطئ الصفحات المخفية إلى نبضة كل دقيقة تقريباً.

لا يتوقف البرنامج أبداً ما دام توليد يعمل في أي من البرامج الثلاثة، حتى ينتهي وتُحفظ نتيجته.
لا يعمل شيء من هذا إلا إذا فعّله المشغّل (enable)، فلا أثر له في السحابة ولا في الاختبارات.
"""
import os
import threading
import time

SHORT_GRACE = 15      # بعد إغلاق النافذة المراقبة
LONG_TIMEOUT = 240    # دون نافذة مراقبة: مدة انقطاع النبضات
HANDOFF = 5           # نافذة تُغلق قبل هذه المدة: سلّمت الرابط لمتصفح مفتوح، فلا نراقبها
CHECK_EVERY = 5
PING_EVERY_MS = 20000

_lock = threading.Lock()
_state = {'enabled': False}


def _reset(now=None):
    now = time.monotonic() if now is None else now
    _state.update({'started': now, 'last_ping': None, 'closed_at': None, 'long_mode': False})


def is_enabled():
    return _state.get('enabled', False)


def ping(now=None):
    with _lock:
        _state['last_ping'] = time.monotonic() if now is None else now


def generation_running():
    """أي توليد يعمل (التوقيت، الحراسة، الاستدراكي، الضغط، الدومينو)."""
    from app.memory_logger import store
    with store.lock:
        return any(v is True for v in store.status.values())


def _window():
    from app import browser_launcher
    return browser_launcher._browser_process, getattr(browser_launcher, '_browser_started', None)


def should_shutdown(now=None, window=None, busy=None):
    """القرار وحده (دون إيقاف)، ليُختبر بسهولة."""
    now = time.monotonic() if now is None else now
    busy = generation_running() if busy is None else busy
    proc, proc_started = _window() if window is None else window
    with _lock:
        if busy:
            return False
        if proc is not None and proc.poll() is None:
            return False                                   # النافذة مفتوحة
        last = _state['last_ping'] if _state['last_ping'] is not None else _state['started']
        if proc is not None and not _state['long_mode']:
            if _state['closed_at'] is None:
                _state['closed_at'] = now
                if proc_started is not None and now - proc_started < HANDOFF:
                    _state['long_mode'] = True             # لم تكن نافذة حقيقية
            if not _state['long_mode']:
                if _state['last_ping'] is not None and _state['last_ping'] > _state['closed_at']:
                    _state['long_mode'] = True             # صفحة أخرى ما زالت مفتوحة
                else:
                    return now - _state['closed_at'] >= SHORT_GRACE
        return now - last >= LONG_TIMEOUT


class _PidWatch:
    """نافذة فتحها مشغّل آخر (إعادة فتح البرنامج): نراقبها برقم عمليتها."""
    def __init__(self, pid):
        self.pid = int(pid)

    def poll(self):
        return None if _pid_alive(self.pid) else 0


def _pid_alive(pid):
    if os.name == 'nt':
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == 259                    # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def adopt_window(pid, now=None):
    """المشغّل الجديد فتح نافذة على هذا الخادم: نراقبها هي، فتعود مهلة الإغلاق القصيرة."""
    from app import browser_launcher
    now = time.monotonic() if now is None else now
    with _lock:
        browser_launcher._browser_process = _PidWatch(pid)
        browser_launcher._browser_started = now - HANDOFF   # تأكد المشغّل أنها نافذة حقيقية
        _state['closed_at'] = None
        _state['long_mode'] = False
        _state['last_ping'] = now


def _shutdown():
    from app.browser_launcher import close_app_window
    close_app_window()
    os._exit(0)


def _watch():
    while True:
        time.sleep(CHECK_EVERY)
        try:
            if should_shutdown():
                _shutdown()
        except Exception:
            pass


def enable():
    """يُستدعى من المشغّل فقط، قبل تشغيل الخادم."""
    if _state.get('enabled'):
        return
    _reset()
    _state['enabled'] = True
    threading.Thread(target=_watch, daemon=True).start()


def client_script():
    """نبضة الصفحة: طلب GET صغير كل 20 ثانية وعند عودة الصفحة إلى الواجهة."""
    return ('<script>(function(){function p(){try{fetch("/__alive",{cache:"no-store"}).catch(function(){});}catch(e){}}'
            'p();setInterval(p,' + str(PING_EVERY_MS) + ');'
            'document.addEventListener("visibilitychange",function(){if(!document.hidden)p();});})();</script>')
