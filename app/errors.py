# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
سجل الأخطاء ورسائلها
===================
- كل خطأ تقني يُسجَّل كاملاً (مع تتبّعه) في instance/logs/uniplan.log مع رمز مرجعي قصير.
- على الحاسوب: يرى المستخدم نص الخطأ التقني كما كان (صاحب البرنامج يحتاجه لمعرفة السبب).
- في السحابة: يرى المستخدم رسالة عامة مع الرمز المرجعي، وتبقى التفاصيل في السجل وحده.
"""
import os
import logging
import secrets
import traceback
from logging.handlers import RotatingFileHandler

from flask import current_app, has_app_context, jsonify, request

logger = logging.getLogger('uniplan')


def setup_logging(app):
    """ملف سجل دوّار (1 ميغابايت × 5 ملفات) في مجلد البيانات."""
    try:
        folder = os.path.join(app.config.get('DATA_DIR') or app.instance_path, 'logs')
        os.makedirs(folder, exist_ok=True)
        path = os.path.abspath(os.path.join(folder, 'uniplan.log'))
        for lg in (logger, app.logger):
            if not any(getattr(h, 'baseFilename', None) == path for h in lg.handlers):
                handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=5, encoding='utf-8')
                handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
                handler.setLevel(logging.INFO)
                lg.addHandler(handler)
            lg.setLevel(logging.INFO)
    except OSError:
        pass  # السجل لا يجوز أن يمنع البرنامج من العمل


def public_error(e):
    """
    تُستدعى داخل كتلة except: تسجّل الخطأ كاملاً وتعيد النص الذي يُعرض للمستخدم.
    """
    ref = secrets.token_hex(3).upper()
    logger.error('[%s] %s\n%s', ref, e, traceback.format_exc())
    mode = current_app.config.get('APP_MODE') if has_app_context() else 'desktop'
    if mode == 'production':
        from flask_babel import _
        return _("حدث خطأ داخلي. الرمز المرجعي: {ref}").format(ref=ref)
    return str(e)


def register_error_handlers(app):
    """رسالة واضحة عند تجاوز حجم الملف المسموح به."""
    @app.errorhandler(413)
    def too_large(_e):
        from flask_babel import _
        limit = (app.config.get('MAX_CONTENT_LENGTH') or 0) // (1024 * 1024)
        message = _("الملف كبير جداً: الحد الأقصى للرفع {n} ميغابايت.").format(n=limit)
        wants_json = request.path.startswith('/api/') or '/api/' in request.path or request.is_json or \
            'application/json' in (request.headers.get('Accept') or '')
        if wants_json or request.method == 'POST':
            return jsonify({"success": False, "error": message}), 413
        return message, 413
