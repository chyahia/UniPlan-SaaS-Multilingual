let scheduleStructure = []; // سيحفظ كل الهيكل هنا
let cachedLevelsForStruct = [];
let cachedHallsForStruct = [];
let activeDayId = null;
let structureLoaded = false; // يصبح true بعد جلب الهيكل من الخادم، فلا يُحفظ هيكل فارغ لم يُحمَّل
// تعديلات لم تُحفظ: فتح التبويب من جديد لا يعيد التحميل من الخادم فوقها
let structureDirty = false;
document.addEventListener('DOMContentLoaded', () => {
    const tab = document.getElementById('tab-4');
    if (!tab) return;
    ['change', 'input', 'click'].forEach(ev => tab.addEventListener(ev, e => {
        if (structureLoaded && (ev !== 'click' || e.target.closest('button'))) structureDirty = true;
    }));
});

// توليد مُعرّف عشوائي فريد
const genId = () => 'id_' + Math.random().toString(36).substr(2, 9);

// جلب البيانات الأساسية عند فتح التبويب
function initStructureData() {
    if (structureLoaded && structureDirty) return;
    fetch('/api/levels').then(res => res.json()).then(data => cachedLevelsForStruct = data);
    fetch('/api/halls').then(res => res.json()).then(data => cachedHallsForStruct = data);
    fetch('/api/structure').then(res => res.json()).then(data => {
        scheduleStructure = data || [];
        structureLoaded = true;
        structureDirty = false;
        if(scheduleStructure.length > 0) activeDayId = scheduleStructure[0].id;
        renderStructure();
    });
}

// ================= إدارة الأيام =================
// متغيرات لتتبع حالة نافذة الأيام
let dayModalAction = null; 
let targetDayIdForDuplicate = null;

// ================= إدارة الأيام (بالقائمة المنسدلة) =================

// فتح نافذة اختيار اليوم للإضافة
function addDay() {
    dayModalAction = 'add';
    document.getElementById('day-modal').style.display = 'flex';
    document.getElementById('day-modal-title').innerText = _t('إضافة يوم جديد');
}

// فتح نافذة اختيار اليوم للتكرار
function duplicateDay(dayId) {
    dayModalAction = 'duplicate';
    targetDayIdForDuplicate = dayId;
    document.getElementById('day-modal').style.display = 'flex';
    document.getElementById('day-modal-title').innerText = _t('تكرار اليوم (اختر اليوم الجديد)');
}

// إغلاق النافذة
function closeDayModal() {
    document.getElementById('day-modal').style.display = 'none';
}

// ترتيب أيام الأسبوع: الخوارزمية تعتمد ترتيب الأيام في الهيكل (الأيام المتتالية، آخر يوم، البدء والإنهاء)،
// فاليوم المضاف لاحقاً يأخذ مكانه في الأسبوع لا آخر القائمة
const WEEK_ORDER = ['السبت', 'الأحد', 'الإثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة'];
function sortDays() {
    const rank = n => { const i = WEEK_ORDER.indexOf(n); return i < 0 ? 99 : i; };
    scheduleStructure.sort((a, b) => rank(a.name) - rank(b.name));
}

// تأكيد اختيار اليوم من القائمة المنسدلة
function confirmDaySelection() {
    const selectedDayName = document.getElementById('selected-day').value;
    // يومان بالاسم نفسه يجعلان الخوارزمية تخلط بينهما
    if (scheduleStructure.some(d => d.name === selectedDayName)) {
        alert(_t('هذا اليوم موجود مسبقاً في الهيكل.'));
        return;
    }

    if (dayModalAction === 'add') {
        // إضافة يوم جديد فارغ
        const newDay = { id: genId(), name: selectedDayName, slots: [] };
        scheduleStructure.push(newDay);
        activeDayId = newDay.id;

    } else if (dayModalAction === 'duplicate') {
        // نسخ اليوم المختار مع تغيير المعرّفات واسم اليوم
        const dayToCopy = scheduleStructure.find(d => d.id === targetDayIdForDuplicate);
        if (dayToCopy) {
            const newDay = JSON.parse(JSON.stringify(dayToCopy)); // نسخ عميق
            newDay.id = genId();
            newDay.name = selectedDayName;
            
            // تحديث معرّفات الفترات والقيود حتى لا تتداخل مع اليوم الأصلي
            newDay.slots.forEach(slot => {
                slot.id = genId();
                slot.constraints.forEach(c => c.id = genId());
            });
            
            scheduleStructure.push(newDay);
            activeDayId = newDay.id;
        }
    }

    sortDays();
    closeDayModal(); // إخفاء النافذة
    renderStructure(); // إعادة رسم الواجهة
}

function deleteDay(dayId) {
    if(!confirm(_t('هل أنت متأكد من حذف هذا اليوم بالكامل؟'))) return;
    scheduleStructure = scheduleStructure.filter(d => d.id !== dayId);
    if(scheduleStructure.length > 0) activeDayId = scheduleStructure[0].id;
    else activeDayId = null;
    renderStructure();
}
// ================= نهاية إدارة الأيام =================

