let allExamDates = [];
let allProfsData = [];
let currentProfessorPartnerships = [];
let customTargetPatterns = [];
// الأنماط كما وضعها المستخدم قبل «تحديث الأنماط حسب التخفيف» (null: الجدول نفسه هو أنماطه)
let customTargetPatternsBase = null;
let currentExclusiveProfessors = [];
let currentIsolationGroups = {};
// أساتذة بأعينهم في الأنماط المستهدفة: {اسم الأستاذ: "كبيرة-أخرى"}
let currentProfessorTargets = {};

document.addEventListener('DOMContentLoaded', () => {
    // سيتم استدعاء loadConditionsData بواسطة main.js عند فتح التبويب
});

// يصبح true بعد تحميل القيود في الصفحة؛ قبله لا يُحفظ شيء حتى لا تُستبدل القيود المحفوظة بقيم فارغة
let examConditionsLoaded = false;
// تعديلات لم تُحفظ في القيود: لا يُعاد تحميل التبويب من الخادم فوقها
let examConditionsDirty = false;
document.addEventListener('DOMContentLoaded', () => {
    const tab = document.getElementById('tab5');
    if (!tab) return;
    ['change', 'input', 'click'].forEach(ev => tab.addEventListener(ev, e => {
        if (examConditionsLoaded && (ev !== 'click' || e.target.closest('button'))) examConditionsDirty = true;
    }));
});

function loadConditionsData() {
    if (examConditionsLoaded && examConditionsDirty) return;
    Promise.all([
        fetch('/exams/api/get-professors').then(r => r.json()),
        fetch('/exams/api/exam-schedule').then(r => r.json()),
        fetch('/exams/api/settings').then(r => r.json()),
        fetch('/exams/api/get-levels').then(r => r.json()) // ✨ جلب المستويات
    ]).then(([profs, schedule, settings, levels]) => {
        allProfsData = profs;
        allExamDates = Object.keys(schedule).sort();
        
        // ✨ تهيئة ورسم مستويات العزل
        const container = document.getElementById('isolation-levels-container');
        if (container) {
            container.innerHTML = '';
            levels.forEach(l => {
                container.innerHTML += `<label style="background: #eee; padding: 5px 10px; border-radius: 4px; cursor: pointer; white-space: nowrap;"><input type="checkbox" value="${escHtmlText(l.name)}" class="iso-lvl-chk" style="margin-left: 5px;">${escHtmlText(l.name)}</label>`;
            });
        }
        currentIsolationGroups = settings.isolation_groups || {};
        renderIsolationGroupsList();

        renderProfConstraintsTable(settings);
        populatePairDropdowns();
        
        if(settings.assignOwnerAsGuard !== undefined) document.getElementById('assign-owner-as-guard-checkbox').checked = settings.assignOwnerAsGuard;
        if(settings.groupSubjects !== undefined) document.getElementById('group-subjects-checkbox').checked = settings.groupSubjects;
        if(settings.maxShifts !== undefined) document.getElementById('max-shifts-limit').value = settings.maxShifts;
        if(settings.maxLargeHallShifts !== undefined) document.getElementById('max-large-hall-shifts').value = settings.maxLargeHallShifts;
        if(settings.guardsLargeHall !== undefined) document.getElementById('guards-large-hall').value = settings.guardsLargeHall;
        if(settings.guardsMediumHall !== undefined) document.getElementById('guards-medium-hall').value = settings.guardsMediumHall;
        if(settings.guardsSmallHall !== undefined) document.getElementById('guards-small-hall').value = settings.guardsSmallHall;
        if(settings.lastDayRestriction !== undefined) document.getElementById('last_day_restriction').value = settings.lastDayRestriction;
        const consecutiveSel = document.getElementById('consecutive-mode');
        if (consecutiveSel) consecutiveSel.value = settings.consecutiveMode === 'calendar' ? 'calendar' : 'exam_days';
        if(settings.largeHallWeight !== undefined) document.getElementById('large-hall-weight').value = settings.largeHallWeight;
        if(settings.otherHallWeight !== undefined) document.getElementById('other-hall-weight').value = settings.otherHallWeight;
        // أهمية القيود المرنة (الافتراضي «مهم» = 10)
        const sw = settings.softWeights || {};
        document.querySelectorAll('.soft-weight').forEach(sel => { sel.value = String(sw[sel.dataset.key] ?? 10); if (!sel.value) sel.value = '10'; });
        // القيود المرنة المقدَّمة على الانحراف
        const sp = new Set(settings.softPriority || []);
        document.querySelectorAll('.soft-priority').forEach(cb => { cb.checked = sp.has(cb.dataset.key); });
        syncSoftPriorityAll();
        syncCalculatorFactor();
        
        currentProfessorPartnerships = settings.professorPartnerships || [];
        renderPairsList();

        currentExclusiveProfessors = settings.exclusiveProfessors || [];
        renderExclusivePairsList();
        populateExclusiveDropdowns();

        if(settings.enableCustomTargets !== undefined) {
            document.getElementById('enable-custom-targets-checkbox').checked = settings.enableCustomTargets;
            toggleCustomTargets();
        }
        customTargetPatterns = settings.customTargetPatterns || [];
        customTargetPatternsBase = Array.isArray(settings.customTargetPatternsBase) && settings.customTargetPatternsBase.length
            ? settings.customTargetPatternsBase : null;
        currentProfessorTargets = settings.professorTargets || {};
        refreshTargetSelects();
        renderCustomTargetsTable();
        examConditionsLoaded = true;
        examConditionsDirty = false;
    });
}

