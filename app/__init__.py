# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
from flask import Flask, render_template, jsonify, session, redirect, url_for, request, has_request_context
import os
import sys
from dotenv import load_dotenv
from app.database import db
from flask_migrate import Migrate
from flask_babel import Babel  # ✨ استيراد مكتبة الترجمة
from app.security import init_security, resolve_secret_key  # 🔒 وحدة الأمان المركزية

# استيراد المسارات
from app.routes.basic_data import basic_data_bp
from app.routes.manage_data import manage_data_bp
from app.routes.assignments import assignments_bp
from app.routes.structure import structure_bp
from app.routes.conditions import conditions_bp
from app.routes.generation import generation_bp
from app.routes.backup import backup_bp
from app.routes.export import export_bp
from app.routes.auth import auth_bp
from app.routes.teacher_portal import teacher_portal_bp
from app.routes.admin_requests import admin_requests_bp
from app.routes.super_admin_routes import super_admin_bp

def _stamp_new_database(app):
    """قاعدة جديدة أنشأها create_all كاملة: تُعلَّم بآخر مراجعة ترحيل حتى تعمل
    «flask db upgrade» عليها لاحقاً. (لا شيء يحدث إن كانت معلَّمة، أو لم يوجد مجلد migrations كما في نسخة exe.)"""
    import logging
    from sqlalchemy import inspect
    migrations_dir = os.path.join(os.path.dirname(app.root_path), 'migrations')
    if not os.path.isdir(migrations_dir):
        return
    try:
        if 'alembic_version' in inspect(db.engine).get_table_names():
            return
        from flask_migrate import stamp
        stamp(directory=migrations_dir)
    except Exception:  # لا يمنع التشغيل أبداً
        logging.getLogger(__name__).exception('Could not stamp the new database with the migration head')


