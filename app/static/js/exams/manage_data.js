document.addEventListener('DOMContentLoaded', () => {
    // تحديث الجداول فور تحميل الصفحة
    refreshAllManageTables();
});

function refreshAllManageTables() {
    loadManageProfessors();
    loadManageHalls();
    loadManageLevels();
    loadManageSubjects();
}

// ==========================================
// 📥 دوال جلب ورسم البيانات في الجداول
// ==========================================
function loadManageProfessors() {
    fetch('/exams/api/get-professors').then(res => res.json()).then(data => {
        document.getElementById('title-manage-profs').innerText = `${_t('👨‍🏫 قائمة الأساتذة')} (${data.length})`;
        const tbody = document.getElementById('manage-professors-tbody');
        tbody.innerHTML = '';
        data.forEach(item => {
            tbody.innerHTML += `
                <tr>
                    <td>${escHtmlText(item.name)}</td>
                    <td style="text-align: center;">
                        <button class="btn-edit" onclick="editEntity('professor', ${item.id}, ${jsArg(item.name)})">${_t('تعديل')}</button>
                        <button class="btn-delete" onclick="deleteEntity('professor', ${item.id})">${_t('حذف')}</button>
                    </td>
                </tr>`;
        });
    });
}

function loadManageHalls() {
    fetch('/exams/api/get-halls').then(res => res.json()).then(data => {
        document.getElementById('title-manage-halls').innerText = `${_t('🏫 قائمة القاعات')} (${data.length})`;
        const tbody = document.getElementById('manage-halls-tbody');
        tbody.innerHTML = '';
        data.forEach(item => {
            tbody.innerHTML += `
                <tr>
                    <td>${escHtmlText(item.name)}</td>
                    <td><span style="background: #e9ecef; padding: 3px 8px; border-radius: 10px; font-size: 12px;">${_t(item.type)}</span></td>
                    <td style="text-align: center;">
                        <button class="btn-edit" onclick="editHall(${item.id}, ${jsArg(item.name)}, ${jsArg(item.type)})">${_t('تعديل')}</button>
                        <button class="btn-delete" onclick="deleteEntity('hall', ${item.id})">${_t('حذف')}</button>
                    </td>
                </tr>`;
        });
    });
}

function loadManageLevels() {
    fetch('/exams/api/get-levels').then(res => res.json()).then(data => {
        document.getElementById('title-manage-levels').innerText = `${_t('🏗️ قائمة المستويات الدراسية')} (${data.length})`;
        const tbody = document.getElementById('manage-levels-tbody');
        tbody.innerHTML = '';
        data.forEach(item => {
            tbody.innerHTML += `
                <tr>
                    <td>${escHtmlText(item.name)}</td>
                    <td style="text-align: center;">
                        <button class="btn-edit" onclick="editEntity('level', ${item.id}, ${jsArg(item.name)})">${_t('تعديل')}</button>
                        <button class="btn-delete" onclick="deleteEntity('level', ${item.id})">${_t('حذف')}</button>
                    </td>
                </tr>`;
        });
    });
}

// المستوى عنواناً بارزاً، وتحته مواده (المادة المشتركة بين مستويات تحت عنوان «م1 + م2» بعد المستويات المفردة)
function loadManageSubjects() {
    Promise.all([
        fetch('/exams/api/get-subjects').then(res => res.json()),
        fetch('/exams/api/get-levels').then(res => res.json())
    ]).then(([data, levels]) => {
        document.getElementById('title-manage-subjects').innerText = `${_t('📚 قائمة المواد')} (${data.length})`;
        const tbody = document.getElementById('manage-subjects-tbody');
        const esc = v => String(v ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
        const jsArg = v => esc(JSON.stringify(String(v ?? '')));   // نص آمن داخل onclick
        const order = new Map(levels.map((l, i) => [l.name, i]));

        const groups = new Map();
        data.forEach(item => {
            const key = item.level_name || '';
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(item);
        });
        const rank = key => {
            const parts = key.split(' + ');
            const first = order.has(parts[0]) ? order.get(parts[0]) : 1e6;
            return [parts.length > 1 ? 1 : 0, first];
        };
        const keys = [...groups.keys()].sort((a, b) => {
            const ra = rank(a), rb = rank(b);
            return ra[0] - rb[0] || ra[1] - rb[1] || a.localeCompare(b, 'ar');
        });

        tbody.innerHTML = keys.map(key => {
            const items = groups.get(key).sort((x, y) => x.name.localeCompare(y.name, 'ar'));
            return `
                <tr class="exam-level-group-row">
                    <td colspan="3">🎓 ${esc(key)} <span style="color:#7f8c8d; font-weight: normal; font-size: 13px;">(${items.length})</span></td>
                </tr>
                ${items.map(item => `
                <tr>
                    <td>${esc(item.name)}</td>
                    <td>${esc(item.level_name)}</td>
                    <td style="text-align: center;">
                        <button class="btn-edit" onclick="editEntity('subject', ${item.id}, ${jsArg(item.name)})">${_t('تعديل')}</button>
                        <button class="btn-delete" onclick="deleteEntity('subject', ${item.id})">${_t('حذف')}</button>
                    </td>
                </tr>`).join('')}`;
        }).join('');
    });
}

// ==========================================
// 🗑️ دالة الحذف الشاملة
// ==========================================
function deleteEntity(entityType, id) {
    if (!confirm(_t('هل أنت متأكد من حذف هذا العنصر؟ (قد يؤدي هذا لحذف البيانات المرتبطة به)'))) return;

    fetch(`/exams/api/delete-${entityType}/${id}`, { method: 'DELETE' })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            showNotification(_t('تم الحذف بنجاح'), 'success');
            // تحديث جداول المرحلة 2
            refreshAllManageTables();
            
            // 🔄 التزامن السحري: تحديث قوائم المعاينة في المرحلة 1 فوراً
            if(entityType === 'professor' && typeof refreshProfessorPreview === 'function') refreshProfessorPreview();
            if(entityType === 'hall' && typeof refreshHallPreview === 'function') refreshHallPreview();
            if(entityType === 'level' && typeof refreshLevelPreview === 'function') { refreshLevelPreview(); refreshSubjectPreview(); }
            if(entityType === 'subject' && typeof refreshSubjectPreview === 'function') refreshSubjectPreview();
        } else {
            showNotification(_t('فشل الحذف: ') + data.message, 'error');
        }
    }).catch(err => showNotification(_t('خطأ في الاتصال بالخادم'), 'error'));
}

