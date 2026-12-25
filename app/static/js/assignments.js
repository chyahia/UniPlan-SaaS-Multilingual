// ==========================================
// 🌐 محرك الترجمة المصغر لملفات الجافاسكريبت
// ==========================================
function _t(key) {
    // يتحقق مما إذا كان هناك قاموس ترجمة مرسل من واجهة HTML
    if (window.i18n_dict && window.i18n_dict[key]) {
        return window.i18n_dict[key];
    }
    return key; // يعود بالنص الأصلي إذا لم تتوفر الترجمة
}

let assig_teachers = [];
let assig_courses = [];
let selectedTeacherId = null;
let selectedCourseIds = new Set(); // نستخدم Set لمنع التكرار

// جلب البيانات من الخادم
let assig_wishes = {};   // رغبات الأساتذة: {teacher_id: {courses: [...], days: [...]}}
let assig_last_year_label = null;   // تسمية أرشيف السداسي نفسه من السنة الماضية (إن وُجد)

// العبء بوحدة الأعمال الموجهة (المحاضرة 1.5) والنصيب العادل = مجموع العبء ÷ عدد الأساتذة
function teacherLoad(teacherId) {
    return assig_courses.filter(c => c.teacher_id === teacherId).reduce((s, c) => s + (c.units || 1), 0);
}
function fairShare() {
    if (!assig_teachers.length) return 0;
    return assig_courses.reduce((s, c) => s + (c.units || 1), 0) / assig_teachers.length;
}
function fmtUnits(x) { return (Math.round(x * 10) / 10).toString(); }
function lastYearCourses(teacherName) { return assig_courses.filter(c => c.last_year_teacher === teacherName); }

function loadAssignmentsData() {
    // الرغبات (للزر 📝 بجانب كل أستاذ)؛ لا تمنع الصفحة إن تعذّر جلبها
    fetch('/api/admin/requests').then(r => r.ok ? r.json() : {requests: []}).then(d => {
        assig_wishes = {};
        (d.requests || []).forEach(r => { assig_wishes[r.teacher_id] = r; });
        if (assig_teachers.length) renderAssignments();
    }).catch(() => {});
    fetch('/api/assignments/data')
        .then(res => res.json())
        .then(data => {
            assig_teachers = data.teachers;
            assig_courses = data.courses;
            assig_last_year_label = data.last_year_label || null;
            // تصفير الاختيارات بعد كل تحديث
            selectedTeacherId = null;
            selectedCourseIds.clear();
            updateAssignButton();
            renderAssignments();
        });
}