function renderProfConstraintsTable(settings) {
    const tbody = document.getElementById('prof-constraints-tbody');
    tbody.innerHTML = '';
    
    const savedPatterns = settings.dutyPatterns || {};
    const savedUnavailables = settings.unavailableDays || {};
    const savedReductions = settings.professorReductions || {};
    const noFirst = new Set(settings.noFirstSlotFirstDay || []);
    const noLast = new Set(settings.noLastSlotLastDay || []);
    const noFirstSubj = new Set(settings.noFirstSlotFirstDaySubject || []);
    const noLastSubj = new Set(settings.noLastSlotLastDaySubject || []);
    // مربعا «حراسة» و«مادة» في خانة واحدة
    const pairBoxes = (gCls, gOn, sCls, sOn) => `
        <label style="font-size:12px; white-space:nowrap; margin-left:8px;"><input type="checkbox" class="${gCls}" ${gOn ? 'checked' : ''}> ${_t('حراسة')}</label>
        <label style="font-size:12px; white-space:nowrap;"><input type="checkbox" class="${sCls}" ${sOn ? 'checked' : ''}> ${_t('مادة')}</label>`;

    allProfsData.forEach(p => {
        let pattern = savedPatterns[p.name] || 'flexible_2_days';
        let unavailable = savedUnavailables[p.name] || [];
        // «ك-أ» (كبيرة-أخرى)؛ والقيمة القديمة رقم واحد تُعرض على الكبيرة
        const savedRed = String(savedReductions[p.name] || '');
        const [redL, redO] = savedRed.includes('-') ? savedRed.split('-') : [savedRed, ''];
        const redOpts = cur => ['', '1', '2', '3'].map(v => `<option value="${v}" ${String(parseInt(cur) || '') === v ? 'selected' : ''}>${v ? '-' + v : '—'}</option>`).join('');

        // إنشاء مربعات اختيار التواريخ
        let datesHtml = allExamDates.length === 0 ? `<span style="color:#999; font-size:12px;">${_t('أضف أياماً في المرحلة 4')}</span>` : '';
        allExamDates.forEach(date => {
            const isChecked = unavailable.includes(date) ? 'checked' : '';
            datesHtml += `
                <label style="display:inline-block; margin-left:10px; font-size:13px; cursor:pointer; background:${isChecked ? '#ffcdd2' : '#fff'}; border:1px solid #ccc; padding:3px 6px; border-radius:3px;">
                    <input type="checkbox" class="unavail-cb-${p.id}" value="${date}" ${isChecked} onchange="this.parentElement.style.background = this.checked ? '#ffcdd2' : '#fff'"> ${date}
                </label>
            `;
        });

        tbody.innerHTML += `
            <tr data-prof-id="${p.id}" data-prof-name="${escHtmlText(p.name)}">
                <td style="padding:10px; border-bottom:1px solid #eee; font-weight:bold;">${escHtmlText(p.name)}</td>
                <td style="padding:10px; border-bottom:1px solid #eee;">
                    <select class="pattern-select" style="padding:5px; border-radius:4px; font-size:13px; font-weight:bold;">
                        <option value="one_day_only" ${pattern==='one_day_only'?'selected':''}>${_t('يوم واحد فقط')}</option>
                        <option value="flexible_2_days" ${pattern==='flexible_2_days'?'selected':''}>${_t('مرن (يومان)')}</option>
                        <option value="consecutive_strict" ${pattern==='consecutive_strict'?'selected':''}>${_t('يومان متتاليان (إلزامي)')}</option>
                        <option value="flexible_3_days" ${pattern==='flexible_3_days'?'selected':''}>${_t('مرن (2 أو 3 أيام)')}</option>
                        <option value="unlimited" ${pattern==='unlimited'?'selected':''} style="color: #28a745;">${_t('غير محدد (بدون قيود)')}</option>
                    </select>
                </td>
                <td style="padding:10px; border-bottom:1px solid #eee;">${datesHtml}</td>
                <td style="padding:10px; border-bottom:1px solid #eee;">
                    <select class="target-select" onchange="refreshTargetSelects(); renderCustomTargetsTable()" style="padding:5px; border-radius:4px; font-size:13px;"></select>
                </td>
                <td style="padding:10px; border-bottom:1px solid #eee;">
                    <label style="font-size:12px; white-space:nowrap;">${_t('كبيرة')}
                        <select class="reduction-large" dir="ltr" onchange="renderCustomTargetsTable()" style="padding:4px; border-radius:4px; font-size:13px; font-weight:bold;">${redOpts(redL)}</select>
                    </label>
                    <label style="font-size:12px; white-space:nowrap; margin-right:6px;">${_t('أخرى')}
                        <select class="reduction-other" dir="ltr" onchange="renderCustomTargetsTable()" style="padding:4px; border-radius:4px; font-size:13px; font-weight:bold;">${redOpts(redO)}</select>
                    </label>
                </td>
                <td style="padding:10px; border-bottom:1px solid #eee; text-align:center;">
                    ${pairBoxes('no-first-cb', noFirst.has(p.name), 'no-first-subj-cb', noFirstSubj.has(p.name))}
                </td>
                <td style="padding:10px; border-bottom:1px solid #eee; text-align:center;">
                    ${pairBoxes('no-last-cb', noLast.has(p.name), 'no-last-subj-cb', noLastSubj.has(p.name))}
                </td>
            </tr>
        `;
    });
}

// --- اشتراك الأساتذة ---
function populatePairDropdowns() {
    const s1 = document.getElementById('prof-pair-1');
    const s2 = document.getElementById('prof-pair-2');
    s1.innerHTML = `<option value="">${_t('-- اختر الأستاذ 1 --')}</option>`;
    s2.innerHTML = `<option value="">${_t('-- اختر الأستاذ 2 --')}</option>`;
    
    const partnered = currentProfessorPartnerships.flat();
    allProfsData.filter(p => !partnered.includes(p.name)).forEach(p => {
        s1.innerHTML += `<option value="${p.name}">${p.name}</option>`;
        s2.innerHTML += `<option value="${p.name}">${p.name}</option>`;
    });
}

function addProfPair() {
    const p1 = document.getElementById('prof-pair-1').value;
    const p2 = document.getElementById('prof-pair-2').value;
    if(!p1 || !p2 || p1 === p2) return showNotification(_t('اختر أستاذين مختلفين'), 'error');
    currentProfessorPartnerships.push([p1, p2]);
    renderPairsList();
    populatePairDropdowns();
}

function renderPairsList() {
    const list = document.getElementById('prof-pairs-list');
    list.innerHTML = '';
    currentProfessorPartnerships.forEach((pair, idx) => {
        list.innerHTML += `
            <li style="padding:10px; border-bottom:1px solid #eee; display:flex; justify-content:space-between;">
                <span>${pair[0]} + ${pair[1]}</span>
                <button onclick="removePair(${idx})" style="background:#dc3545; color:white; border:none; border-radius:3px; cursor:pointer;">${_t('حذف')}</button>
            </li>`;
    });
}
function removePair(idx) {
    currentProfessorPartnerships.splice(idx, 1);
    renderPairsList();
    populatePairDropdowns();
}

// --- تنافر الأساتذة (عدم العمل في نفس اليوم) ---
function populateExclusiveDropdowns() {
    const s1 = document.getElementById('prof-exclusive-1');
    const s2 = document.getElementById('prof-exclusive-2');
    s1.innerHTML = `<option value="">${_t('-- اختر الأستاذ 1 --')}</option>`;
    s2.innerHTML = `<option value="">${_t('-- اختر الأستاذ 2 --')}</option>`;
    
    allProfsData.forEach(p => {
        s1.innerHTML += `<option value="${p.name}">${p.name}</option>`;
        s2.innerHTML += `<option value="${p.name}">${p.name}</option>`;
    });
}

