# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""أوامر الصيانة لمن يدير خادم المنصة.

استعادة حساب المدير العام إذا نسي كلمة مروره (لا يوجد من يعيد تعيينها له من داخل المنصة):

    flask --app run reset-super-admin              (يسأل عن كلمة المرور الجديدة مرتين)
    flask --app run reset-super-admin --username admin2

أو على الحاسوب من مجلد المشروع:  python change_admin.py
"""
import click
from werkzeug.security import generate_password_hash


def reset_super_admin(username, password):
    """يضع كلمة مرور جديدة للمدير العام (ويغيّر اسمه إن أُعطي اسم)، أو ينشئه إن لم يوجد.

    يعيد اسم المستخدم النهائي. يرفع ValueError برسالة واضحة إن كانت كلمة المرور ضعيفة.
    """
    from app.database import db, User
    from app.security import password_error, MIN_ADMIN_PASSWORD, unlock_user_everywhere

    err = password_error(password, MIN_ADMIN_PASSWORD)
    if err:
        raise ValueError(err)

    admin = User.query.filter_by(role='super_admin').order_by(User.id).first()
    if username:
        clash = User.query.filter(User.username == username, User.role != 'super_admin').first()
        if clash:
            raise ValueError(f'username "{username}" belongs to another account')
    if admin is None:
        admin = User(username=username or 'admin', role='super_admin', tenant_id=None)
        db.session.add(admin)
    elif username:
        admin.username = username
    admin.password_hash = generate_password_hash(password)
    db.session.commit()
    unlock_user_everywhere(admin.username)
    return admin.username


def register_cli(app):
    @app.cli.command('reset-super-admin')
    @click.option('--username', default=None, help='New username (optional; keeps the current one).')
    @click.password_option('--password', help='New password (asked twice if omitted).')
    def reset_super_admin_command(username, password):
        """Reset the super administrator's password (server operator only)."""
        try:
            name = reset_super_admin(username, password)
        except ValueError as e:
            raise click.ClickException(str(e))
        click.echo(f'OK: super admin "{name}" can now log in with the new password.')