// ================= إدارة الفترات والقيود =================
function addSlot(dayId) {
    const day = scheduleStructure.find(d => d.id === dayId);
    day.slots.push({ id: genId(), start: "08:00", end: "09:30", constraints: [] });
    renderStructure();
}

function deleteSlot(dayId, slotId) {
    const day = scheduleStructure.find(d => d.id === dayId);
    day.slots = day.slots.filter(s => s.id !== slotId);
    renderStructure();
}

function addConstraint(dayId, slotId) {
    const day = scheduleStructure.find(d => d.id === dayId);
    const slot = day.slots.find(s => s.id === slotId);
    slot.constraints.push({ 
        id: genId(), 
        room_rule: "all", 
        specific_halls: [], 
        levels: [] 
    });
    renderStructure();
}

function deleteConstraint(dayId, slotId, constraintId) {
    const day = scheduleStructure.find(d => d.id === dayId);
    const slot = day.slots.find(s => s.id === slotId);
    slot.constraints = slot.constraints.filter(c => c.id !== constraintId);
    renderStructure();
}

// ================= تحديث البيانات في المصفوفة عند التعديل =================
function updateSlotTime(dayId, slotId, field, value) {
    const slot = scheduleStructure.find(d => d.id === dayId).slots.find(s => s.id === slotId);
    slot[field] = value;
}

function updateConstraintRule(dayId, slotId, constraintId, value) {
    const constraint = scheduleStructure.find(d => d.id === dayId).slots.find(s => s.id === slotId).constraints.find(c => c.id === constraintId);
    constraint.room_rule = value;
    renderStructure(); // إعادة الرسم لإظهار/إخفاء قائمة المدرجات المحددة
}

function toggleConstraintLevel(dayId, slotId, constraintId, levelName, isChecked) {
    const constraint = scheduleStructure.find(d => d.id === dayId).slots.find(s => s.id === slotId).constraints.find(c => c.id === constraintId);
    if(isChecked) constraint.levels.push(levelName);
    else constraint.levels = constraint.levels.filter(l => l !== levelName);
}

function toggleConstraintHall(dayId, slotId, constraintId, hallName, isChecked) {
    const constraint = scheduleStructure.find(d => d.id === dayId).slots.find(s => s.id === slotId).constraints.find(c => c.id === constraintId);
    if(isChecked) constraint.specific_halls.push(hallName);
    else constraint.specific_halls = constraint.specific_halls.filter(h => h !== hallName);
}

// ✨ محرك ترجمة الأيام الديناميكي للواجهة ✨
function getTranslatedDayName(dayName) {
    const lang = document.documentElement.lang || 'ar'; // جلب لغة الصفحة الحالية
    
    if (lang === 'en') {
        const enMap = {
            'السبت': 'Saturday', 'الأحد': 'Sunday', 'الإثنين': 'Monday', 
            'الثلاثاء': 'Tuesday', 'الأربعاء': 'Wednesday', 'الخميس': 'Thursday', 'الجمعة': 'Friday'
        };
        return enMap[dayName] || dayName;
    } else if (lang === 'fr') {
        const frMap = {
            'السبت': 'Samedi', 'الأحد': 'Dimanche', 'الإثنين': 'Lundi', 
            'الثلاثاء': 'Mardi', 'الأربعاء': 'Mercredi', 'الخميس': 'Jeudi', 'الجمعة': 'Vendredi'
        };
        return frMap[dayName] || dayName;
    }
    
    return dayName; // العودة للعربية كوضع افتراضي
}