function addExclusivePair() {
    const p1 = document.getElementById('prof-exclusive-1').value;
    const p2 = document.getElementById('prof-exclusive-2').value;
    if(!p1 || !p2 || p1 === p2) return showNotification(_t('اختر أستاذين مختلفين'), 'error');
    
    // التحقق من عدم إضافة تنافر لأساتذة مشتركين للعمل معاً (منع التضارب المنطقي)
    const isPartnered = currentProfessorPartnerships.some(pair => (pair[0] === p1 && pair[1] === p2) || (pair[0] === p2 && pair[1] === p1));
    if (isPartnered) return showNotification(_t('تضارب منطقي! هذان الأستاذان مشتركان للعمل معاً.'), 'error');

    // التحقق من التكرار
    const exists = currentExclusiveProfessors.some(pair => (pair[0] === p1 && pair[1] === p2) || (pair[0] === p2 && pair[1] === p1));
    if (exists) return showNotification(_t('هذا التنافر مضاف مسبقاً'), 'error');

    currentExclusiveProfessors.push([p1, p2]);
    renderExclusivePairsList();
    populateExclusiveDropdowns();
}

function renderExclusivePairsList() {
    const list = document.getElementById('prof-exclusive-list');
    list.innerHTML = '';
    currentExclusiveProfessors.forEach((pair, idx) => {
        list.innerHTML += `
            <li style="padding:10px; border-bottom:1px solid #eee; display:flex; justify-content:space-between; background: #fff5f5;">
                <span style="color: #dc3545; font-weight: bold;">${pair[0]} - ${pair[1]}</span>
                <button onclick="removeExclusivePair(${idx})" style="background:#6c757d; color:white; border:none; border-radius:3px; cursor:pointer; padding: 4px 10px;">${_t('حذف')}</button>
            </li>`;
    });
}

function removeExclusivePair(idx) {
    currentExclusiveProfessors.splice(idx, 1);
    renderExclusivePairsList();
    populateExclusiveDropdowns();
}

// --- الأنماط المخصصة ---
function toggleCustomTargets() {
    document.getElementById('custom-targets-controls').style.display = document.getElementById('enable-custom-targets-checkbox').checked ? 'block' : 'none';
    refreshTargetSelects();
}

const patternKey = p => `${parseInt(p.large) || 0}-${parseInt(p.other) || 0}`;
const patternLabel = p => `${p.large}${_t(' كبيرة + ')}${p.other}${_t(' أخرى')}`;

// قائمة «النمط المستهدف» في صف كل أستاذ: «تلقائي» + الأنماط المعرَّفة.
// تُعطَّل إن لم تُفعَّل الأنماط المستهدفة، والاختيار الذي حُذف نمطه يعود «تلقائي»
function refreshTargetSelects() {
    const enabled = !!document.getElementById('enable-custom-targets-checkbox')?.checked;
    const keys = new Set(customTargetPatterns.map(patternKey));
    document.querySelectorAll('#prof-constraints-tbody tr').forEach(tr => {
        const sel = tr.querySelector('.target-select');
        if (!sel) return;
        const name = tr.dataset.profName;
        const current = sel.options.length ? sel.value : (currentProfessorTargets[name] || '');
        sel.innerHTML = `<option value="">${_t('تلقائي')}</option>` +
            customTargetPatterns.map(p => `<option value="${patternKey(p)}">${patternLabel(p)}</option>`).join('');
        sel.value = keys.has(current) ? current : '';
        sel.disabled = !enabled;
        sel.title = enabled ? '' : _t('فعّل «تحديد أنماط التوزيع المستهدفة يدوياً» أولاً');
        // من عُيّن له نمط بالاسم: نمطه هو المعتمد، فلا تخفيف عليه
        const named = enabled && !!sel.value;
        tr.querySelectorAll('.reduction-large, .reduction-other').forEach(red => {
            red.disabled = named;
            red.title = named ? _t('النمط المعيَّن بالاسم هو المعتمد لهذا الأستاذ')
                : (red.classList.contains('reduction-large') ? _t('عدد الحراسات الكبيرة الأقل من حصته') : _t('عدد الحراسات الأخرى الأقل من حصته'));
        });
    });
}

function namedTargetCounts() {
    const counts = {};
    document.querySelectorAll('#prof-constraints-tbody .target-select').forEach(sel => {
        if (sel.value) counts[sel.value] = (counts[sel.value] || 0) + 1;
    });
    return counts;
}

function addCustomTarget() {
    const l = parseInt(document.getElementById('custom-target-large').value) || 0;
    const o = parseInt(document.getElementById('custom-target-other').value) || 0;
    const c = parseInt(document.getElementById('custom-target-prof-count').value);
    if(isNaN(c) || c <= 0) return showNotification(_t('أدخل عدد أساتذة صحيح'), 'error');
    
    customTargetPatterns.push({ large: l, other: o, count: c });
    customTargetPatternsBase = null;   // تعديل يدوي: الجدول هو أنماط المستخدم
    refreshTargetSelects();
    renderCustomTargetsTable();
}