// رسم القوائم بناءً على البحث والبيانات
function renderAssignments() {
    const teacherSearch = document.getElementById('search-teachers').value.toLowerCase();
    const courseSearch = document.getElementById('search-courses').value.toLowerCase();
    
    const teachersListEl = document.getElementById('assign-teachers-list');
    const coursesListEl = document.getElementById('assign-courses-list');
    
    teachersListEl.innerHTML = '';
    coursesListEl.innerHTML = '';

    // 1. رسم الأساتذة
    assig_teachers.forEach(teacher => {
        if(!teacher.name.toLowerCase().includes(teacherSearch)) return;
        
        // جلب المواد المسندة حالياً لهذا الأستاذ
        const teacherCourses = assig_courses.filter(c => c.teacher_id === teacher.id);
        const hasAssigned = teacherCourses.length > 0;
        
        const isSelected = teacher.id === selectedTeacherId;
        const classes = `list-item ${isSelected ? 'is-selected' : ''} ${hasAssigned ? 'is-assigned' : ''}`;
        
        const countText = hasAssigned ? ` <span style="color:#e67e22; font-size:12px;">(${teacherCourses.length})</span>` : '';
        // عدّاد العبء: أحمر إن نقص عن النصيب بأكثر من وحدة، وبرتقالي إن زاد بأكثر من وحدة، وإلا أخضر
        const load = teacherLoad(teacher.id), fair = fairShare();
        const loadColor = load < fair - 1 ? '#c0392b' : (load > fair + 1 ? '#d35400' : '#27ae60');
        const loadBadge = `<span title="${_t('العبء بوحدة الأعمال الموجهة (المحاضرة = 1.5) / النصيب العادل')}" style="margin-inline-start:6px; font-size:11px; font-weight:bold; color:${loadColor}; border:1px solid ${loadColor}; border-radius:10px; padding:0 6px;">${fmtUnits(load)} / ${fmtUnits(fair)}</span>`;
        const nWish = assig_wishes[teacher.id] ? (assig_wishes[teacher.id].courses || []).length : 0;
        const nLast = lastYearCourses(teacher.name).length;
        let html = `<div class="${classes}" id="t-item-${teacher.id}">
            <div>
                <span class="toggle-btn" onclick="toggleTeacherList(${teacher.id}, event)">▶</span>
                <strong onclick="selectTeacher(${teacher.id})" ondblclick="unassignTeacher(${teacher.id})">${teacher.name}${countText}</strong>
                ${loadBadge}
                ${nWish || nLast
                    ? `<button class="wish-btn" onclick="showTeacherWishes(${teacher.id}, event)" title="${_t('رغبات الأستاذ')}${nLast ? ' + ' + _t('ما درّسه السنة الماضية') : ''}" style="margin-inline-start:6px; border:1px solid #8e44ad; background:#f5eef8; color:#8e44ad; border-radius:4px; padding:0 6px; cursor:pointer; font-size:12px;">${nWish ? '📝 ' + nWish : '📚 ' + nLast}</button>`
                    : ''}
            </div>`;
            
        // إضافة القائمة المنسدلة المخفية (المثلث)
        if(hasAssigned) {
            // ✨ استخدام الخصائص المنطقية للاتجاهات
            html += `<ul class="teacher-courses-list" id="t-list-${teacher.id}" style="text-align: start; padding-inline-start: 20px;">
                        ${teacherCourses.map(c => `<li>${c.name} <span dir="auto">(${c.levels || ''})</span></li>`).join('')}
                     </ul>`;
        }
        html += `</div>`;
        teachersListEl.innerHTML += html;
    });

    // 2. رسم المواد
    assig_courses.forEach(course => {
        if(!course.name.toLowerCase().includes(courseSearch)) return;
        
        const isSelected = selectedCourseIds.has(course.id);
        const hasAssigned = course.teacher_id !== null;
        const classes = `list-item ${isSelected ? 'is-selected' : ''} ${hasAssigned ? 'is-assigned' : ''}`;
        
        // ✨ تغليف كلمة "بدون مستوى" بدالة الترجمة
        let html = `<div class="${classes}" onclick="selectCourse(${course.id})" ondblclick="unassignCourse(${course.id}, event)">
            <strong>${course.name}</strong> <small style="color:#7f8c8d;" dir="auto">(${course.levels || _t('بدون مستوى')})</small>`;
            
        if(hasAssigned && course.teacher_name) {
            html += `<span class="teacher-badge">${course.teacher_name}</span>`;
        }
        
        html += `</div>`;
        coursesListEl.innerHTML += html;
    });

    // استدعاء تحديث رادار المواد غير المسندة
    renderUnassignedCourses();
}

// تحديد الأستاذ
function selectTeacher(id) {
    selectedTeacherId = id;
    updateAssignButton();
    renderAssignments();
}

// تحديد أو إلغاء تحديد المادة للتخصيص
function selectCourse(id) {
    if(selectedCourseIds.has(id)) {
        selectedCourseIds.delete(id);
    } else {
        selectedCourseIds.add(id);
    }
    updateAssignButton();
    renderAssignments();
}

// فتح وإغلاق قائمة مواد الأستاذ (المثلث)
function toggleTeacherList(id, event) {
    event.stopPropagation();
    const list = document.getElementById(`t-list-${id}`);
    const btn = event.target;
    if(list) {
        if(list.style.display === 'block') {
            list.style.display = 'none';
            btn.innerText = '▶';
        } else {
            list.style.display = 'block';
            btn.innerText = '▼';
        }
    }
}

// تفعيل/تعطيل زر التخصيص
function updateAssignButton() {
    const isReady = (selectedTeacherId !== null && selectedCourseIds.size > 0);
    
    const topBtn = document.getElementById('main-assign-btn');
    if (topBtn) topBtn.disabled = !isReady;
    
    const midBtn = document.getElementById('middle-assign-btn');
    if (midBtn) midBtn.disabled = !isReady;
}

// إرسال طلب التخصيص (الإسناد)
function performAssignment() {
    if(selectedTeacherId === null || selectedCourseIds.size === 0) return;
    
    fetch('/api/assignments/assign', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
            teacher_id: selectedTeacherId,
            course_ids: Array.from(selectedCourseIds)
        })
    }).then(res => res.json()).then(data => {
        if(data.success) loadAssignmentsData();
    });
}

// إلغاء إسناد مادة (نقر مزدوج)
function unassignCourse(id, event) {
    event.stopPropagation(); 
    fetch(`/api/assignments/unassign_course/${id}`, { method: 'POST' })
    .then(res => res.json()).then(data => {
        if(data.success) loadAssignmentsData();
    });
}

// إلغاء إسناد كل مواد الأستاذ (نقر مزدوج)
function unassignTeacher(id) {
    // ✨ تغليف رسالة التأكيد بدالة الترجمة
    if(!confirm(_t('هل أنت متأكد من إلغاء إسناد جميع المواد لهذا الأستاذ؟'))) return;
    fetch(`/api/assignments/unassign_teacher/${id}`, { method: 'POST' })
    .then(res => res.json()).then(data => {
        if(data.success) loadAssignmentsData();
    });
}