// ==========================================
// ✏️ دوال التعديل
// ==========================================
function editEntity(entityType, id, oldName) {
    const newName = prompt(_t('أدخل الاسم الجديد:'), oldName);
    if (!newName || newName === oldName || newName.trim() === '') return;

    fetch(`/exams/api/edit-${entityType}/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: newName.trim() })
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            showNotification(_t('تم التعديل بنجاح'), 'success');
            refreshAllManageTables();
            
            // 🔄 تزامن مع المرحلة 1
            if(entityType === 'professor') refreshProfessorPreview();
            if(entityType === 'level') { refreshLevelPreview(); refreshSubjectPreview(); }
            if(entityType === 'subject') refreshSubjectPreview();
        } else {
            showNotification(data.message, 'error');
        }
    });
}

// القاعات لها دالة خاصة لأنها تحتوي على "النوع" بالإضافة للاسم
function editHall(id, oldName, oldType) {
    const newName = prompt(_t('أدخل الاسم الجديد للقاعة:'), oldName);
    if (!newName || newName.trim() === '') return;
    
    // يُقبل النوع بالعربية أو بلغة الواجهة، ويُحفظ دائماً بالعربية لأنه قيمة بيانات
    const typeMap = {};
    ['صغيرة', 'متوسطة', 'كبيرة'].forEach(t => {
        typeMap[t] = t;
        typeMap[String(_t(t)).trim().toLowerCase()] = t;
    });
    const typed = prompt(_t('أدخل نوع القاعة (صغيرة، متوسطة، كبيرة):'), _t(oldType));
    if (typed === null) return;
    const newType = typeMap[typed.trim()] || typeMap[typed.trim().toLowerCase()];
    if (!newType) {
        return alert(_t('نوع القاعة غير صالح! يجب أن يكون: صغيرة أو متوسطة أو كبيرة'));
    }

    if (newName === oldName && newType === oldType) return;

    fetch(`/exams/api/edit-hall/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: newName.trim(), type: newType })
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            showNotification(_t('تم تعديل القاعة بنجاح'), 'success');
            refreshAllManageTables();
            if(typeof refreshHallPreview === 'function') refreshHallPreview();
        } else {
            showNotification(data.message, 'error');
        }
    });
}

// ==========================================
// 🔄 دالة التحديث اليدوي مع التأثيرات البصرية
// ==========================================
function manualRefreshData(btnElement) {
    // 1. تغيير شكل الزر لإشعار المستخدم ببدء العملية
    const originalText = btnElement.innerHTML;
    btnElement.innerHTML = _t("⏳ جاري التحديث...");
    btnElement.disabled = true;
    btnElement.style.opacity = "0.7";
    
    // 2. استدعاء الدالة الأصلية لجلب البيانات ورسم الجداول
    refreshAllManageTables();
    
    // 3. تأخير شكلي (نصف ثانية) لتوضيح حدوث عملية اتصال، ثم إرجاع الزر لحالته وإظهار إشعار
    setTimeout(() => {
        btnElement.innerHTML = originalText;
        btnElement.disabled = false;
        btnElement.style.opacity = "1";
        
        if (typeof showNotification === 'function') {
            showNotification(_t('✅ تم تحديث الجداول وجلب أحدث البيانات!'), 'success');
        }
    }, 500);
}