function renderCustomTargetsTable() {
    const tableBody = document.getElementById('custom-targets-tbody');
    if (!tableBody) return;
    
    tableBody.innerHTML = '';
    let totalCustomProfs = 0;
    const named = namedTargetCounts();
    const base = basePattern();
    // المخفَّف عنهم معدودون في النمط الأكثر عدداً (كما تحفظه الخوارزمية)، ويُعرضون في صفوف أنماطهم المنقوصة
    const reducedRows = {};
    if (base) {
        currentReductions().forEach(r => {
            const dl = Math.min(base.large, r.l), dO = Math.min(base.other, r.o);
            const p = { large: base.large - dl, other: base.other - dO };
            const key = patternKey(p);
            reducedRows[key] = reducedRows[key] || { pattern: p, count: 0 };
            reducedRows[key].count += 1;
        });
    }
    const nReduced = Object.values(reducedRows).reduce((a, x) => a + x.count, 0);

    // رسم الجدول
    customTargetPatterns.forEach((pattern, index) => {
        const row = document.createElement('tr');
        const k = named[patternKey(pattern)] || 0;
        const shown = pattern === base ? pattern.count - nReduced : pattern.count;
        const over = k > shown;
        row.innerHTML = `
            <td style="padding: 10px; border: 1px solid #eee;">${shown}</td>
            <td style="padding: 10px; border: 1px solid #eee;">${patternLabel(pattern)}</td>
            <td style="padding: 10px; border: 1px solid #eee; font-weight: bold; color: ${over ? '#dc3545' : '#2e7d32'};"
                title="${over ? _t('عدد المعيَّنين بالاسم أكبر من عدد النمط') : ''}">${k} / ${shown}${over ? ' ⚠️' : ''}</td>
            <td style="padding: 10px; border: 1px solid #eee;"></td>
            <td style="padding: 10px; border: 1px solid #eee;">
                <button type="button" onclick="removeCustomTarget(${index})" style="background: #dc3545; color: white; border: none; padding: 5px 10px; border-radius: 4px; cursor: pointer;">&times;</button>
            </td>
        `;
        tableBody.appendChild(row);
        totalCustomProfs += pattern.count;
        // صفوف المخفَّف عنهم تحت النمط الذي أُنقصوا منه (للعرض فقط: لا تُحذف من هنا)
        if (pattern === base) {
            Object.values(reducedRows).forEach(x => {
                const r = document.createElement('tr');
                r.style.background = '#fff8e1';
                r.title = _t('معدودون في النمط الأكثر عدداً، ويأخذ كلٌّ منهم هذا النمط منقوصاً منه');
                r.innerHTML = `
                    <td style="padding: 10px; border: 1px solid #eee;">${x.count}</td>
                    <td style="padding: 10px; border: 1px solid #eee;">${patternLabel(x.pattern)}</td>
                    <td style="padding: 10px; border: 1px solid #eee;"></td>
                    <td style="padding: 10px; border: 1px solid #eee; font-weight: bold; color: #6c5400;">${x.count}</td>
                    <td style="padding: 10px; border: 1px solid #eee;"></td>
                `;
                tableBody.appendChild(r);
            });
        }
    });

    // =========================================================
    // ✨ الميزة المسترجعة: مراقبة ومقارنة عدد الأساتذة المخصصين
    // =========================================================
    const totalProfsP = document.getElementById('custom-target-prof-total');
    if (!totalProfsP) return;

    // جلب إجمالي الأساتذة الفعلي من البطاقة الإحصائية في أعلى الصفحة
    const allProfsCountElement = document.getElementById('stat-prof-count');
    const allProfsCount = allProfsCountElement ? parseInt(allProfsCountElement.innerText) : 0;

    totalProfsP.textContent = `${_t('الإجمالي: ')}${totalCustomProfs}${_t(' أستاذًا في الأنماط المخصصة.')}`;
    renderReductionHint(totalProfsP);

    if (totalCustomProfs > allProfsCount) {
        totalProfsP.style.color = '#dc3545'; // أحمر (خطأ)
        totalProfsP.style.borderColor = '#dc3545';
        totalProfsP.style.backgroundColor = '#f8d7da';
        totalProfsP.textContent += `${_t(' (تحذير: العدد يتجاوز إجمالي الأساتذة ')}${allProfsCount}${_t('!)')}`;
    } else if (totalCustomProfs < allProfsCount) {
        totalProfsP.style.color = '#e67e22'; // برتقالي (تنبيه)
        totalProfsP.style.borderColor = '#e67e22';
        totalProfsP.style.backgroundColor = '#fff3cd';
        totalProfsP.textContent += `${_t(' (ملاحظة: العدد أقل من إجمالي الأساتذة ')}${allProfsCount}${_t('. سيتم توزيع الباقي تلقائياً.)')}`;
    } else {
        totalProfsP.style.color = '#28a745'; // أخضر (ممتاز)
        totalProfsP.style.borderColor = '#28a745';
        totalProfsP.style.backgroundColor = '#d4edda';
        totalProfsP.textContent += `${_t(' (ممتاز: تم تحديد أنماط لجميع الأساتذة ')}${allProfsCount}${_t(' بدقة.)')}`;
    }
}

function removeCustomTarget(idx) {
    customTargetPatterns.splice(idx, 1);
    customTargetPatternsBase = null;
    refreshTargetSelects();
    renderCustomTargetsTable();
}

// ==========================================
// --- الحاسبة والتخطيط (النسخة الأصلية المتطابقة) ---
// ==========================================

// مجموع الحراسات المطلوبة (كبيرة، أخرى) من المواد وقاعات مستوياتها: للحاسبة ولتحديث الأنماط
function fetchDutyTotals() {
    return Promise.all([
        fetch('/exams/api/get-subjects').then(r => r.json()),
        fetch('/exams/api/exam-schedule').then(r => r.json()),
        fetch('/exams/api/assignments/levels').then(r => r.json())
    ]).then(([subjects, schedule, levelAssignments]) => {
        const guardsPerLarge = parseInt(document.getElementById('guards-large-hall').value) || 0;
        const guardsPerMedium = parseInt(document.getElementById('guards-medium-hall').value) || 0;
        const guardsPerSmall = parseInt(document.getElementById('guards-small-hall').value) || 0;

        // أ) خريطة القاعات المخصصة لكل مستوى فردي (بالتنسيق الجديد للباك إند)
        const levelHallsMap = {};
        const levelDataArray = levelAssignments.levels || [];
        levelDataArray.forEach(assignment => {
            levelHallsMap[assignment.name] = assignment.assigned_halls;
        });

        let totalLargeDuties = 0;
        let totalOtherDuties = 0;

        // ب) الحساب الدقيق بناءً على المواد ومستوياتها المشتركة
        subjects.forEach(subj => {
            // تخطي المواد غير المسندة لأي مستوى
            if (subj.level_name === 'بدون مستوى' || subj.level_name === 'غير محدد') return;

            // تفكيك الاسم المدمج (مثال: "الأولى + الثانية" يصبح ["الأولى", "الثانية"])
            const individualLevels = subj.level_name.split(' + ').map(l => l.trim());
            
            // جمع قاعات جميع المستويات المشتركة في هذه المادة (استخدام Map يمنع تكرار نفس القاعة)
            const uniqueHalls = new Map();
            individualLevels.forEach(lvl => {
                const assignedHalls = levelHallsMap[lvl] || [];
                assignedHalls.forEach(hall => {
                    uniqueHalls.set(hall.id, hall.type);
                });
            });

            // ج) إضافة عدد الحراس المطلوبين لهذه المادة بالتحديد
            let largeGuardsForThisSubject = 0;
            let otherGuardsForThisSubject = 0;

            uniqueHalls.forEach((type, hallId) => {
                // بقيت الكلمات في الشروط كما هي لأنها تمثل قيم من قاعدة البيانات
                if (type === 'كبيرة') {
                    largeGuardsForThisSubject += guardsPerLarge;
                } else if (type === 'متوسطة') {
                    otherGuardsForThisSubject += guardsPerMedium;
                } else if (type === 'صغيرة') {
                    otherGuardsForThisSubject += guardsPerSmall;
                }
            });

            totalLargeDuties += largeGuardsForThisSubject;
            totalOtherDuties += otherGuardsForThisSubject;
        });

        return { large: totalLargeDuties, other: totalOtherDuties };
    });
}

// «معامل العبء» في الحاسبة = نقاط القاعة الكبيرة ÷ نقاط القاعات الأخرى في القيود،
// فيكون «العادل» في الحاسبة هو نفسه عند الخوارزمية (ويبقى قابلاً للتغيير يدوياً)
function syncCalculatorFactor() {
    const wl = parseFloat(document.getElementById('large-hall-weight')?.value);
    const wo = parseFloat(document.getElementById('other-hall-weight')?.value);
    const f = document.getElementById('calc-factor');
    if (f && wl > 0 && wo > 0) f.value = Math.round((wl / wo) * 100) / 100;
}

