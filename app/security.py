# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
وحدة الأمان المركزية للمنصة
==========================
تجمع في مكان واحد:
  1. المفتاح السري (SECRET_KEY) الدائم والآمن.
  2. إعدادات ملفات تعريف الارتباط (Cookies) للجلسات.
  3. الحماية من تزوير الطلبات (CSRF).
  4. الحارس المركزي للصلاحيات (من يحق له الوصول إلى أي مسار).
  5. الحد من محاولات الدخول الفاشلة (Brute force).
  6. الحد الأدنى لطول كلمات المرور.
"""
import os
import hmac
import time
import secrets
import threading

from flask import request, session, jsonify, redirect, url_for, current_app
from flask_babel import _

# ==========================================
# 1. المفتاح السري
# ==========================================
_MIN_SECRET_LEN = 32


def resolve_secret_key(data_dir):
    """
    يُستعمل المفتاح من متغير البيئة SECRET_KEY إذا كان طويلاً بما يكفي،
    وإلا يُولَّد مفتاح عشوائي قوي مرة واحدة ويُحفظ بجانب قاعدة البيانات
    ليبقى ثابتاً بين مرات التشغيل (حتى لا يُطرد المستخدمون عند كل إعادة تشغيل).
    """
    env_key = (os.environ.get('SECRET_KEY') or '').strip()
    if len(env_key) >= _MIN_SECRET_LEN:
        return env_key

    key_path = os.path.join(data_dir, 'secret_key')
    try:
        if os.path.exists(key_path):
            with open(key_path, 'r', encoding='utf-8') as f:
                saved = f.read().strip()
            if len(saved) >= _MIN_SECRET_LEN:
                return saved
        new_key = secrets.token_hex(32)
        with open(key_path, 'w', encoding='utf-8') as f:
            f.write(new_key)
        return new_key
    except OSError:
        # في أسوأ الأحوال (مجلد غير قابل للكتابة): مفتاح مؤقت قوي لهذه الجلسة فقط
        return secrets.token_hex(32)


# ==========================================
# 2. إعدادات الجلسة
# ==========================================
def configure_session_cookies(app):
    app.config['SESSION_COOKIE_HTTPONLY'] = True      # لا يقرأ JavaScript ملف الجلسة
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'     # لا يُرسل ملف الجلسة مع طلبات المواقع الأخرى
    if app.config.get('APP_MODE') == 'production':
        # في السحابة (HTTPS) لا يُرسل ملف الجلسة إلا عبر اتصال مشفر.
        # يمكن تعطيله مؤقتاً بوضع SESSION_COOKIE_SECURE=0 إذا كان الخادم بلا HTTPS.
        app.config['SESSION_COOKIE_SECURE'] = os.environ.get('SESSION_COOKIE_SECURE', '1') != '0'


# ==========================================
# 3. الحماية من تزوير الطلبات (CSRF)
# ==========================================
_UNSAFE_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}


def get_csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token


def _csrf_client_script(token):
    """
    سكربت صغير يُحقن تلقائياً في كل صفحة HTML:
    - يضيف الرمز إلى كل طلب fetch يغيّر البيانات (POST/PUT/DELETE...).
    - ويضيفه إلى أي نموذج (form) يُرسل بالطريقة التقليدية.
    بذلك لا نحتاج إلى تعديل عشرات ملفات JavaScript واحداً واحداً.
    """
    return (
        '<meta name="csrf-token" content="' + token + '">'
        '<script>(function(){'
        'var t="' + token + '";'
        'var of=window.fetch;'
        'function same(u){try{return new URL(u,location.href).origin===location.origin;}catch(e){return true;}}'
        'if(of){window.fetch=function(input,init){init=init||{};'
        'var isReq=(typeof Request!=="undefined")&&(input instanceof Request);'
        'var m=(init.method||(isReq?input.method:"GET")||"GET").toUpperCase();'
        'var url=isReq?input.url:String(input);'
        'if(["GET","HEAD","OPTIONS"].indexOf(m)<0&&same(url)){'
        'var h=new Headers(init.headers||(isReq?input.headers:undefined));'
        'h.set("X-CSRFToken",t);init.headers=h;}'
        'return of.call(this,input,init);};}'
        'document.addEventListener("submit",function(e){var f=e.target;'
        'if(f&&f.tagName==="FORM"&&(f.getAttribute("method")||"").toLowerCase()==="post"'
        '&&!f.querySelector("input[name=csrf_token]")){'
        'var i=document.createElement("input");i.type="hidden";i.name="csrf_token";i.value=t;f.appendChild(i);}},true);'
        '})();</script>'
    )


def _inject_csrf(response):
    if (response.mimetype != 'text/html' or response.direct_passthrough
            or response.is_streamed or response.status_code >= 300):
        return response
    try:
        html = response.get_data(as_text=True)
    except Exception:
        return response
    snippet = _csrf_client_script(get_csrf_token())
    from app import desktop_lifecycle
    if desktop_lifecycle.is_enabled():
        snippet += desktop_lifecycle.client_script()
    lower = html.lower()
    pos = lower.find('<head')
    if pos != -1:
        end = lower.find('>', pos)
        if end != -1:
            html = html[:end + 1] + snippet + html[end + 1:]
            response.set_data(html)
            return response
    response.set_data(snippet + html)
    return response


def _csrf_ok():
    expected = session.get('_csrf_token')
    if not expected:
        return False
    sent = request.headers.get('X-CSRFToken')
    if not sent:
        try:
            sent = request.form.get('csrf_token')
        except Exception:
            sent = None
    return bool(sent) and hmac.compare_digest(str(sent), str(expected))


# ==========================================
# 4. الحارس المركزي للصلاحيات
# ==========================================
_PUBLIC_PREFIXES = ('/static/', '/set_lang/')
_PUBLIC_PATHS = {'/login', '/setup', '/logout', '/favicon.ico', '/help', '/__uniplan__', '/__uniplan__/window', '/__alive'}

_TEACHER_ALLOWED = ('/teacher', '/api/teacher/')
_SUPER_ADMIN_ALLOWED = ('/super_admin', '/api/super_admin/', '/api/admin/credentials', '/shutdown')
_SUPER_ADMIN_ONLY = ('/super_admin', '/api/super_admin/')


def _starts(path, prefixes):
    """'/teacher' يطابق '/teacher' و'/teacher/...'، و'/api/teacher/' يطابق كل ما يبدأ به."""
    for p in prefixes:
        if p.endswith('/'):
            if path.startswith(p):
                return True
        elif path == p or path.startswith(p + '/'):
            return True
    return False


def _deny(status, message):
    wants_json = (request.path.startswith('/api/') or '/api/' in request.path
                  or request.method != 'GET' or request.is_json
                  or 'application/json' in (request.headers.get('Accept') or ''))
    if wants_json:
        return jsonify({"success": False, "error": message}), status
    if status == 401:
        return redirect(url_for('auth.login'))
    return redirect('/')


def _check_access():
    path = request.path

    if path in _PUBLIC_PATHS or path.startswith(_PUBLIC_PREFIXES):
        return None

    role = session.get('role')
    if not session.get('user_id') or not role:
        return _deny(401, _("انتهت الجلسة أو لم تسجل الدخول. يرجى تسجيل الدخول من جديد."))

    if path == '/':
        return None

    if role == 'teacher':
        if _starts(path, _TEACHER_ALLOWED):
            return None
        return _deny(403, _("غير مصرح"))

    if role == 'super_admin':
        if _starts(path, _SUPER_ADMIN_ALLOWED):
            return None
        return _deny(403, _("غير مصرح"))

    if role == 'tenant_admin':
        if _starts(path, _SUPER_ADMIN_ONLY):
            return _deny(403, _("غير مصرح"))

        from app.database import Tenant
        tenant = Tenant.query.get(session.get('tenant_id')) if session.get('tenant_id') else None
        if tenant is None or not tenant.is_active:
            session.clear()
            return _deny(401, _("هذا القسم غير موجود أو معطل. يرجى التواصل مع الإدارة المركزية."))

        # احترام تفعيل/تعطيل الأنظمة من لوحة المدير العام
        if _starts(path, ('/exams', '/resit_exams')) and not tenant.has_exams:
            return _deny(403, _("هذا النظام غير مفعل لقسمك حالياً. يرجى التواصل مع الإدارة المركزية لتفعيله."))
        if path == '/teaching' and not tenant.has_teaching:
            return _deny(403, _("هذا النظام غير مفعل لقسمك حالياً. يرجى التواصل مع الإدارة المركزية لتفعيله."))
        return None

    return _deny(403, _("غير مصرح"))


# ==========================================
# 5. الحد من محاولات الدخول الفاشلة
# ==========================================
_MAX_FAILURES = 5          # عدد المحاولات الخاطئة المسموح بها
_WINDOW_SECONDS = 10 * 60  # خلال عشر دقائق
_LOCK_SECONDS = 10 * 60    # ثم يُقفل الدخول عشر دقائق

_attempts = {}
_attempts_lock = threading.Lock()


def _attempt_key(username):
    return ((request.remote_addr or '?'), (username or '').strip().lower())


def login_wait_seconds(username):
    """يعيد عدد الثواني المتبقية إذا كان الدخول مقفلاً، أو 0."""
    now = time.time()
    with _attempts_lock:
        rec = _attempts.get(_attempt_key(username))
        if rec and rec.get('locked_until', 0) > now:
            return int(rec['locked_until'] - now) + 1
    return 0


def register_login_failure(username):
    now = time.time()
    key = _attempt_key(username)
    with _attempts_lock:
        rec = _attempts.get(key)
        if not rec or now - rec['first'] > _WINDOW_SECONDS:
            rec = {'first': now, 'count': 0, 'locked_until': 0}
        rec['count'] += 1
        if rec['count'] >= _MAX_FAILURES:
            rec['locked_until'] = now + _LOCK_SECONDS
            rec['count'] = 0
            rec['first'] = now
        _attempts[key] = rec
        # تنظيف السجلات القديمة حتى لا تكبر الذاكرة
        if len(_attempts) > 5000:
            for k in [k for k, v in _attempts.items()
                      if v.get('locked_until', 0) < now and now - v['first'] > _WINDOW_SECONDS]:
                _attempts.pop(k, None)


def reset_login_failures(username):
    with _attempts_lock:
        _attempts.pop(_attempt_key(username), None)


def unlock_user_everywhere(username):
    """فك قفل الدخول لاسم مستخدم من كل العناوين (حين يعيد المدير العام تعيين كلمة المرور)."""
    name = (username or '').strip().lower()
    with _attempts_lock:
        for k in [k for k in _attempts if k[1] == name]:
            _attempts.pop(k, None)


# ==========================================
# 6. كلمات المرور
# ==========================================
MIN_ADMIN_PASSWORD = 8     # المدير العام ورؤساء الأقسام
MIN_TEACHER_PASSWORD = 6   # حسابات الأساتذة


def password_error(password, min_len):
    if password is None or len(str(password)) < min_len:
        return _("كلمة المرور قصيرة جداً: يجب ألا تقل عن {n} أحرف.").format(n=min_len)
    return None


# ==========================================
# التفعيل
# ==========================================
def init_security(app):
    configure_session_cookies(app)

    if app.config.get('APP_MODE') == 'production':
        # خلف خادم وسيط (Proxy) في السحابة: لمعرفة عنوان IP الحقيقي للزائر
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @app.before_request
    def _security_gate():
        if request.method in _UNSAFE_METHODS and not _csrf_ok():
            return jsonify({"success": False,
                            "error": _("انتهت صلاحية الصفحة لأسباب أمنية. يرجى تحديث الصفحة (F5) ثم إعادة المحاولة.")}), 400
        return _check_access()

    @app.after_request
    def _security_headers(response):
        response = _inject_csrf(response)
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        response.headers.setdefault('Referrer-Policy', 'same-origin')
        return response

    app.jinja_env.globals['csrf_token'] = get_csrf_token