// ==========================================
// 🔍 دالة رسم رادار المواد غير المسندة
// ==========================================
function renderUnassignedCourses() {
    const container = document.getElementById('unassigned-courses-container');
    if (!container) return;

    const unassigned = assig_courses.filter(c => c.teacher_id === null);

    if (unassigned.length === 0) {
        // ✨ تغليف رسالة النجاح بدالة الترجمة
        container.innerHTML = `
            <div style="width: 100%; text-align: center; padding: 20px; background: #e8f5e9; border: 1px dashed #27ae60; border-radius: 8px;">
                <h3 style="color: #27ae60; margin: 0;">🎉 ${_t('عمل ممتاز! جميع المواد مسندة لأساتذة.')}</h3>
            </div>`;
        return;
    }

    const groupedByLevel = {};

    unassigned.forEach(course => {
        // ✨ تغليف كلمة بدون مستوى هنا أيضاً
        const levelsStr = course.levels || _t('بدون مستوى');
        const levelsArray = levelsStr.split('،').map(l => l.trim());
        
        levelsArray.forEach(lvl => {
            if (!groupedByLevel[lvl]) {
                groupedByLevel[lvl] = [];
            }
            groupedByLevel[lvl].push(course);
        });
    });

    let html = '';
    for (const [level, courses] of Object.entries(groupedByLevel)) {
        html += `
        <div style="flex: 1; min-width: 260px; background: #fff; border: 1px solid #e0e0e0; border-radius: 6px; overflow: hidden; box-shadow: 0 2px 4px rgba(0,0,0,0.02);">
            <div style="background: #34495e; color: white; padding: 10px 15px; font-weight: bold; font-size: 14px; display: flex; justify-content: space-between; align-items: center;">
                <span>🎓 ${level}</span>
                <span style="background: #e74c3c; padding: 2px 8px; border-radius: 12px; font-size: 11px;">${courses.length} ${_t('مواد')}</span>
            </div>
            <ul style="list-style: none; padding: 0; margin: 0; max-height: 250px; overflow-y: auto;">
                ${courses.map(c => `
                    <li style="padding: 10px 15px; border-bottom: 1px solid #f1f2f6; font-size: 13px; color: #2c3e50; display: flex; justify-content: space-between; align-items: center; transition: 0.2s;" onmouseover="this.style.background='#fdf2e9'" onmouseout="this.style.background='transparent'">
                        <strong style="color: #d35400;">${c.name}</strong>
                        ${c.last_year_teacher ? `<small title="${_t('درّسها في السداسي نفسه من السنة الماضية')}" style="color:#7f8c8d; white-space:nowrap;">📚 ${_escW(c.last_year_teacher)}</small>` : ''}
                    </li>
                `).join('')}
            </ul>
        </div>
        `;
    }

    container.innerHTML = html;
}

