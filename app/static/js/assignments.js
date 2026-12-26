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

let assig_load_targets = {};   // النصيب الخاص لبعض الأساتذة: {teacher_id: وحدات}
let assig_sort_by_load = false; // ترتيب الأساتذة من الأقل عبئاً بالنسبة إلى نصيبه

// العبء بوحدة الأعمال الموجهة (المحاضرة 1.5)
function teacherLoad(teacherId) {
    return assig_courses.filter(c => c.teacher_id === teacherId).reduce((s, c) => s + (c.units || 1), 0);
}
function hasCustomShare(teacherId) { return assig_load_targets[String(teacherId)] !== undefined; }
// النصيب العادل لمن لا نصيب خاصاً له = (مجموع العبء − الأنصبة الخاصة) ÷ عدد البقية
function fairShare() {
    if (!assig_teachers.length) return 0;
    const total = assig_courses.reduce((s, c) => s + (c.units || 1), 0);
    let custom = 0, k = 0;
    assig_teachers.forEach(t => { if (hasCustomShare(t.id)) { custom += assig_load_targets[String(t.id)]; k++; } });
    const rest = assig_teachers.length - k;
    return rest ? Math.max(0, total - custom) / rest : 0;
}
function teacherShare(teacherId) {
    return hasCustomShare(teacherId) ? assig_load_targets[String(teacherId)] : fairShare();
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
            assig_load_targets = data.load_targets || {};
            updateAssignTools();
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

    // 1. رسم الأساتذة (بترتيبهم، أو من الأقل عبئاً بالنسبة إلى نصيبه)
    let teacherOrder = assig_teachers;
    if (assig_sort_by_load) {
        teacherOrder = assig_teachers.slice().sort((a, b) =>
            (teacherLoad(a.id) - teacherShare(a.id)) - (teacherLoad(b.id) - teacherShare(b.id)) || a.name.localeCompare(b.name));
    }
    teacherOrder.forEach(teacher => {
        if(!teacher.name.toLowerCase().includes(teacherSearch)) return;
        
        // جلب المواد المسندة حالياً لهذا الأستاذ
        const teacherCourses = assig_courses.filter(c => c.teacher_id === teacher.id);
        const hasAssigned = teacherCourses.length > 0;
        
        const isSelected = teacher.id === selectedTeacherId;
        const classes = `list-item ${isSelected ? 'is-selected' : ''} ${hasAssigned ? 'is-assigned' : ''}`;
        
        const countText = hasAssigned ? ` <span style="color:#e67e22; font-size:12px;">(${teacherCourses.length})</span>` : '';
        // عدّاد العبء: أحمر إن نقص عن النصيب بأكثر من وحدة، وبرتقالي إن زاد بأكثر من وحدة، وإلا أخضر
        const load = teacherLoad(teacher.id), fair = teacherShare(teacher.id), custom = hasCustomShare(teacher.id);
        const loadColor = load < fair - 1 ? '#c0392b' : (load > fair + 1 ? '#d35400' : '#27ae60');
        const loadTitle = _t('العبء بوحدة الأعمال الموجهة (المحاضرة = 1.5) / النصيب العادل') + (custom ? ' — ' + _t('نصيب خاص') : '');
        const loadBadge = `<span title="${loadTitle}" style="margin-inline-start:6px; font-size:11px; font-weight:bold; color:${loadColor}; border:1px ${custom ? 'dashed' : 'solid'} ${loadColor}; border-radius:10px; padding:0 6px;">${fmtUnits(load)} / ${fmtUnits(fair)}${custom ? ' *' : ''}</span>`;
        const nWish = assig_wishes[teacher.id] ? (assig_wishes[teacher.id].courses || []).length : 0;
        const nLast = lastYearCourses(teacher.name).length;
        let html = `<div class="${classes}" id="t-item-${teacher.id}">
            <div>
                <span class="toggle-btn" onclick="toggleTeacherList(${teacher.id}, event)">▶</span>
                <strong onclick="selectTeacher(${teacher.id})" ondblclick="unassignTeacher(${teacher.id})">${teacher.name}${countText}</strong>
                ${loadBadge}
                <button class="wish-btn" onclick="showTeacherWishes(${teacher.id}, event)" title="${_t('رغباته وما درّسه السنة الماضية ونصيبه الخاص')}" style="margin-inline-start:6px; border:1px solid #8e44ad; background:#f5eef8; color:#8e44ad; border-radius:4px; padding:0 6px; cursor:pointer; font-size:12px;">${nWish ? '📝 ' + nWish : (nLast ? '📚 ' + nLast : '⚖️')}</button>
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
    const load = teacherLoad(teacherId), fair = teacherShare(teacherId), custom = hasCustomShare(teacherId);
    const shareRow = `<div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin:0 0 10px; padding:8px; background:#f8f9fa; border-radius:6px; font-size:13px;">
            <span>${_escW(_t('نصيب خاص:'))}</span>
            <input id="custom-share-input" type="number" min="0" max="100" step="0.5" value="${custom ? fair : ''}" placeholder="${fmtUnits(fairShare())}" style="width:80px; padding:3px;">
            <button onclick="saveCustomShare(${teacherId})" style="background:#2980b9; color:#fff; border:none; border-radius:4px; padding:3px 10px; cursor:pointer;">${_escW(_t('حفظ'))}</button>
            ${custom ? `<button onclick="saveCustomShare(${teacherId}, true)" style="background:#95a5a6; color:#fff; border:none; border-radius:4px; padding:3px 10px; cursor:pointer;">${_escW(_t('إلغاء النصيب الخاص'))}</button>` : ''}
            <small style="color:#7f8c8d;">${_escW(_t('مثلاً تخفيف لمسؤولية إدارية. يُوزَّع الباقي على بقية الأساتذة.'))}</small>
        </div>`;
    box.innerHTML = `<div style="background:#fff; border-radius:10px; padding:18px; max-width:720px; width:92%; max-height:85vh; overflow:auto; text-align:start; box-shadow:0 8px 30px rgba(0,0,0,.3);">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
            <h3 style="margin:0; color:#8e44ad;">📝 ${_escW(_t('رغبات الأستاذ'))}: ${_escW(teacher.name)}</h3>
            <button onclick="document.getElementById('wishes-modal').remove()" style="border:none; background:none; font-size:20px; cursor:pointer;">✖</button>
        </div>
        <p style="margin:0 0 10px; font-size:13px; color:#555;">⚖️ ${_escW(_t('العبء الحالي'))}: <b>${fmtUnits(load)}</b> / ${_escW(custom ? _t('نصيب خاص') : _t('النصيب العادل'))}: <b>${fmtUnits(fair)}</b> ${_escW(_t('(بوحدة الأعمال الموجهة، والمحاضرة 1.5)'))}</p>
        ${shareRow}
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

// ⚖️ حفظ النصيب الخاص لأستاذ أو إلغاؤه
function saveCustomShare(teacherId, clear) {
    const inp = document.getElementById('custom-share-input');
    const val = clear ? null : (inp && inp.value !== '' ? Number(inp.value) : null);
    fetch('/api/assignments/load_target', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({teacher_id: teacherId, target: val})
    }).then(r => r.json()).then(d => {
        if (!d.success) { alert(d.error || _t('حدث خطأ')); return; }
        assig_load_targets = d.load_targets || {};
        renderAssignments();
        showTeacherWishes(teacherId);
    });
}

// شريط الأدوات فوق القائمتين
function updateAssignTools() {
    const sortBtn = document.getElementById('btn-sort-by-load');
    if (sortBtn) sortBtn.classList.toggle('active', assig_sort_by_load);
    const lastBtn = document.getElementById('btn-last-year-bulk');
    if (lastBtn) lastBtn.style.display = assig_last_year_label ? '' : 'none';
}

function toggleSortByLoad() {
    assig_sort_by_load = !assig_sort_by_load;
    updateAssignTools();
    renderAssignments();
}

// 📚 إسناد المواد غير المسندة كما كانت في السداسي نفسه من السنة الماضية
// يُقترح فقط ما درّسه أستاذ ما زال في القائمة؛ ويؤشَّر مسبقاً ما لا يتجاوز به نصيبه بأكثر من وحدة
// ولم يطلبه غيره في رغباته. لا تُمسّ المواد المسندة.
let lastYearCandidates = [];

function openLastYearBulk() {
    const byName = {};
    assig_teachers.forEach(t => { byName[t.name] = t; });
    const wantedBy = {};
    Object.values(assig_wishes).forEach(r => (r.courses || []).forEach(c => { if (c.id) (wantedBy[c.id] = wantedBy[c.id] || []).push(r.teacher_name); }));
    const projected = {};
    lastYearCandidates = assig_courses
        .filter(c => c.teacher_id === null && c.last_year_teacher && byName[c.last_year_teacher])
        .map(c => ({course: c, teacher: byName[c.last_year_teacher],
                    others: (wantedBy[c.id] || []).filter(n => n !== c.last_year_teacher)}))
        .sort((a, b) => a.teacher.name.localeCompare(b.teacher.name) || a.course.name.localeCompare(b.course.name));
    lastYearCandidates.forEach(x => {
        const tid = x.teacher.id;
        if (projected[tid] === undefined) projected[tid] = teacherLoad(tid);
        const after = projected[tid] + (x.course.units || 1);
        x.checked = !x.others.length && after <= teacherShare(tid) + 1;
        if (x.checked) projected[tid] = after;
    });
    let box = document.getElementById('last-year-modal');
    if (!box) {
        box = document.createElement('div');
        box.id = 'last-year-modal';
        box.style = 'position:fixed; inset:0; background:rgba(0,0,0,.45); z-index:9999; display:flex; align-items:center; justify-content:center;';
        box.addEventListener('click', e => { if (e.target === box) box.remove(); });
        document.body.appendChild(box);
    }
    const body = lastYearCandidates.length
        ? `<p style="font-size:13px; color:#555; margin:0 0 8px;">${_escW(_t('مؤشَّر مسبقاً ما لا يتجاوز به الأستاذ نصيبه بأكثر من وحدة ولم يطلبه غيره. غيّر ما شئت.'))}</p>
           <table style="width:100%; border-collapse:collapse; font-size:13px;">
           <tr style="background:#ecf0f1;"><th></th><th style="padding:6px; text-align:start;">${_escW(_t('المادة'))}</th><th style="padding:6px; text-align:start;">${_escW(_t('الأستاذ'))}</th><th style="padding:6px;">${_escW(_t('العبء بعد الإسناد / النصيب'))}</th></tr>
           ${lastYearCandidates.map((x, i) => `<tr style="border-bottom:1px solid #eee;">
                <td style="padding:6px;"><input type="checkbox" id="ly-${i}" ${x.checked ? 'checked' : ''} onchange="lastYearToggle(${i}, this.checked)"></td>
                <td style="padding:6px;"><label for="ly-${i}"><b>${_escW(x.course.name)}</b> <small dir="auto" style="color:#7f8c8d;">(${_escW(x.course.levels || '')})</small></label>
                    ${x.others.length ? `<br><small style="color:#9a7d0a;">⚠️ ${_escW(_t('طلبها: {names}').replace('{names}', x.others.join('، ')))}</small>` : ''}</td>
                <td style="padding:6px;">${_escW(x.teacher.name)}</td>
                <td style="padding:6px; text-align:center;" id="ly-load-${i}"></td></tr>`).join('')}
           </table>
           <div style="margin-top:12px; display:flex; gap:10px; align-items:center;">
             <button onclick="applyLastYearBulk()" style="background:#27ae60; color:#fff; border:none; border-radius:5px; padding:7px 16px; cursor:pointer; font-weight:bold;">${_escW(_t('إسناد المؤشَّر عليها'))} (<span id="ly-count"></span>)</button>
           </div>`
        : `<p style="color:#7f8c8d;">${_escW(_t('لا توجد مادة غير مسندة درّسها السنة الماضية أستاذ ما زال في القائمة.'))}</p>`;
    box.innerHTML = `<div style="background:#fff; border-radius:10px; padding:18px; max-width:820px; width:94%; max-height:85vh; overflow:auto; text-align:start; box-shadow:0 8px 30px rgba(0,0,0,.3);">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
            <h3 style="margin:0; color:#2c3e50;">📚 ${_escW(_t('إسناد ما بقي كما في {label}').replace('{label}', assig_last_year_label || ''))}</h3>
            <button onclick="document.getElementById('last-year-modal').remove()" style="border:none; background:none; font-size:20px; cursor:pointer;">✖</button>
        </div>${body}</div>`;
    refreshLastYearLoads();
}

function lastYearToggle(i, checked) {
    lastYearCandidates[i].checked = checked;
    refreshLastYearLoads();
}

// العبء المتوقع لكل أستاذ بعد إسناد المؤشَّر عليها
function refreshLastYearLoads() {
    const after = {};
    lastYearCandidates.forEach(x => {
        const tid = x.teacher.id;
        if (after[tid] === undefined) after[tid] = teacherLoad(tid);
        if (x.checked) after[tid] += (x.course.units || 1);
    });
    lastYearCandidates.forEach((x, i) => {
        const el = document.getElementById('ly-load-' + i);
        if (!el) return;
        const a = after[x.teacher.id], share = teacherShare(x.teacher.id);
        const color = a < share - 1 ? '#c0392b' : (a > share + 1 ? '#d35400' : '#27ae60');
        el.innerHTML = `<b style="color:${color};">${fmtUnits(a)}</b> / ${fmtUnits(share)}`;
    });
    const cnt = document.getElementById('ly-count');
    if (cnt) cnt.textContent = lastYearCandidates.filter(x => x.checked).length;
}

function applyLastYearBulk() {
    const pairs = lastYearCandidates.filter(x => x.checked).map(x => ({course_id: x.course.id, teacher_id: x.teacher.id}));
    if (!pairs.length) return;
    fetch('/api/assignments/bulk_assign', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pairs})
    }).then(r => r.json()).then(d => {
        if (!d.success) { alert(d.error || _t('حدث خطأ')); return; }
        const box = document.getElementById('last-year-modal');
        if (box) box.remove();
        let msg = _t('عدد المواد التي أُسندت: {n}.').replace('{n}', d.assigned);
        if (d.skipped) msg += ' ' + _t('وعدد المتروكة لأنها أُسندت في الأثناء: {n}.').replace('{n}', d.skipped);
        alert(msg);
        loadAssignmentsData();
    });
}