// حدّا القيود: «0» أو فارغ = بلا حد
function calculatorCaps() {
    const lim = id => { const v = parseFloat(document.getElementById(id)?.value); return v > 0 ? v : Infinity; };
    return { maxShifts: lim('max-shifts-limit'), maxLarge: lim('max-large-hall-shifts') };
}

function autofillCalculator() {
    // 1. جلب عدد الأساتذة الإجمالي
    document.getElementById('calc-profs').value = allProfsData.length;
    syncCalculatorFactor();

    // 2. مجموع الحراسات من المواد والفترات والقاعات
    fetchDutyTotals().then(totals => {
        document.getElementById('calc-large').value = totals.large;
        document.getElementById('calc-other').value = totals.other;
        showNotification(_t("تم الحساب بدقة بناءً على المواد وقاعات مستوياتها المشتركة."), 'success');
    }).catch(err => {
        console.error(err);
        showNotification(_t("حدث خطأ أثناء الجلب التلقائي للبيانات."), 'error');
    });
}

function runCalculator() {
    const profs = parseInt(document.getElementById('calc-profs').value);
    const largeSlots = parseInt(document.getElementById('calc-large').value);
    const otherSlots = parseInt(document.getElementById('calc-other').value);
    const factor = parseFloat(document.getElementById('calc-factor').value);

    if (isNaN(profs) || isNaN(largeSlots) || isNaN(otherSlots) || isNaN(factor)) {
        return showNotification(_t("الرجاء ملء جميع الحقول بأرقام صحيحة."), 'error');
    }
    if (profs <= 0) {
        return showNotification(_t("عدد الأساتذة يجب أن يكون أكبر من صفر."), 'error');
    }
    const caps = calculatorCaps();

    // ذوو الوضع الخاص يُطرحون أولاً بأنماطهم، ثم يُوزَّع الباقي بالعدل على الباقين:
    // المعيَّنون بالاسم (إذا فُعّلت الأنماط المستهدفة) والمخفَّف عنهم
    let n = profs, l = largeSlots, o = otherSlots;
    const special = [];
    if (document.getElementById('enable-custom-targets-checkbox')?.checked) {
        Object.entries(namedTargetCounts()).forEach(([key, c]) => {
            const [nl, no] = key.split('-').map(Number);
            n -= c; l -= nl * c; o -= no * c;
            special.push({ count: c, large_duties: nl, other_duties: no, kind: 'named' });
        });
    }
    const reds = currentReductions();
    let base = null;
    if (reds.length) {
        // حصة المخفَّف عنه: أكثر الأنماط عدداً في التوزيع العادل، منقوصاً منها (الكبيرة أولاً)
        const first = suggestFairDistribution(n, l, o, factor, caps);
        base = first.reduce((a, b) => (b.count > a.count ? b : a));
        const groups = {};
        reds.forEach(r => {
            const dl = Math.min(base.large_duties, r.l), dO = Math.min(base.other_duties, r.o);
            const k = `${base.large_duties - dl}-${base.other_duties - dO}`;
            groups[k] = (groups[k] || 0) + 1;
        });
        Object.entries(groups).forEach(([key, c]) => {
            const [rl, ro] = key.split('-').map(Number);
            n -= c; l -= rl * c; o -= ro * c;
            special.push({ count: c, large_duties: rl, other_duties: ro, kind: 'reduced' });
        });
    }
    if (n <= 0 || l < 0 || o < 0) {
        return showNotification(_t('الأعداد لا تكفي لمن طُرحوا (المعيَّنون بالاسم والمخفَّف عنهم). راجع عدد الأساتذة والحراسات.'), 'error');
    }
    const results = suggestFairDistribution(n, l, o, factor, caps);
    displayCalculationResults(results, special, base, factor);
}

// توزيع عادل: كل حراسة (الكبيرة أولاً) لأخف الأساتذة عبئاً ممن لم يبلغ حدّي القيود.
// ما لم يُوزَّع ضمن الحدين يُحفظ في results.leftLarge وresults.leftOther
function suggestFairDistribution(totalProfs, largeHallSlots, otherHallSlots, workloadFactor, caps) {
    if (totalProfs <= 0) return [];
    caps = caps || { maxShifts: Infinity, maxLarge: Infinity };

    let professors = Array.from({ length: totalProfs }, (_, i) => ({
        id: i,
        large_halls: 0,
        other_halls: 0,
        workload: 0
    }));

    const findProfWithMinLoad = (profsArray, canTake) => {
        let minProf = null;
        for (const p of profsArray) {
            if (canTake(p) && (!minProf || p.workload < minProf.workload)) minProf = p;
        }
        return minProf;
    };

    let leftLarge = 0, leftOther = 0;
    for (let i = 0; i < largeHallSlots; i++) {
        const profToUpdate = findProfWithMinLoad(professors,
            p => p.large_halls < caps.maxLarge && p.large_halls + p.other_halls < caps.maxShifts);
        if (!profToUpdate) { leftLarge = largeHallSlots - i; break; }
        profToUpdate.large_halls += 1;
        profToUpdate.workload += workloadFactor;
    }

    for (let i = 0; i < otherHallSlots; i++) {
        const profToUpdate = findProfWithMinLoad(professors, p => p.large_halls + p.other_halls < caps.maxShifts);
        if (!profToUpdate) { leftOther = otherHallSlots - i; break; }
        profToUpdate.other_halls += 1;
        profToUpdate.workload += 1;
    }

    const distributionSummary = new Map();
    for (const p of professors) {
        const key = `${p.large_halls}-${p.other_halls}`;
        distributionSummary.set(key, (distributionSummary.get(key) || 0) + 1);
    }
    
    const results = [];
    for (const [plan, count] of distributionSummary.entries()) {
        const [largeDuties, otherDuties] = plan.split('-').map(Number);
        const workload = (largeDuties * workloadFactor) + (otherDuties * 1);
        results.push({
            "count": count,
            "large_duties": largeDuties,
            "other_duties": otherDuties,
            "workload": workload
        });
    }

    results.sort((a, b) => b.workload - a.workload);
    results.leftLarge = leftLarge;
    results.leftOther = leftOther;
    return results;
}

let lastCalculatorResults = null;   // {results, special, base}: آخر ما أظهرته الحاسبة، يُنقل منه إلى الأنماط المستهدفة