// 📝 رغبات الأستاذ في المواد، مع حالة كل مادة وزر إسناد للمادة غير المسندة
function _escW(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

function showTeacherWishes(teacherId, event) {
    if (event) event.stopPropagation();
    const w = assig_wishes[teacherId] || {courses: [], days: []};
    const teacher = assig_teachers.find(t => t.id === teacherId);
    if (!teacher) return;
    let box = document.getElementById('wishes-modal');
    if (!box) {
        box = document.createElement('div');
        box.id = 'wishes-modal';
        box.style = 'position:fixed; inset:0; background:rgba(0,0,0,.45); z-index:9999; display:flex; align-items:center; justify-content:center;';
        box.addEventListener('click', e => { if (e.target === box) box.remove(); });
        document.body.appendChild(box);
    }
    const levelsOf = id => (assig_courses.find(c => c.id === id) || {}).levels || '';
    const rows = (w.courses || []).map(c => {
        let state = '', action = '';
        if (c.state === 'mine') state = `✅ ${_escW(_t('مسندة إليه'))}`;
        else if (c.state === 'taken') state = `🔒 ${_escW(_t('مسندة لـ {name}').replace('{name}', c.other || ''))}`;
        else if (c.state === 'deleted') state = `🗑️ ${_escW(_t('مادة محذوفة'))}`;
        else if (c.state === 'contested') state = `⚠️ ${_escW(_t('طلبها معه: {names}').replace('{names}', (c.others || []).join('، ')))}`;
        else state = `🟢 ${_escW(_t('حرّة: لم يطلبها غيره'))}`;
        if ((c.state === 'free' || c.state === 'contested') && c.id)
            action = `<button onclick="assignWish(${teacherId}, ${c.id})" style="background:#27ae60; color:#fff; border:none; border-radius:4px; padding:3px 10px; cursor:pointer;">${_escW(_t('إسناد'))}</button>`;
        return `<tr><td style="padding:6px;"><b>${_escW(c.name)}</b> <small dir="auto" style="color:#7f8c8d;">${c.id ? '(' + _escW(levelsOf(c.id)) + ')' : ''}</small></td>
                <td style="padding:6px; font-size:13px;">${state}</td><td style="padding:6px;">${action}</td></tr>`;
    }).join('');
    const days = (w.days || []).length ? (w.days || []).map(d => _escW(_t(d))).join('، ') : _escW(_t('لم يحدد أياماً'));
    // 📚 ما درّسه في السداسي نفسه من السنة الماضية (للاستئناس)، بحالته الآن
    const wantedBy = {};
    Object.values(assig_wishes).forEach(r => (r.courses || []).forEach(c => { if (c.id) (wantedBy[c.id] = wantedBy[c.id] || []).push(r.teacher_name); }));
    const lastRows = lastYearCourses(teacher.name).map(c => {
        let state, action = '';
        if (c.teacher_id === teacherId) state = `✅ ${_escW(_t('مسندة إليه'))}`;
        else if (c.teacher_id !== null) state = `🔒 ${_escW(_t('مسندة لـ {name}').replace('{name}', c.teacher_name || ''))}`;
        else {
            const others = (wantedBy[c.id] || []).filter(n => n !== teacher.name);
            state = others.length ? `⚠️ ${_escW(_t('طلبها: {names}').replace('{names}', others.join('، ')))}` : `🟢 ${_escW(_t('حرّة: لم يطلبها أحد'))}`;
            action = `<button onclick="assignWish(${teacherId}, ${c.id})" style="background:#27ae60; color:#fff; border:none; border-radius:4px; padding:3px 10px; cursor:pointer;">${_escW(_t('إسناد'))}</button>`;
        }
        return `<tr><td style="padding:6px;"><b>${_escW(c.name)}</b> <small dir="auto" style="color:#7f8c8d;">(${_escW(c.levels || '')})</small></td>
                <td style="padding:6px; font-size:13px;">${state}</td><td style="padding:6px;">${action}</td></tr>`;
    }).join('');
    const load = teacherLoad(teacherId), fair = fairShare();
    box.innerHTML = `<div style="background:#fff; border-radius:10px; padding:18px; max-width:720px; width:92%; max-height:85vh; overflow:auto; text-align:start; box-shadow:0 8px 30px rgba(0,0,0,.3);">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
            <h3 style="margin:0; color:#8e44ad;">📝 ${_escW(_t('رغبات الأستاذ'))}: ${_escW(teacher.name)}</h3>
            <button onclick="document.getElementById('wishes-modal').remove()" style="border:none; background:none; font-size:20px; cursor:pointer;">✖</button>
        </div>
        <p style="margin:0 0 10px; font-size:13px; color:#555;">⚖️ ${_escW(_t('العبء الحالي'))}: <b>${fmtUnits(load)}</b> / ${_escW(_t('النصيب العادل'))}: <b>${fmtUnits(fair)}</b> ${_escW(_t('(بوحدة الأعمال الموجهة، والمحاضرة 1.5)'))}</p>
        ${rows ? `<h4 style="margin:6px 0; color:#8e44ad;">📝 ${_escW(_t('رغباته'))}</h4><table style="width:100%; border-collapse:collapse;">${rows}</table>
        <p style="margin:8px 0 0; color:#555; font-size:13px;">📅 ${_escW(_t('الأيام المطلوبة:'))} ${days}</p>` : `<p style="color:#7f8c8d; font-size:13px;">${_escW(_t('لم يقدّم رغبات.'))}</p>`}
        ${lastRows ? `<h4 style="margin:14px 0 6px; color:#2c3e50;">📚 ${_escW(_t('درّسها في {label}').replace('{label}', assig_last_year_label || ''))}</h4><table style="width:100%; border-collapse:collapse;">${lastRows}</table>` : ''}
    </div>`;
}

function assignWish(teacherId, courseId) {
    fetch('/api/assignments/assign', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({teacher_id: teacherId, course_ids: [courseId]})
    }).then(r => r.json()).then(d => {
        if (!d.success) { alert(d.error || _t('حدث خطأ')); return; }
        // تحديث الحالات ثم إعادة فتح النافذة
        fetch('/api/admin/requests').then(r => r.json()).then(x => {
            assig_wishes = {};
            (x.requests || []).forEach(r => { assig_wishes[r.teacher_id] = r; });
            loadAssignmentsData();
            setTimeout(() => showTeacherWishes(teacherId), 300);
        });
    });
}