// ================= رسم الواجهة (Rendering) =================
function renderStructure() {
    const tabsContainer = document.getElementById('days-tabs-container');
    const contentContainer = document.getElementById('days-content-container');
    
    tabsContainer.innerHTML = '';
    contentContainer.innerHTML = '';

    scheduleStructure.forEach(day => {
        // إنشاء التبويب العلوي
        const isActive = day.id === activeDayId;
        tabsContainer.innerHTML += `<div class="day-tab ${isActive ? 'active' : ''}" onclick="activeDayId='${day.id}'; renderStructure();">${getTranslatedDayName(day.name)}</div>`;
        
        // إنشاء محتوى اليوم
        if (isActive) {
            let dayHtml = `<div class="day-content active">
                <div class="day-actions">
                    <button onclick="duplicateDay('${day.id}')" style="padding: 5px; cursor:pointer;">${_t("🔂 تكرار هذا اليوم")}</button>
                    <button onclick="deleteDay('${day.id}')" style="padding: 5px; color: red; cursor:pointer;">${_t("❌ حذف اليوم")}</button>
                </div>`;
            
            day.slots.forEach(slot => {
                dayHtml += `
                <div class="time-slot">
                    <div class="slot-header">
                        <span>${_t("من:")}</span> <input type="time" value="${slot.start}" onchange="updateSlotTime('${day.id}', '${slot.id}', 'start', this.value)">
                        <span>${_t("إلى:")}</span> <input type="time" value="${slot.end}" onchange="updateSlotTime('${day.id}', '${slot.id}', 'end', this.value)">
                        <button onclick="deleteSlot('${day.id}', '${slot.id}')" style="margin-inline-end:auto; color:red; cursor:pointer;">${_t("حذف الفترة")}</button>
                    </div>
                    <div class="slot-body">
                        <button onclick="addConstraint('${day.id}', '${slot.id}')" style="margin-bottom:10px; cursor:pointer;">${_t("➕ إضافة قيد")}</button>
                `;

                slot.constraints.forEach(c => {
                    dayHtml += `<div class="constraint-box">
                        <div style="display:flex; gap:10px; margin-bottom:10px;">
                            <label><strong>${_t("نوع القاعة المتاحة:")}</strong></label>
                            <select onchange="updateConstraintRule('${day.id}', '${slot.id}', '${c.id}', this.value)" style="padding:5px;">
                                <option value="all" ${c.room_rule === 'all' ? 'selected' : ''}>${_t("جميع المدرجات والقاعات متاحة")}</option>
                                <option value="regular" ${c.room_rule === 'regular' ? 'selected' : ''}>${_t("القاعات العادية فقط")}</option>
                                <option value="specific" ${c.room_rule === 'specific' ? 'selected' : ''}>${_t("المدرجات المحددة")}</option>
                                <option value="none" ${c.room_rule === 'none' ? 'selected' : ''}>${_t("لا توجد أي قاعة")}</option>
                            </select>
                            <button onclick="deleteConstraint('${day.id}', '${slot.id}', '${c.id}')" style="margin-inline-end:auto; color:red; cursor:pointer; background:none; border:none;">${_t("حذف القيد ❌")}</button>
                        </div>`;
                    
                    // إظهار المدرجات المحددة فقط إذا تم اختيار "المدرجات المحددة"
                    if(c.room_rule === 'specific') {
                        dayHtml += `<div class="halls-dropdown" style="display:block;">
                            <strong>${_t("اختر المدرجات:")}</strong><br>`;
                        cachedHallsForStruct.forEach(hall => {
                            const checked = c.specific_halls.includes(hall.name) ? 'checked' : '';
                            // تم استخدام margin-inline-start بدلاً من margin-left لضمان التوافق مع LTR/RTL
                            dayHtml += `<label style="margin-inline-start:10px;"><input type="checkbox" ${checked} onchange="toggleConstraintHall('${day.id}', '${slot.id}', '${c.id}', ${jsArg(hall.name)}, this.checked)"> ${escHtmlText(hall.name)}</label>`;
                        });
                        dayHtml += `</div>`;
                    }

                    // قائمة المستويات
                    dayHtml += `<div class="levels-grid">`;
                    cachedLevelsForStruct.forEach(lvl => {
                        const checked = c.levels.includes(lvl) ? 'checked' : '';
                        dayHtml += `<label><input type="checkbox" ${checked} onchange="toggleConstraintLevel('${day.id}', '${slot.id}', '${c.id}', ${jsArg(lvl)}, this.checked)"> ${escHtmlText(lvl)}</label>`;
                    });
                    dayHtml += `</div></div>`; // إغلاق constraint-box
                });

                dayHtml += `</div></div>`; // إغلاق slot-body و time-slot
            });
            dayHtml += `<button onclick="addSlot('${day.id}')" style="display: block; width: 100%; margin-top: 15px; padding: 10px; background: #34495e; color: white; border: none; border-radius: 4px; cursor: pointer; font-weight: bold;">${_t("➕ إضافة فترة زمنية جديدة هنا")}</button>`;
            dayHtml += `</div>`; // إغلاق day-content
            contentContainer.innerHTML += dayHtml;
        }
    });
}

// حفظ الهيكل النهائي في الخادم
// silent: للحفظ الشامل من الزر العلوي (دون رسائل). تعيد true عند النجاح.
function saveStructure(silent = false) {
    if (!structureLoaded) return Promise.resolve(true); // لم يُفتح التبويب، فلا تعديل يُحفظ
    // الفترات تُرتَّب حسب وقت بدايتها (الخوارزمية تعتمد ترتيبها)، والفترة التي تنتهي قبل أن تبدأ تُرفض
    for (const day of scheduleStructure) {
        if (day.slots.some(s => s.start && s.end && s.end <= s.start)) {
            alert(_t('وقت نهاية الفترة يجب أن يكون بعد وقت بدايتها:') + ' ' + getTranslatedDayName(day.name));
            return Promise.resolve(false);
        }
        day.slots.sort((a, b) => String(a.start).localeCompare(String(b.start)));
    }
    sortDays();
    renderStructure();
    return fetch('/api/structure', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(scheduleStructure)
    }).then(res => res.json()).then(data => {
        if (!silent) alert(data.success ? _t('تم حفظ الهيكل الزمني بنجاح!') : _t('حدث خطأ أثناء الاتصال بالخادم.'));
        if (data.success) structureDirty = false;
        return !!data.success;
    }).catch(() => {
        if (!silent) alert(_t('حدث خطأ أثناء الاتصال بالخادم.'));
        return false;
    });
}