// زر «نقل أنماط الحاسبة»: أنماط الحاسبة تحل محل جدول الأنماط المستهدفة، بالصيغة التي تقرؤها الخوارزمية:
// المعيَّنون بالاسم معدودون في أنماطهم، والمخفَّف عنهم في النمط الأكثر عدداً الذي أُنقصوا منه
function importCalculatorPatterns() {
    if (!lastCalculatorResults || !lastCalculatorResults.results.length) {
        return showNotification(_t('اضغط «احسب» في «حاسبة التخطيط» أولاً.'), 'error');
    }
    if (customTargetPatterns.length && !confirm(_t('ستحل أنماط الحاسبة محل الأنماط الحالية في الجدول. متابعة؟'))) return;
    const { results, special, base } = lastCalculatorResults;
    const order = [], counts = {};
    const add = (l, o, c) => {
        const k = `${l}-${o}`;
        if (!(k in counts)) { counts[k] = 0; order.push([l, o]); }
        counts[k] += c;
    };
    results.forEach(r => add(r.large_duties, r.other_duties, r.count));
    special.forEach(r => {
        if (r.kind === 'named') add(r.large_duties, r.other_duties, r.count);
        else if (base) add(base.large_duties, base.other_duties, r.count);
    });
    customTargetPatterns = order.map(([l, o]) => ({ large: l, other: o, count: counts[`${l}-${o}`] }));
    customTargetPatternsBase = null;
    examConditionsDirty = true;
    refreshTargetSelects();
    renderCustomTargetsTable();
    showNotification(_t('نُقلت أنماط الحاسبة إلى الجدول. تُحفظ مع القيود.'), 'success');
}

function displayCalculationResults(results, special = [], base = null, factor = 1) {
    lastCalculatorResults = { results, special, base };
    const container = document.getElementById('calculator-results');
    if (results.length === 0) {
        container.innerHTML = `<p>${_t('لا توجد نتائج لعرضها.')}</p>`;
        return;
    }

    let tableHTML = `
        <table style="width: 100%; border-collapse: collapse; text-align: center; background: #fff;">
            <thead style="background-color: #e9ecef;">
                <tr>
                    <th style="border: 1px solid #ccc; padding: 10px;">${_t('عدد الأساتذة')}</th>
                    <th style="border: 1px solid #ccc; padding: 10px;">${_t('حراسات (كبيرة)')}</th>
                    <th style="border: 1px solid #ccc; padding: 10px;">${_t('حراسات (أخرى)')}</th>
                    <th style="border: 1px solid #ccc; padding: 10px;">${_t('نقاط العبء للفرد')}</th>
                    <th style="border: 1px solid #ccc; padding: 10px;">${_t('ملاحظة')}</th>
                </tr>
            </thead>
            <tbody>
    `;

    const row = (r, note, bg) => `
            <tr style="${bg ? 'background:' + bg + ';' : ''}">
                <td style="border: 1px solid #ccc; padding: 10px;">${r.count}</td>
                <td style="border: 1px solid #ccc; padding: 10px;">${r.large_duties}</td>
                <td style="border: 1px solid #ccc; padding: 10px;">${r.other_duties}</td>
                <td style="border: 1px solid #ccc; padding: 10px;">${(r.large_duties * factor + r.other_duties).toFixed(2)}</td>
                <td style="border: 1px solid #ccc; padding: 10px;">${note}</td>
            </tr>`;
    results.forEach(r => { tableHTML += row(r, '', ''); });
    special.forEach(r => {
        tableHTML += row(r, r.kind === 'named' ? _t('معيَّن بالاسم') : _t('مخفَّف عنه'), r.kind === 'named' ? '#eef2ff' : '#fff8e1');
    });

    tableHTML += `</tbody></table>`;
    if (special.length) {
        const nSpecial = special.reduce((a, r) => a + r.count, 0);
        const nOthers = results.reduce((a, r) => a + r.count, 0);
        tableHTML += `<p style="margin:8px 0 0; font-size:13px; color:#555;">${_t('طُرح من الحساب {n} أستاذاً بأنماطهم (معيَّنون بالاسم أو مخفَّف عنهم)، ووُزّع الباقي بالعدل على {m} أستاذاً.').replace('{n}', nSpecial).replace('{m}', nOthers)}</p>`;
    }
    if (results.leftLarge || results.leftOther) {
        tableHTML += `<p style="margin:8px 0 0; padding:8px; font-weight:bold; color:#dc3545; background:#f8d7da; border-radius:5px;">${_t('تعذّر توزيع {l} حراسة كبيرة و{o} أخرى دون تجاوز الحدين في القيود. ارفع الحد أو راجع الأعداد.').replace('{l}', results.leftLarge || 0).replace('{o}', results.leftOther || 0)}</p>`;
    }
    container.innerHTML = tableHTML;
}