def create_app():
    load_dotenv()
    app = Flask(__name__)
    
    # 1. الإعدادات الأساسية
    app.config['ENABLE_DOMINO_FEATURE'] = True
    app.config['ENABLE_SURGICAL_FEATURE'] = True
    
    if getattr(sys, 'frozen', False):
        app.config['APP_MODE'] = 'desktop'
    else:
        app.config['APP_MODE'] = os.environ.get('APP_MODE', 'production')

    # ==========================================
    # ✨ إعدادات اللغات والترجمة (Flask-Babel)
    # ==========================================
    app.config['BABEL_DEFAULT_LOCALE'] = 'ar'
    
    # التعديل هنا: تحديد المسار المطلق لمجلد الترجمات
    base_dir = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
    app.config['BABEL_TRANSLATION_DIRECTORIES'] = os.path.join(base_dir, 'translations')

    def get_locale():
        # نتحقق أولاً إذا كنا داخل طلب ويب (Request) لتجنب أخطاء المهام الخلفية
        if has_request_context():
            # 1. إذا كانت اللغة محفوظة في الجلسة مسبقاً
            if 'lang' in session:
                return session['lang']
            
            # 2. إذا كانت أول زيارة، نفرض العربية في الجلسة ونعيدها
            session['lang'] = 'ar'
            return 'ar'
        
        # اللغة الافتراضية إذا كان الكود يعمل في الخلفية (Threads/Celery)
        return 'ar'

    # تفعيل Babel وربطه بالتطبيق
    babel = Babel(app, locale_selector=get_locale)

    # ==========================================
    # الكود الذكي لتحديد مسار قاعدة البيانات 
    # ==========================================
    def get_db_path():
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
            
        if "Program Files" in base_dir or "ProgramFiles" in base_dir:
            appdata = os.environ.get('APPDATA')
            db_dir = os.path.join(appdata, 'UniPlanSaaS') 
            if not os.path.exists(db_dir):
                os.makedirs(db_dir)
            return os.path.join(db_dir, 'saas_database.db')
        else:
            instance_dir = os.path.join(base_dir, 'instance')
            if not os.path.exists(instance_dir):
                os.makedirs(instance_dir)
            return os.path.join(instance_dir, 'saas_database.db')
            
    db_path = get_db_path()
    app.config['DATA_DIR'] = os.path.dirname(db_path)  # مجلد البيانات (قاعدة البيانات، المفتاح السري، ملف تعريف نافذة المتصفح)

    # 📝 سجل الأخطاء في instance/logs، وحدّ لحجم الملفات المرفوعة (20 ميغابايت افتراضياً: MAX_UPLOAD_MB)
    from app.errors import setup_logging, register_error_handlers
    setup_logging(app)
    register_error_handlers(app)
    try:
        app.config['MAX_CONTENT_LENGTH'] = int(os.environ.get('MAX_UPLOAD_MB', '20')) * 1024 * 1024
    except ValueError:
        app.config['MAX_CONTENT_LENGTH'] = 20 * 1024 * 1024

    # 🔒 المفتاح السري: من متغير البيئة إن كان قوياً، وإلا مفتاح عشوائي دائم يُحفظ بجانب قاعدة البيانات
    app.config['SECRET_KEY'] = resolve_secret_key(os.path.dirname(db_path))

    # قاعدة البيانات: SQLite محلياً، أو PostgreSQL في السحابة عبر DATABASE_URL
    database_url = os.environ.get('DATABASE_URL', f'sqlite:///{db_path}')
    if database_url.startswith('postgres://'):
        # بعض المنصات السحابية تعطي الصيغة القديمة التي لم يعد SQLAlchemy يقبلها
        database_url = database_url.replace('postgres://', 'postgresql://', 1)
    app.config['SQLALCHEMY_DATABASE_URI'] = database_url
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    if not database_url.startswith('sqlite'):
        # إعادة فتح الاتصالات المنقطعة تلقائياً في قواعد البيانات السحابية
        app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'pool_pre_ping': True, 'pool_recycle': 280}

    # 🔒 تفعيل الحماية: الجلسات، CSRF، حارس الصلاحيات، ترويسات الأمان
    init_security(app)

    # أوامر الصيانة (استعادة حساب المدير العام): flask --app run reset-super-admin
    from app.cli import register_cli
    register_cli(app)

    # 💾 نسخة احتياطية تلقائية من قاعدة البيانات عند كل تشغيل (إن تغيّرت منذ آخر نسخة)
    from app.db_backup import backup_on_startup
    backup_on_startup(app)

    db.init_app(app)
    migrate = Migrate(app, db, render_as_batch=True)

    with app.app_context():
        db.create_all()
        _stamp_new_database(app)

    # ==========================================
    # مسار جديد لتغيير لغة النظام ديناميكياً
    # ==========================================
    @app.route('/set_lang/<lang>')
    def set_lang(lang):
        # نقبل فقط اللغات المدعومة
        if lang in ['ar', 'en', 'fr']:
            session['lang'] = lang
        # نعود بالمستخدم إلى الصفحة التي كان فيها (أو الرئيسية)
        return redirect(request.referrer or url_for('portal'))

    # ==========================================
    # الروابط الأساسية للمنصة
    # ==========================================

    @app.route('/')
    def portal():
        if 'user_id' not in session:
            return redirect(url_for('auth.login')) 
            
        if session.get('role') == 'teacher':
            return redirect(url_for('teacher_portal.teacher_dashboard'))
            
        if session.get('role') == 'super_admin':
            return redirect(url_for('super_admin_api.super_admin')) # تم التصحيح هنا لربط مسار super admin الأصلي

        from app.database import Tenant
        current_tenant = Tenant.query.get(session.get('tenant_id'))
        
        return render_template('hod_portal.html', tenant=current_tenant, view='main')

    @app.route('/invigilation')
    def invigilation_portal():
        # بطاقة «حراسة الامتحانات» في البوابة تقود إلى هنا: الاختيار بين السداسية والاستدراكية
        if 'user_id' not in session:
            return redirect(url_for('auth.login'))
        if session.get('role') != 'tenant_admin':
            return redirect('/')
        from app.database import Tenant
        current_tenant = Tenant.query.get(session.get('tenant_id'))
        if not current_tenant or not current_tenant.has_exams:
            return redirect('/')
        return render_template('hod_portal.html', tenant=current_tenant, view='invigilation')
        
    @app.route('/teaching')
    def teaching_index():
        if 'user_id' not in session or session.get('role') in ['teacher', 'super_admin']:
            return redirect(url_for('portal'))
            
        return render_template('index.html')

    @app.route('/super_admin')
    def super_admin():
        if session.get('role') != 'super_admin':
            return redirect(url_for('auth.login'))
        return render_template('super_admin.html')    

    @app.route('/help')
    def help_guide():
        # دليل الاستخدام: صفحة عامة لا تحوي بيانات، بلغة الواجهة إن توفرت ترجمته
        lang = get_locale()
        name = f'help/guide_{lang}.html'
        if lang == 'ar' or not os.path.exists(os.path.join(app.root_path, 'templates', name)):
            name = 'help/guide_ar.html'
        return render_template(name)

    # ==========================================
    # تسجيل المسارات (Blueprints)
    # ==========================================
    app.register_blueprint(basic_data_bp)
    app.register_blueprint(manage_data_bp)
    app.register_blueprint(assignments_bp)
    app.register_blueprint(structure_bp)
    app.register_blueprint(conditions_bp)
    app.register_blueprint(generation_bp)
    app.register_blueprint(backup_bp)
    app.register_blueprint(export_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(teacher_portal_bp)
    app.register_blueprint(admin_requests_bp)
    app.register_blueprint(super_admin_bp)

    # مسارات برنامج الامتحانات السداسية
    from .routes.exams_routes.exams_basic_data import exams_basic_data_bp
    app.register_blueprint(exams_basic_data_bp)

    from .routes.exams_routes.exams_manage_data import exams_manage_data_bp
    app.register_blueprint(exams_manage_data_bp)

    from .routes.exams_routes.exams_assignments import exams_assignments_bp
    app.register_blueprint(exams_assignments_bp)

    from .routes.exams_routes.exams_times import exams_times_bp
    app.register_blueprint(exams_times_bp)

    from .routes.exams_routes.exams_conditions import exams_conditions_bp
    app.register_blueprint(exams_conditions_bp)

    from .routes.exams_routes.exams_generation import exams_generation_bp
    app.register_blueprint(exams_generation_bp)

    from .routes.exams_routes.exams_backup import exams_backup_bp
    app.register_blueprint(exams_backup_bp)

    from .routes.exams_routes.exams_export import exams_export_bp
    app.register_blueprint(exams_export_bp)

    # مسارات برنامج الامتحانات الاستدراكية
    from .routes.resit_exams_routes import resit_exams_bp
    app.register_blueprint(resit_exams_bp)

    # السنة الجامعية والسداسي والأرشيف (للبرامج الثلاثة)
    from .routes.terms_routes import terms_bp, current_term_label
    app.register_blueprint(terms_bp)
    app.jinja_env.globals['current_term_label'] = current_term_label

    # ==========================================
    # مسار الإغلاق الآمن للنظام 
    # ==========================================
    @app.route('/__uniplan__')
    def uniplan_ping():
        # يتعرّف به المشغّل على نسخة تعمل مسبقاً (فيفتح نافذتها بدل تشغيل نسخة ثانية).
        # وسؤاله يعني أن المستخدم يعيد فتح البرنامج: نعدّه نبضة حتى لا يتوقف الخادم في هذه اللحظة
        from app import desktop_lifecycle
        desktop_lifecycle.ping()
        return app.response_class('UniPlan', mimetype='text/plain')

    @app.route('/__uniplan__/window')
    def uniplan_adopt_window():
        # المشغّل الجديد يبلّغ برقم النافذة التي فتحها، فيراقبها الخادم كما يراقب نافذته الأولى
        from app import desktop_lifecycle
        if not desktop_lifecycle.is_enabled() or request.remote_addr not in ('127.0.0.1', '::1'):
            return ('', 404)
        try:
            desktop_lifecycle.adopt_window(int(request.args.get('pid', '')))
        except (TypeError, ValueError):
            return ('', 400)
        return ('', 204)

    @app.route('/__alive')
    def page_alive():
        # نبضة الصفحات المفتوحة: ما دامت تصل لا يُغلق البرنامج نفسه (نسخة الحاسوب)
        from app import desktop_lifecycle
        desktop_lifecycle.ping()
        return ('', 204)

    @app.route('/shutdown', methods=['POST'])
    def shutdown():
        import os
        import subprocess
        import threading
        
        # 🔒 لا يُسمح بإيقاف الخادم إلا لرئيس قسم أو للمدير العام
        if session.get('role') not in ['tenant_admin', 'super_admin']:
            return jsonify({"success": False, "error": "غير مصرح"}), 403

        if app.config.get('APP_MODE') == 'desktop':
            # توليد يعمل: الإيقاف يقطعه وتضيع نتيجته، فنطلب تأكيداً صريحاً أولاً
            from app import desktop_lifecycle
            from flask_babel import gettext as _
            if desktop_lifecycle.generation_running() and not (request.get_json(silent=True) or {}).get('force'):
                return jsonify({"success": False, "busy": True,
                                "error": _("يوجد توليد قيد التشغيل، وإيقاف البرنامج الآن يقطعه وتضيع نتيجته. هل تريد الإيقاف رغم ذلك؟")})

            def terminate_all_processes():
                # إغلاق نافذة المتصفح التي فتحها البرنامج (إن وُجدت) ثم إيقاف الخادم
                from app.browser_launcher import close_app_window
                close_app_window()
                subprocess.run(['taskkill', '/F', '/IM', 'celery.exe'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)

            threading.Timer(1.0, terminate_all_processes).start()
            return jsonify({"success": True})
        
        return jsonify({"success": False, "error": "ميزة الإغلاق معطلة في النسخة السحابية الحية."}), 403

    return app