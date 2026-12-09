# -*- mode: python ; coding: utf-8 -*-
# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
#
# ملف بناء نسخة الحاسوب (exe) — يعادل الأمر الذي كان يُكتب يدوياً:
#   pyinstaller --onedir --noconsole --icon=icon.ico --add-data "app/templates;app/templates" ...
# الاستعمال:  pyinstaller UniPlan.spec
# (أو شغّل build_exe.bat الذي يتحقق ويحمي البيانات قبل البناء)

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# ---- الملفات المرفقة (القوالب، الملفات الثابتة: الخط وBootstrap والصور، الترجمات) ----
datas = [
    ('app/templates', 'app/templates'),
    ('app/static', 'app/static'),
    ('translations', 'translations'),
]
datas += collect_data_files('babel')

# ---- الوحدات التي لا يكتشفها PyInstaller وحده ----
hiddenimports = collect_submodules('celery') + collect_submodules('kombu') + [
    'flask_babel',
    'kombu.transport.sqlalchemy',
    'kombu.transport.redis',
    'celery.fixups',
    'celery.fixups.django',
    'celery.backends.database',
    'celery.backends.redis',
    'celery.loaders.app',
    'celery.loaders.default',
    'celery.app.amqp',
    'celery.worker.components',
    'billiard.einfo',
    'celery.concurrency.solo',
    'celery.app.events',
    'celery.app.control',
    'celery.events.state',
    'celery.apps.worker',
    'celery.worker.strategy',
    'celery.worker.consumer',
    'celery.app.trace',
    'celery.app.log',
    'celery.app.registry',
    'celery.utils.log',
    'celery.utils.dispatch',
    'celery.worker.autoscale',
    'celery.worker.state',
]

a = Analysis(
    ['launcher.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pytest', 'tests'],   # الاختبارات لا تدخل في نسخة الحاسوب
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,          # --onedir
    name='launcher',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,                  # --noconsole
    icon='icon.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='launcher',                # الناتج: dist\launcher\launcher.exe (كما كان)
)