// ==========================================
// 💾 حفظ جميع البيانات (محدث لتجنب مسح بيانات المراحل الأخرى)
// ==========================================
// تعيد true عند النجاح (أو حين لا يوجد ما يُحفظ)
async function saveAllConditions(showMsg = true) {
    if (!examConditionsLoaded) {
        if (showMsg) showNotification(_t('القيود لم تُحمَّل بعد، انتظر لحظة ثم أعد المحاولة.'), 'error');
        return true;
    }
    const dutyPatterns = {};
    const unavailableDays = {};

    // تجميع قيود الجدول
    document.querySelectorAll('#prof-constraints-tbody tr').forEach(tr => {
        const profId = tr.dataset.profId;
        const profName = tr.dataset.profName;
        
        dutyPatterns[profName] = tr.querySelector('.pattern-select').value;
        
        const unavailables = Array.from(tr.querySelectorAll(`.unavail-cb-${profId}:checked`)).map(cb => cb.value);
        if(unavailables.length > 0) unavailableDays[profName] = unavailables;
    });

    try {
        // 1. جلب الإعدادات المحفوظة مسبقاً من مسارات الامتحانات
        const res = await fetch('/exams/api/settings');
        let settingsData = {};
        if (res.ok) {
            settingsData = await res.json();
        }

        // 2. تحديث إعدادات المرحلة 5 فقط دون المساس بالباقي
        settingsData.assignOwnerAsGuard = document.getElementById('assign-owner-as-guard-checkbox').checked;
        settingsData.groupSubjects = document.getElementById('group-subjects-checkbox').checked;
        settingsData.maxShifts = document.getElementById('max-shifts-limit').value;
        settingsData.maxLargeHallShifts = document.getElementById('max-large-hall-shifts').value;
        settingsData.guardsLargeHall = document.getElementById('guards-large-hall').value;
        settingsData.guardsMediumHall = document.getElementById('guards-medium-hall').value;
        settingsData.guardsSmallHall = document.getElementById('guards-small-hall').value;
        settingsData.lastDayRestriction = document.getElementById('last_day_restriction').value;
        settingsData.consecutiveMode = document.getElementById('consecutive-mode')?.value || 'exam_days';
        settingsData.largeHallWeight = document.getElementById('large-hall-weight').value;
        settingsData.otherHallWeight = document.getElementById('other-hall-weight').value;
        settingsData.dutyPatterns = dutyPatterns;
        settingsData.unavailableDays = unavailableDays;
        settingsData.professorPartnerships = currentProfessorPartnerships;
        settingsData.exclusiveProfessors = currentExclusiveProfessors;
        settingsData.enableCustomTargets = document.getElementById('enable-custom-targets-checkbox').checked;
        settingsData.customTargetPatterns = customTargetPatterns;
        settingsData.customTargetPatternsBase = customTargetPatternsBase || [];
        const professorTargets = {};
        document.querySelectorAll('#prof-constraints-tbody tr').forEach(tr => {
            const v = tr.querySelector('.target-select')?.value;
            if (v) professorTargets[tr.dataset.profName] = v;
        });
        settingsData.professorTargets = professorTargets;
        currentProfessorTargets = professorTargets;
        const professorReductions = {};
        document.querySelectorAll('#prof-constraints-tbody tr').forEach(tr => {
            const r = readReduction(tr);
            if (r) professorReductions[tr.dataset.profName] = `${r.l}-${r.o}`;
        });
        settingsData.professorReductions = professorReductions;
        settingsData.softWeights = {};
        document.querySelectorAll('.soft-weight').forEach(sel => { settingsData.softWeights[sel.dataset.key] = parseInt(sel.value); });
        settingsData.softPriority = [...document.querySelectorAll('.soft-priority')].filter(cb => cb.checked).map(cb => cb.dataset.key);
        // بداية العمل ونهايته
        const pick = cls => [...document.querySelectorAll('#prof-constraints-tbody tr')]
            .filter(tr => tr.querySelector('.' + cls)?.checked).map(tr => tr.dataset.profName);
        settingsData.noFirstSlotFirstDay = pick('no-first-cb');
        settingsData.noLastSlotLastDay = pick('no-last-cb');
        settingsData.noFirstSlotFirstDaySubject = pick('no-first-subj-cb');
        settingsData.noLastSlotLastDaySubject = pick('no-last-subj-cb');
        settingsData.isolation_groups = currentIsolationGroups;

        // 3. حفظ البيانات المدمجة
        const saveRes = await fetch('/exams/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(settingsData)
        });
        const data = await saveRes.json();
        if(data.success && showMsg) {
            showNotification(data.message || _t('تم حفظ القيود والشروط بنجاح.'), 'success');
        }
        if (data.success) examConditionsDirty = false;
        return !!data.success;
    } catch (e) {
        console.error('خطأ في حفظ القيود:', e);
        if(showMsg) showNotification(_t('حدث خطأ أثناء حفظ القيود.'), 'error');
        return false;
    }
}

// ==================== دوال العزل (تشفير الفترات الاحتياطية) ====================
function addIsolationGroup() {
    const nameInput = document.getElementById('isolation-group-name');
    const name = nameInput.value.trim();
    if(!name) return showNotification(_t('الرجاء إدخال اسم للمجموعة'), 'error');
    
    const selectedLvls = Array.from(document.querySelectorAll('.iso-lvl-chk:checked')).map(cb => cb.value);
    if(selectedLvls.length === 0) return showNotification(_t('يجب اختيار مستوى واحد على الأقل'), 'error');

    currentIsolationGroups[name] = selectedLvls;
    nameInput.value = '';
    document.querySelectorAll('.iso-lvl-chk').forEach(cb => cb.checked = false);
    renderIsolationGroupsList();
}

function renderIsolationGroupsList() {
    const container = document.getElementById('isolation-groups-list');
    if(!container) return;
    container.innerHTML = '';
    
    if (Object.keys(currentIsolationGroups).length === 0) {
        container.innerHTML = `<span style="color: #999; font-size: 13px;">${_t('لا توجد مجموعات مسجلة. (جميع المستويات عبارة عن جوكر حرة).')}</span>`;
        return;
    }

    for (const [gName, gLevels] of Object.entries(currentIsolationGroups)) {
        container.innerHTML += `
            <div style="border: 1px solid #343a40; border-radius: 5px; overflow: hidden; min-width: 220px; background: #fff; box-shadow: 0 1px 3px rgba(0,0,0,0.1);">
                <div style="background: #343a40; color: white; padding: 8px 12px; display: flex; justify-content: space-between; align-items: center;">
                    <strong style="font-size: 14px;">${escHtmlText(gName)}</strong>
                    <button onclick="removeIsolationGroup(${jsArg(gName)})" title="${_t('حذف وفك العزل')}" style="background: none; border: none; color: #ff6b6b; cursor: pointer; font-size: 16px;">✖</button>
                </div>
                <div style="padding: 12px; background: #f8f9fa; font-size: 13px; line-height: 1.8;">
                    ${gLevels.map(l => `<span style="background: #e9ecef; padding: 3px 8px; border-radius: 4px; border: 1px solid #ccc; display: inline-block; margin: 2px;">${l}</span>`).join('')}
                </div>
            </div>
        `;
    }
}

function removeIsolationGroup(name) {
    delete currentIsolationGroups[name];
    renderIsolationGroupsList();
}

// التخفيف مع الأنماط المستهدفة: المخفَّف عنه يأخذ أكثر الأنماط عدداً منقوصاً منه ما اختير من الكبيرة والأخرى،
// والحراسات المنقوصة يجب أن تستوعبها أنماط الباقين
// مربع رأس العمود: يؤشّر على الجميع أو يلغي التأشير
function toggleAllBoundary(cls, checked) {
    document.querySelectorAll('#prof-constraints-tbody .' + cls).forEach(cb => { cb.checked = checked; });
}

// تخفيف أستاذ في جدول القيود: {l: كبيرة، o: أخرى} أو null (لا تخفيف، أو له نمط بالاسم)
function readReduction(tr) {
    const L = tr.querySelector('.reduction-large'), O = tr.querySelector('.reduction-other');
    if (!L || !O || L.disabled) return null;
    const l = parseInt(L.value) || 0, o = parseInt(O.value) || 0;
    return (l || o) ? { l, o } : null;
}

// تخفيفات الجدول: [{l, o} لكل أستاذ مخفَّف عنه]
function currentReductions() {
    return [...document.querySelectorAll('#prof-constraints-tbody tr')].map(readReduction).filter(Boolean);
}

// النمط الأكثر عدداً: منه يُنقص التخفيف (الأول عند التساوي، كما في الخوارزمية)
function basePattern() {
    return customTargetPatterns.length ? customTargetPatterns.reduce((a, b) => (b.count > a.count ? b : a)) : null;
}

let dutyTotalsCache = null;   // {at, promise}: لا نعيد جلب المواد والقاعات مع كل تغيير
function cachedDutyTotals() {
    if (!dutyTotalsCache || Date.now() - dutyTotalsCache.at > 30000) {
        dutyTotalsCache = { at: Date.now(), promise: fetchDutyTotals() };
    }
    return dutyTotalsCache.promise;
}

let reductionHintSeq = 0;
async function renderReductionHint(afterEl) {
    let hint = document.getElementById('reduction-hint');
    if (!hint) {
        hint = document.createElement('div');
        hint.id = 'reduction-hint';
        hint.style.cssText = 'margin-top:8px; font-size:13px; text-align:center; color:#6c5400; background:#fff8e1; border:1px solid #ffe082; border-radius:5px; padding:8px;';
        afterEl.insertAdjacentElement('afterend', hint);
    }
    const seq = ++reductionHintSeq;
    const enabled = !!document.getElementById('enable-custom-targets-checkbox')?.checked;
    const reds = currentReductions();
    if (!enabled || !customTargetPatterns.length) { hint.style.display = 'none'; return; }
    const base = basePattern();
    let lessLarge = 0, lessOther = 0;
    reds.forEach(r => {
        const dl = Math.min(base.large, r.l), dO = Math.min(base.other, r.o);
        lessLarge += dl; lessOther += dO;
    });
    // هل يطابق مجموعُ الأنماط (بعد التخفيف) مجموعَ الحراسات؟
    let totals = null;
    try { totals = await cachedDutyTotals(); } catch (e) { totals = null; }
    if (seq !== reductionHintSeq) return;   // رُسم التنبيه بعد هذا الطلب
    const sumL = customTargetPatterns.reduce((a, p) => a + (parseInt(p.large) || 0) * (parseInt(p.count) || 0), 0) - lessLarge;
    const sumO = customTargetPatterns.reduce((a, p) => a + (parseInt(p.other) || 0) * (parseInt(p.count) || 0), 0) - lessOther;
    const matches = totals && sumL === totals.large && sumO === totals.other;
    let text;
    if (reds.length) {
        text = matches
            ? _t('التخفيف عن أساتذة (عددهم {n}): يُعطى كلٌّ منهم النمط «{p}» منقوصاً منه، والأنماط تطابق مجموع الحراسات.')
            : _t('التخفيف عن أساتذة (عددهم {n}): يُعطى كلٌّ منهم النمط «{p}» منقوصاً منه. فيبقى من الحراسات الكبيرة {l} ومن الأخرى {o}، وتوزّعها الخوارزمية تلقائياً على أنماط الباقين دون تجاوز الحد الأقصى للحراسات، وتذكر في سجل التوليد ما عدّلته.');
    } else if (totals && !matches) {
        text = _t('مجموع الأنماط لا يطابق مجموع الحراسات: كبيرة {sl} من {tl}، وأخرى {so} من {to}.');
    } else { hint.style.display = 'none'; return; }
    text = text.replace('{n}', reds.length).replace('{p}', patternLabel(base)).replace('{l}', lessLarge).replace('{o}', lessOther)
        .replace('{sl}', sumL).replace('{tl}', totals ? totals.large : '?').replace('{so}', sumO).replace('{to}', totals ? totals.other : '?');
    hint.innerHTML = '';
    const span = document.createElement('span');
    span.textContent = text;
    hint.appendChild(span);
    if (totals && !matches) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = _t('🔄 تحديث الأنماط حسب التخفيف');
        btn.style.cssText = 'margin-right:8px; margin-left:8px; background:#3f51b5; color:#fff; border:none; padding:5px 12px; border-radius:4px; cursor:pointer;';
        btn.onclick = () => updatePatternsFromTotals(totals);
        hint.appendChild(btn);
    }
    hint.style.display = 'block';
}

// زر «تحديث الأنماط»: يصحح الخادمُ الأنماط بالدالة نفسها التي يستعملها التوليد، ثم يُعاد رسم الجدول
async function updatePatternsFromTotals(totals) {
    const professorTargets = {}, professorReductions = {}, professors = [];
    document.querySelectorAll('#prof-constraints-tbody tr').forEach(tr => {
        professors.push(tr.dataset.profName);
        const v = tr.querySelector('.target-select')?.value;
        if (v) professorTargets[tr.dataset.profName] = v;
        const r = readReduction(tr);
        if (r) professorReductions[tr.dataset.profName] = `${r.l}-${r.o}`;
    });
    try {
        const res = await fetch('/exams/api/adjust-target-patterns', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                // يُصحَّح دائماً من أنماط المستخدم نفسه، فإلغاء التخفيف يعيدها كما كانت
                customTargetPatterns: customTargetPatternsBase || customTargetPatterns,
                professorTargets, professorReductions, professors,
                maxShifts: document.getElementById('max-shifts-limit').value,
                maxLargeHallShifts: document.getElementById('max-large-hall-shifts').value,
                largeHallWeight: document.getElementById('large-hall-weight').value,
                otherHallWeight: document.getElementById('other-hall-weight').value,
                totalLarge: totals.large, totalOther: totals.other
            })
        });
        const data = await res.json();
        if (!data.success) throw new Error(data.message || '');
        const base = customTargetPatternsBase || customTargetPatterns.map(p => ({ ...p }));
        customTargetPatterns = data.patterns;
        const same = JSON.stringify(base.map(p => [patternKey(p), p.count]).sort()) ===
                     JSON.stringify(customTargetPatterns.map(p => [patternKey(p), p.count]).sort());
        customTargetPatternsBase = same ? null : base;
        examConditionsDirty = true;
        refreshTargetSelects();
        renderCustomTargetsTable();
        showNotification(data.matches ? _t('حُدِّثت الأنماط المستهدفة لتطابق مجموع الحراسات. تُحفظ مع القيود.')
                                      : _t('تعذّر تعديل الأنماط دون تجاوز الحد الأقصى للحراسات.'), data.matches ? 'success' : 'error');
    } catch (e) {
        console.error(e);
        showNotification(_t('حدث خطأ أثناء تحديث الأنماط.'), 'error');
    }
}

// مربع «تقديم القيود المرنة كلها على الانحراف»: يؤشّر على الكل أو يلغيه، ويتبع المربعات الفردية
function syncSoftPriorityAll() {
    const all = document.getElementById('soft-priority-all');
    const boxes = [...document.querySelectorAll('.soft-priority')];
    if (all) all.checked = boxes.length > 0 && boxes.every(cb => cb.checked);
}
document.addEventListener('change', e => {
    if (e.target && e.target.id === 'soft-priority-all') {
        document.querySelectorAll('.soft-priority').forEach(cb => { cb.checked = e.target.checked; });
    } else if (e.target && e.target.classList && e.target.classList.contains('soft-priority')) {
        syncSoftPriorityAll();
    }
}, true);
