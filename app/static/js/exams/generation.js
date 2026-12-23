let lastGeneratedSchedule = null;
let lastGenerationData = null;   // آخر نتيجة كاملة (للتقرير)
let eventSource = null;
let workloadChartInstance = null;

function startGeneration() {
    // 🌟 التعديل: جمع الخوارزميات المؤشر عليها بالترتيب
    const selectedAlgos = [];
    if(document.getElementById('chk-unified').checked) selectedAlgos.push('unified');
    if(document.getElementById('chk-lns').checked) selectedAlgos.push('lns');
    if(document.getElementById('chk-vns').checked) selectedAlgos.push('vns');
    

    if(selectedAlgos.length === 0) {
        showNotification(_t('الرجاء اختيار خوارزمية واحدة على الأقل!'), 'error');
        return;
    }

    const logBox = document.getElementById('live-log-box');
    const btnStart = document.getElementById('btn-start-gen');
    const btnStop = document.getElementById('btn-stop-gen');
    const resultsArea = document.getElementById('generation-results-area');

    const payload = {
        algorithms: selectedAlgos,
        params: {
            unifiedIter: document.getElementById('unified-iter').value,
            unifiedDestroy: document.getElementById('unified-destroy').value,
            lnsIter: document.getElementById('lns-iter').value,
            lnsDestroy: document.getElementById('lns-destroy').value,
            vnsIter: document.getElementById('vns-iter').value,
            vnsK: document.getElementById('vns-k').value,
            allowPinnedSwap: !!document.getElementById('allow-pinned-swap')?.checked,
            attempts: Math.max(1, Math.min(10, parseInt(document.getElementById('gen-attempts')?.value) || 1))
        }
    };
    
    logBox.innerHTML = '';
    resultsArea.style.display = 'none';
    btnStart.style.display = 'none';
    btnStop.style.display = 'block';
    btnStop.textContent = _t('🛑 إيقاف الخوارزمية');   // كان يبقى «جاري الإيقاف...» من المرة السابقة

    fetch('/exams/api/generate-schedule', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    }).then(async res => {
        // رفض الخادم (غير «توليد يعمل مسبقاً» الذي نتصل به): نعرض السبب بدل رسالة «انقطع الاتصال»
        const data = await res.json().catch(() => ({}));
        if (!res.ok && !data.running) {
            showNotification(data.error || _t('حدث خطأ في الاتصال بالخادم.'), 'error');
            btnStart.style.display = 'block';
            btnStop.style.display = 'none';
            return;
        }
        if (eventSource) eventSource.close();
        eventSource = new EventSource('/exams/api/stream-logs');

        eventSource.onmessage = function(event) {
            if (event.data.startsWith("PROGRESS:")) return; 
            
            if (event.data.startsWith("DONE:")) {
                eventSource.close();
                btnStart.style.display = 'block';
                btnStop.style.display = 'none';
                
                const jsonStr = event.data.substring(5);
                try {
                    const data = JSON.parse(jsonStr);
                    if (data.success) {
                        logBox.innerHTML += `<br><span style="color:#28a745; font-weight:bold;">${_t('[System] تم استلام الجدول النهائي ورسمه بنجاح!')}</span><br>`;
                        showGenerationResult(data);
                    } else {
                        logBox.innerHTML += `<br><span style="color:red;">[Error] ${data.message}</span><br>`;
                    }
                } catch(e) {
                    logBox.innerHTML += `<br><span style="color:red;">${_t('فشل في قراءة البيانات النهائية.')}</span><br>`;
                }
                logBox.scrollTop = logBox.scrollHeight;
                return;
            }
            
            // السجل نص لا شيفرة (فيه أسماء أساتذة ومواد)، والإضافة دون إعادة بناء الصندوق كله
            logBox.insertAdjacentText('beforeend', event.data);
            logBox.insertAdjacentHTML('beforeend', '<br>');
            logBox.scrollTop = logBox.scrollHeight;
        };

        eventSource.onerror = function() {
            logBox.innerHTML += `<br><span style="color:red;">${_t('[Network] انقطع الاتصال بمحرك التوليد.')}</span><br>`;
            eventSource.close();
            btnStart.style.display = 'block';
            btnStop.style.display = 'none';
        };
    });
}

function stopGeneration() {
    fetch('/exams/api/stop-generation', { method: 'POST' }).then(() => {
        document.getElementById('btn-stop-gen').textContent = _t("جاري الإيقاف...");
    });
}

// ==========================================
// 📊 رسم جداول الامتحانات
// ==========================================
function renderScheduleTables(schedule) {
    document.getElementById('export-schedule-word-button').onclick = exportScheduleWord;
    document.getElementById('export-prof-word-button').onclick = exportProfScheduleWord;
    document.getElementById('export-prof-anonymous-word-button').onclick = exportProfScheduleAnonymous;

    const tablesContainer = document.getElementById('schedule-tables-container');
    tablesContainer.innerHTML = '';

    try {
        let allExams = [];
        const allDates = Object.keys(schedule).sort();
        const allLevels = new Set();
        const allTimes = new Set();

        allDates.forEach(date => {
            Object.keys(schedule[date]).sort().forEach(time => {
                allTimes.add(time);
                schedule[date][time].forEach(exam => {
                    allExams.push({ ...exam, date, time });
                    allLevels.add(exam.level);
                });
            });
        });

        const sortedLevels = [...allLevels].sort();
        const sortedTimes = [...allTimes].sort();
        const dayNames = [_t("الأحد"), _t("الاثنين"), _t("الثلاثاء"), _t("الأربعاء"), _t("الخميس"), _t("الجمعة"), _t("السبت")];

        sortedLevels.forEach(level => {
            const levelExams = allExams.filter(exam => exam.level === level);
            if (levelExams.length === 0) return;

            const levelContainer = document.createElement('div');
            levelContainer.className = 'level-schedule-container';
            levelContainer.innerHTML = `<h4 class="level-schedule-title" style="background: #3f51b5; color: white; padding: 10px; border-radius: 4px 4px 0 0; margin: 0;">${_t('جدول امتحانات: ')}${level}</h4>`;

            const table = document.createElement('table');
            table.className = 'results-grid-table';
            
            const thead = table.createTHead();
            const headerRow = thead.insertRow();
            headerRow.innerHTML = `<th style="background:#f1f1f1; padding:10px; border:1px solid #ccc; width:100px;">${_t('الفترة / اليوم')}</th>`;
            allDates.forEach(dateStr => {
                const dateObj = new Date(dateStr);
                const utcDate = new Date(dateObj.valueOf() + dateObj.getTimezoneOffset() * 60000);
                const dayName = dayNames[utcDate.getDay()];
                headerRow.innerHTML += `<th style="background:#f1f1f1; padding:10px; border:1px solid #ccc;">${dayName}<br>${dateStr}</th>`;
            });

            const tbody = table.createTBody();
            sortedTimes.forEach(time => {
                const row = tbody.insertRow();
                row.insertCell().innerHTML = `<strong style="display:block; text-align:center; padding:10px; background:#f9f9f9; border:1px solid #ccc;">${time}</strong>`;

                allDates.forEach(date => {
                    const cell = row.insertCell();
                    cell.style.border = '1px solid #ccc';
                    cell.style.padding = '10px';
                    cell.style.verticalAlign = 'top';
                    cell.style.background = '#fff';

                    const exam = levelExams.find(ex => ex.date === date && ex.time === time);
                    
                    if (exam) {
                        let guardsCopy = [...(exam.guards || [])];
                        let guardOffset = 0;   // موضع الحارس في قائمة حراس الامتحان (يحدد قاعته)
                        const hallGuards = (lastGenerationData && lastGenerationData.hall_guards) || { كبيرة: 4, متوسطة: 2, صغيرة: 1 };
                        const hallsByType = { كبيرة: [], متوسطة: [], صغيرة: [] };
                        (exam.halls || []).forEach(h => {
                            if(hallsByType[h.type] !== undefined) hallsByType[h.type].push(h.name);
                        });

                        let hallHtml = '';
                        const processHalls = (type, title, guardsPerHall) => {
                            if (hallsByType[type].length > 0) {
                                const names = hallsByType[type].join(', ');
                                const count = guardsPerHall * hallsByType[type].length;
                                const typeGuards = guardsCopy.splice(0, count);
                                const start = guardOffset;
                                guardOffset += typeGuards.length;
                                // النقر على الحارس (أو على «نقص!») يفتح نافذة الاستبدال
                                const clickable = exam.uuid ? ` class="guard-chip" data-uuid="${escHtml(exam.uuid)}" data-index="IDX" title="${escHtml(_t('انقر لاستبدال الحارس'))}" style="cursor:pointer; ` : ` style="`;

                                const styledGuards = typeGuards.map((guard, k) => {
                                    const attrs = clickable.replace('IDX', start + k);
                                    if (guard.includes('**نقص**')) return `<span${attrs}color:#dc3545; font-weight:bold; background:#ffeeba; padding:2px 4px; border-radius:3px;">${_t('نقص!')}</span>`;
                                    return `<span${attrs}display:inline-block; background:#e8f5e9; border:1px solid #c8e6c9; padding:2px 5px; border-radius:3px; margin:2px 0; font-size:13px;">${escHtml(guard)}</span>`;
                                }).join(' ');

                                return `<div style="margin-top:8px; padding-top:8px; border-top:1px dashed #eee;">
                                    <span style="color:#666; font-size:12px; font-weight:bold;">${title}: ${names}</span>
                                    <div style="margin-top:4px;">${styledGuards}</div>
                                </div>`;
                            }
                            return '';
                        };
                        
                        hallHtml += processHalls('كبيرة', _t('كبيرة'), hallGuards['كبيرة']);
                        hallHtml += processHalls('متوسطة', _t('متوسطة'), hallGuards['متوسطة']);
                        hallHtml += processHalls('صغيرة', _t('صغيرة'), hallGuards['صغيرة']);

                        cell.innerHTML = `
                            <div style="font-weight:bold; color:#1976d2; font-size:15px; margin-bottom:5px;">${exam.subject}</div>
                            <div style="font-size:13px; color:#555; margin-bottom:5px;">${_t('أستاذ المادة: ')}<strong>${exam.professor}</strong></div>
                            <div>${hallHtml}</div>
                        `;
                    } else {
                        cell.innerHTML = `<div style="color:#ccc; text-align:center; padding:20px;">${_t('- فراغ -')}</div>`;
                    }
                });
            });
            
            levelContainer.appendChild(table);
            levelContainer.style.marginBottom = "40px";
            tablesContainer.appendChild(levelContainer);
        });
        tablesContainer.onclick = (e) => {
            const chip = e.target.closest('.guard-chip');
            if (chip) openReplaceGuard(chip.dataset.uuid, Number(chip.dataset.index));
        };
    } catch (e) {
        console.error("خطأ فادح في دالة renderScheduleTables:", e);
        tablesContainer.innerHTML = `<p style="color:red; font-weight:bold;">${_t('فشل عرض النتائج بسبب خطأ. راجع الـ Console.')}</p>`;
    }
}

// دوال تصدير مؤقتة لمنع توقف السكربت 
function exportSchedule() { showNotification(_t("سيتم برمجة التصدير إلى Excel قريباً!"), "success"); }
function exportProfSchedule() { showNotification(_t("سيتم برمجة تصدير جداول الأساتذة قريباً!"), "success"); }

// ==========================================
// 📊 رسم لوحة الإحصائيات
// ==========================================
function displayStatsDashboard(stats) {
    const container = document.getElementById('stats-dashboard');
    const containerWrapper = document.getElementById('stats-dashboard-container');
    if (!container || !stats) return;

    let dashboardHTML = `
        <div class="stat-card">
            <h4>${_t('إجمالي الحصص الموزعة')}</h4>
            <p>${stats.total_duties}</p>
            <div class="sub-stat">${_t('كبيرة: ')}${stats.total_large_duties}${_t(' | أخرى: ')}${stats.total_other_duties}</div>
        </div>
        <div class="stat-card">
            <h4>${_t('متوسط الحصص لكل أستاذ')}</h4>
            <p>${stats.avg_duties_per_prof.toFixed(2)}</p>
        </div>
        <div class="stat-card">
            <h4>${_t('اليوم الأكثر ازدحاماً')}</h4>
            <p>${stats.busiest_day.date}</p>
            <div class="sub-stat">${_t('بمجموع ')}${stats.busiest_day.duties}${_t(' حصص حراسة')}</div>
        </div>
        <div class="stat-card">
            <h4>${_t('أكثر 3 أساتذة عملاً 📈')}</h4>
            <ul>${stats.most_burdened_profs.map(p => `<li>${p.name}: <b>${p.workload}</b> ${_t(' نقطة')}</li>`).join('')}</ul>
        </div>
         <div class="stat-card">
            <h4>${_t('أقل 3 أساتذة عملاً 📉')}</h4>
            <ul>${stats.least_burdened_profs.map(p => `<li>${p.name}: <b>${p.workload}</b> ${_t(' نقطة')}</li>`).join('')}</ul>
        </div>
    `;

    const hasGuardShortages = stats.shortage_reports && stats.shortage_reports.length > 0;
    const hasUnscheduledSubjects = stats.unscheduled_subjects_report && stats.unscheduled_subjects_report.length > 0;

    let reportContentHTML = '';
    let reportCardClass = 'stat-card'; 

    if (hasGuardShortages || hasUnscheduledSubjects) {
        reportCardClass = 'stat-card shortage-report'; 
        
        if (hasUnscheduledSubjects) {
            const subjectItems = stats.unscheduled_subjects_report.map(item => `<li>${item}</li>`).join('');
            reportContentHTML += `
                <div style="margin-bottom: 10px;">
                    <h5 style="margin: 0 0 5px 0; color: #dc3545;">${_t('❌ مواد لم تتم جدولتها (')}${stats.unscheduled_subjects_report.length}${_t(')')}</h5>
                    <ul style="color: #dc3545; padding-right: 15px; margin: 0; text-align: right;">${subjectItems}</ul>
                </div>
            `;
        }

        if (hasGuardShortages) {
            const guardItems = stats.shortage_reports.map(item => `<li>${item}</li>`).join('');
            reportContentHTML += `
                <div>
                    <h5 style="margin: 0 0 5px 0; color: #856404;">${_t('⚠️ نقص في الحراسة (')}${stats.shortage_reports.length}${_t(')')}</h5>
                    <ul style="color: #856404; padding-right: 15px; margin: 0; text-align: right;">${guardItems}</ul>
                </div>
            `;
        }
    } else {
        reportContentHTML = `<p style="font-size:16px; margin-top:20px; color:#28a745; font-weight:bold;">${_t('✅ الجدول مكتمل ومثالي!')}</p>`;
    }

    dashboardHTML += `
        <div class="${reportCardClass}" style="${(!hasGuardShortages && !hasUnscheduledSubjects) ? 'background:#e8f5e9; border-color:#c3e6cb;' : ''}">
            <h4 style="${(!hasGuardShortages && !hasUnscheduledSubjects) ? 'color:#28a745;' : 'color:#856404;'}">${_t('تقارير الملاحظات والنقص')}</h4>
            ${reportContentHTML}
        </div>
    `;

    container.innerHTML = dashboardHTML;
    containerWrapper.style.display = 'block';
}

function displayWorkloadChart(chartData) {
    const chartContainer = document.getElementById('chart-container');
    if(chartContainer) chartContainer.style.display = 'block';

    const ctx = document.getElementById('workload-chart').getContext('2d');

    if (workloadChartInstance) {
        workloadChartInstance.destroy();
    }

    workloadChartInstance = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: chartData.labels,
            datasets: chartData.datasets
        },
        options: {
            responsive: true,
            maintainAspectRatio: false, 
            scales: {
                x: { stacked: true },
                y: { 
                    stacked: true, 
                    beginAtZero: true, 
                    ticks: { stepSize: 1 } 
                }
            },
            plugins: {
                legend: { position: 'top' }
            }
        }
    });
}

// ==========================================
// 📥 دوال تصدير جداول Word الثلاثة (محدثة بدعم اللغات)
// ==========================================

async function exportScheduleWord() {
    if (!lastGeneratedSchedule) { alert(_t("يرجى إنشاء جدول أولاً قبل التصدير.")); return; }
    
    const button = document.getElementById('export-schedule-word-button');
    button.disabled = true; button.textContent = _t('جاري التصدير...');
    
    const lang = (document.documentElement.lang || 'ar');
    let fileName = lang === 'en' ? 'Exams_Schedule.docx' : (lang === 'fr' ? 'Emplois_Examens.docx' : 'جداول_الامتحانات.docx');

    try {
        const response = await fetch(`/exams/api/export/word/all-exams?lang=${lang}`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(lastGeneratedSchedule)
        });
        if (!response.ok) throw new Error(_t('فشل التصدير من الخادم'));

        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.style.display = 'none'; a.href = url; a.download = fileName;
        document.body.appendChild(a); a.click();
        window.URL.revokeObjectURL(url); document.body.removeChild(a);
    } catch (err) { alert(_t('حدث خطأ أثناء تصدير الملف.')); console.error(err); } 
    finally { button.disabled = false; button.textContent = _t('تصدير الامتحانات (Word)'); }
}

// ==========================================
// 📑 تقرير الجودة (HTML مستقل): الملخص، الأخطاء الصارمة والنقص، الملاحظات المرنة،
// تقرير التوازن (جدولاً)، والرسم البياني (صورة مضمَّنة في الملف)
// ==========================================
function exportQualityReport() {
    const data = lastGenerationData;
    if (!data || !data.schedule) { alert(_t("يرجى إنشاء جدول أولاً قبل التصدير.")); return; }
    const esc = v => String(v ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
    const lang = document.documentElement.lang || 'ar';
    const dir = lang === 'ar' ? 'rtl' : 'ltr';
    const stats = data.stats || {};
    const strict = (data.violations && data.violations.strict) || [];
    const soft = (data.violations && data.violations.soft) || [];
    const shortages = stats.shortage_reports || [];
    const unscheduled = stats.unscheduled_subjects_report || [];
    const list = (items, okText) => items.length
        ? `<ul>${items.map(i => `<li>${esc(i)}</li>`).join('')}</ul>`
        : `<p class="ok">${esc(okText)}</p>`;
    const balance = document.getElementById('balance-report-area')?.innerHTML || '';
    let chartImg = '';
    try { if (workloadChartInstance) chartImg = workloadChartInstance.toBase64Image('image/png', 1); } catch (e) { /* لا رسم */ }
    const now = new Date();
    const stamp = now.toLocaleString(lang === 'ar' ? 'ar-DZ' : lang);
    const title = _t('تقرير جودة جدول الحراسة');

    const html = `<!DOCTYPE html>
<html lang="${lang}" dir="${dir}"><head><meta charset="UTF-8"><title>${esc(title)}</title>
<style>
 body{font-family:'Segoe UI',Tahoma,Arial,sans-serif;max-width:1000px;margin:24px auto;padding:0 18px;color:#2d3436;line-height:1.7}
 h1{color:#3f51b5;border-bottom:3px solid #3f51b5;padding-bottom:6px;margin-bottom:4px}
 .meta{color:#777;margin-bottom:18px}
 h2{font-size:19px;margin:26px 0 8px;padding:6px 10px;border-radius:5px}
 h2.red{background:#ffebee;color:#c62828} h2.orange{background:#fff8e1;color:#e65100} h2.blue{background:#e8eaf6;color:#283593}
 table.sum{border-collapse:collapse;width:100%} table.sum td{border:1px solid #ddd;padding:8px 12px}
 table.sum td:first-child{width:60%;background:#fafafa}
 .ok{color:#2e7d32;font-weight:bold} li{margin:3px 0}
 img.chart{max-width:100%;border:1px solid #ddd;border-radius:6px}
 @media print{body{margin:0}}
</style></head><body>
<h1>📑 ${esc(title)}</h1>
<div class="meta">${esc(_t('تاريخ التصدير:'))} ${esc(stamp)}</div>
<h2 class="blue">${esc(_t('الملخص'))}</h2>
<table class="sum">
 <tr><td>${esc(_t('مواد لم تتم جدولتها'))}</td><td>${unscheduled.length}</td></tr>
 <tr><td>${esc(_t('نقص في الحراسة'))}</td><td>${shortages.length}</td></tr>
 <tr><td>${esc(_t('أخطاء صارمة'))}</td><td>${strict.length}</td></tr>
 <tr><td>${esc(_t('ملاحظات مرنة (تجاوزات إدارية)'))}</td><td>${soft.length}</td></tr>
</table>
<h2 class="red">🔴 ${esc(_t('أخطاء صارمة ونقص'))}</h2>
${unscheduled.length ? `<h3>${esc(_t('مواد لم تتم جدولتها'))}</h3>${list(unscheduled, '')}` : ''}
${shortages.length ? `<h3>${esc(_t('نقص في الحراسة'))}</h3>${list(shortages, '')}` : ''}
${list(strict, _t('✅ ممتاز! لا توجد أي أخطاء صارمة أو نقص في الحراس. الجدول سليم أساسياً.'))}
<h2 class="orange">🟠 ${esc(_t('ملاحظات مرنة (تجاوزات إدارية)'))}</h2>
${list(soft, _t('✅ رائع! جميع القيود المرنة والحدود القصوى محترمة 100%.'))}
${balance ? `<h2 class="blue">⚖️ ${esc(_t('تقرير توازن توزيع الحراسة'))}</h2>${balance}` : ''}
${chartImg ? `<h2 class="blue">📈 ${esc(_t('رسم بياني لتوزيع عبء الحراسة'))}</h2><img class="chart" src="${chartImg}" alt="">` : ''}
</body></html>`;

    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    const ymd = now.toISOString().slice(0, 10);
    a.href = url;
    a.download = (lang === 'en' ? 'Invigilation_Quality_Report_' : (lang === 'fr' ? 'Rapport_Qualite_Surveillance_' : 'تقرير_جودة_الحراسة_')) + ymd + '.html';
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// جدول امتحانات مبسّط دون حراس: المادة وصاحبها، وقاعات كل مستوى في عمود أخير
async function exportSimplifiedWord() {
    if (!lastGeneratedSchedule) { alert(_t("يرجى إنشاء جدول أولاً قبل التصدير.")); return; }
    const button = document.getElementById('export-simplified-word-button');
    const original = button.textContent;
    button.disabled = true; button.textContent = _t('جاري التصدير...');
    const lang = (document.documentElement.lang || 'ar');
    const fileName = lang === 'en' ? 'Exams_Schedule_Simplified.docx' : (lang === 'fr' ? 'Emplois_Examens_Simplifie.docx' : 'جداول_الامتحانات_مبسطة.docx');
    try {
        const response = await fetch(`/exams/api/export/word/simplified?lang=${lang}`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(lastGeneratedSchedule)
        });
        if (!response.ok) throw new Error(_t('فشل التصدير من الخادم'));
        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.style.display = 'none'; a.href = url; a.download = fileName;
        document.body.appendChild(a); a.click();
        document.body.removeChild(a);
        setTimeout(() => window.URL.revokeObjectURL(url), 1000);
    } catch (err) { alert(_t('حدث خطأ أثناء تصدير الملف.')); console.error(err); }
    finally { button.disabled = false; button.textContent = original; }
}

async function exportProfScheduleWord() {
    if (!lastGeneratedSchedule) { alert(_t("يرجى إنشاء جدول أولاً قبل التصدير.")); return; }
    
    const button = document.getElementById('export-prof-word-button');
    button.disabled = true; button.textContent = _t('جاري التصدير...');

    const lang = (document.documentElement.lang || 'ar');
    let fileName = lang === 'en' ? 'Profs_Guarding_Schedule.docx' : (lang === 'fr' ? 'Emplois_Surveillance_Profs.docx' : 'جداول_الحراسة_للأساتذة.docx');

    try {
        const response = await fetch(`/exams/api/export/word/all-profs?lang=${lang}`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(lastGeneratedSchedule)
        });
        if (!response.ok) throw new Error(_t('فشل التصدير من الخادم'));

        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.style.display = 'none'; a.href = url; a.download = fileName;
        document.body.appendChild(a); a.click();
        window.URL.revokeObjectURL(url); document.body.removeChild(a);
    } catch (err) { alert(_t('حدث خطأ أثناء تصدير الملف.')); console.error(err); } 
    finally { button.disabled = false; button.textContent = _t('تصدير الأساتذة (Word)'); }
}

async function exportProfScheduleAnonymous() {
    if (!lastGeneratedSchedule) { alert(_t("يرجى إنشاء جدول أولاً قبل التصدير.")); return; }
    
    const button = document.getElementById('export-prof-anonymous-word-button');
    button.disabled = true; button.textContent = _t('جاري التصدير...');

    const lang = (document.documentElement.lang || 'ar');
    let fileName = lang === 'en' ? 'Profs_Schedule_Simplified.docx' : (lang === 'fr' ? 'Emplois_Surveillance_Simplifie.docx' : 'جداول_الحراسة_المبسطة.docx');

    try {
        const response = await fetch(`/exams/api/export/word/all-profs-anonymous?lang=${lang}`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(lastGeneratedSchedule)
        });
        if (!response.ok) throw new Error(_t('فشل التصدير من الخادم'));

        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.style.display = 'none'; a.href = url; a.download = fileName;
        document.body.appendChild(a); a.click();
        window.URL.revokeObjectURL(url); document.body.removeChild(a);
    } catch (err) { alert(_t('حدث خطأ أثناء تصدير الملف.')); console.error(err); } 
    finally { button.disabled = false; button.textContent = _t('تصدير الأساتذة (مُبسَّط)'); }
}

function displayBalanceReport(data) {
    const container = document.getElementById('balance-report-area');
    
    if (!data || !data.details) {
        container.innerHTML = '';
        return;
    }
    
    function generateDistributionRows(details) {
        if (!details) return '';
        return details.map(item => `
            <tr>
                <td style="padding: 10px; border: 1px solid #ccc;">${item.large_count} ${_t('كبيرة')} + ${item.other_count} ${_t(' أخرى')}</td>
                <td style="padding: 10px; border: 1px solid #ccc;">${item.target_count}</td>
                <td style="padding: 10px; border: 1px solid #ccc;">${item.actual_count}</td>
                <td style="padding: 10px; border: 1px solid #ccc; font-weight: bold; color: ${item.deviation === 0 ? '#28a745' : '#dc3545'};">
                    ${item.deviation > 0 ? '+' : ''}${item.deviation}
                </td>
            </tr>
        `).join('');
    }

    container.innerHTML = `
        <div class="target-distribution-report" style="background: #fff; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.05); margin-bottom: 20px; margin-top: 20px;">
            <h3 style="color: #3f51b5; border-bottom: 2px solid #3f51b5; padding-bottom: 5px; margin-top: 0;">${_t('⚖️ تقرير توازن توزيع الحراسة')}</h3>
            
            <table class="distribution-table" style="width: 100%; border-collapse: collapse; text-align: center; margin-top: 15px;">
                <thead style="background-color: #f1f1f1;">
                    <tr>
                        <th style="padding: 10px; border: 1px solid #ccc;">${_t('نمط التوزيع')}</th>
                        <th style="padding: 10px; border: 1px solid #ccc;">${_t('العدد المستهدف من الأساتذة')}</th>
                        <th style="padding: 10px; border: 1px solid #ccc;">${_t('العدد الفعلي')}</th>
                        <th style="padding: 10px; border: 1px solid #ccc;">${_t('الانحراف')}</th>
                    </tr>
                </thead>
                <tbody>
                    ${generateDistributionRows(data.details)}
                </tbody>
            </table>
            
            <div class="balance-indicator" style="margin-top: 20px; padding-top: 15px; border-top: 1px dashed #ccc;">
                <span style="font-weight: bold; font-size: 16px; display: inline-block; margin-bottom: 10px;">${_t('مؤشر التوازن (العدالة): ')}</span>
                <div class="progress-bar-container" style="background: #e9ecef; border-radius: 5px; width: 100%; height: 25px; overflow: hidden; border: 1px solid #ddd;">
                    <div class="progress" style="background-color: ${data.balance_score > 80 ? '#28a745' : (data.balance_score > 50 ? '#ffc107' : '#dc3545')}; width: ${data.balance_score}%; height: 100%; display: flex; align-items: center; justify-content: center; color: white; font-weight: bold; transition: width 0.5s ease-in-out;">
                        ${data.balance_score}%
                    </div>
                </div>
                <p style="font-size: 12px; color: #666; margin-top: 5px;">${_t('* نسبة 100% تعني أن التوزيع الفعلي طابق الأهداف المرجوة تماماً.')}</p>
            </div>
        </div>
    `;
}

document.addEventListener('DOMContentLoaded', () => {
    setupManualDistributionListeners();
});

function setupManualDistributionListeners() {
    const exportBtn = document.getElementById('export-manual-dist-btn');
    const importBtn = document.getElementById('import-manual-dist-btn');
    const fileInput = document.getElementById('import-manual-dist-input');
    const statusP = document.getElementById('manual-dist-status');
    const clearBtn = document.getElementById('clear-manual-dist-btn');

    if (!exportBtn) return;

    exportBtn.addEventListener('click', async () => {
        statusP.textContent = '';
        const originalText = exportBtn.textContent;
        exportBtn.textContent = _t('⏳ جاري إنشاء الملف...');
        exportBtn.disabled = true;

        try {
            const resSettings = await fetch('/exams/api/settings');
            const settings = await resSettings.json();
            
            const response = await fetch('/exams/api/export-manual-distribution-template', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(settings)
            });
            if (!response.ok) throw new Error(_t('فشل التصدير من الخادم'));

            // ✨ التعديل الجديد: دعم استخراج الأسماء باللغتين العربية (UTF-8) والإنجليزية
            let filename = _t('مخطط_توزيع_المواد.xlsx'); 
            const disposition = response.headers.get('Content-Disposition');
            
            if (disposition) {
                // البحث أولاً عن الاسم المرمز بـ UTF-8 (ليدعم اللغة العربية)
                const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
                if (utf8Match && utf8Match[1]) {
                    filename = decodeURIComponent(utf8Match[1]);
                } else {
                    // البحث عن الاسم العادي (للغة الإنجليزية)
                    const asciiMatch = disposition.match(/filename=(?:"([^"]+)"|([^;]+))/i);
                    if (asciiMatch) {
                        filename = asciiMatch[1] || asciiMatch[2];
                    }
                }
            }

            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = filename; // ✨ سيتم وضع الاسم الصحيح هنا سواء بالعربية أو الإنجليزية
            document.body.appendChild(a);
            a.click();
            window.URL.revokeObjectURL(url);
            document.body.removeChild(a);
            showNotification(_t("تم تصدير الملف بنجاح. يمكنك الآن تعديله."), "success");
        } catch (error) {
            console.error(error);
            showNotification(_t("حدث خطأ أثناء تصدير المخطط."), "error");
        } finally {
            exportBtn.textContent = originalText;
            exportBtn.disabled = false;
        }
    });

    importBtn.addEventListener('click', () => {
        statusP.textContent = '';
        fileInput.click();
    });

    fileInput.addEventListener('change', (event) => {
        const file = event.target.files[0];
        if (!file) return;

        const formData = new FormData();
        formData.append('file', file);

        fetch('/exams/api/import-manual-distribution', {
            method: 'POST',
            body: formData,
        })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                showNotification(data.message, 'success');
                statusP.textContent = data.message;
                statusP.style.color = 'green';
            } else {
                showNotification(data.error || _t("فشل الاستيراد"), 'error');
                statusP.textContent = data.error || _t("فشل الاستيراد");
                statusP.style.color = 'red';
            }
        })
        .catch(error => {
            statusP.textContent = `${_t('خطأ: ')}${error.message}`;
            statusP.style.color = 'red';
        })
        .finally(() => { fileInput.value = ''; });
    });

    clearBtn.addEventListener('click', () => {
        if (!confirm(_t("هل أنت متأكد؟ سيؤدي هذا إلى حذف الجدول اليدوي الذي استوردته والعودة إلى وضع التوزيع التلقائي للمواد."))) return;

        fetch('/exams/api/clear-manual-distribution', { method: 'POST' })
        .then(res => res.json())
        .then(data => {
            showNotification(data.message, 'success');
            statusP.textContent = data.message;
            statusP.style.color = '#007bff'; 
        })
        .catch(error => {
            console.error(error);
            showNotification(_t("حدث خطأ"), 'error');
        });
    });
}

function toggleAlgoSettings(algoId) {
    const isChecked = document.getElementById(`chk-${algoId}`).checked;
    const settingsDiv = document.getElementById(`setting-${algoId}`);
    if (settingsDiv) {
        settingsDiv.style.display = isChecked ? 'block' : 'none';
    }
}

// ==========================================
// 📢 نشر جدول الحراسة لحسابات الأساتذة
// ==========================================
function publishExamSchedule() {
    if (!lastGeneratedSchedule) {
        showNotification(_t("لا يوجد جدول جاهز لنشره. الرجاء توليد الجدول أولاً."), "error");
        return;
    }
    
    if (!confirm(_t("⚠️ هل أنت متأكد من نشر هذا الجدول؟ سيظهر فوراً في حسابات جميع الأساتذة."))) return;

    const btn = document.getElementById('publish-schedule-button');
    const originalText = btn.textContent;
    btn.disabled = true;
    btn.textContent = _t('⏳ جاري النشر...');

    fetch('/exams/api/publish', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(lastGeneratedSchedule)
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            showNotification(data.message, 'success');
        } else {
            showNotification(data.error || _t('حدث خطأ أثناء النشر'), 'error');
        }
    })
    .catch(err => {
        console.error(err);
        showNotification(_t('حدث خطأ في الاتصال'), 'error');
    })
    .finally(() => {
        btn.disabled = false;
        btn.textContent = originalText;
    });
}

// ==========================================
// 🚫 سحب وإلغاء جدول الحراسة من حسابات الأساتذة
// ==========================================
function unpublishExamSchedule() {
    if (!confirm(_t("⚠️ هل أنت متأكد من سحب الجدول؟ سيختفي الجدول فوراً من حسابات جميع الأساتذة، ولن يروه حتى تقوم بنشره من جديد."))) return;

    const btn = document.getElementById('unpublish-schedule-button');
    const originalText = btn.textContent;
    btn.disabled = true;
    btn.textContent = _t('⏳ جاري السحب...');

    fetch('/exams/api/unpublish', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            showNotification(data.message, 'success');
        } else {
            showNotification(data.error || _t('حدث خطأ أثناء السحب'), 'error');
        }
    })
    .catch(err => {
        console.error(err);
        showNotification(_t('حدث خطأ في الاتصال بالخادم'), 'error');
    })
    .finally(() => {
        btn.disabled = false;
        btn.textContent = originalText;
    });
}

// رسم نتيجة التوليد (تُستعمل بعد انتهاء التوليد، وعند فتح الصفحة لعرض آخر جدول محفوظ)
function showGenerationResult(data) {
        lastGeneratedSchedule = data.schedule;
        lastGenerationData = data;
        document.getElementById('generation-results-area').style.display = 'block';
        const improveRow = document.getElementById('improve-owner-row');
        if (improveRow) improveRow.style.display = 'flex';   // زر التحسين يظهر حين يوجد جدول مولَّد
        if (data.undo_count !== undefined) updateUndoButton(data); else refreshUndoButton();
        displayStatsDashboard(data.stats);
        displayBalanceReport(data.stats.balance_report_data);
        if (data.stats.chart_data) {
            displayWorkloadChart(data.stats.chart_data);
        }
        renderScheduleTables(data.schedule); 
        displayReplacementsLog(data.replacements);
        
        // --- عرض تقرير الأخطاء والملاحظات ---
        if (data.violations) {
            const repContainer = document.getElementById('violation-report-container');
            const strictList = document.getElementById('strict-errors-list');
            const softList = document.getElementById('soft-warnings-list');
            
            if (repContainer && strictList && softList) {
                strictList.innerHTML = '';
                softList.innerHTML = '';

                // تعبئة الأخطاء الصارمة
                if (data.violations.strict.length === 0) {
                    strictList.innerHTML = `<li>${_t('✅ ممتاز! لا توجد أي أخطاء صارمة أو نقص في الحراس. الجدول سليم أساسياً.')}</li>`;
                } else {
                    data.violations.strict.forEach(err => {
                        strictList.innerHTML += `<li style="margin-bottom: 5px;">${err}</li>`;
                    });
                }

                // تعبئة الملاحظات المرنة
                if (data.violations.soft.length === 0) {
                    softList.innerHTML = `<li>${_t('✅ رائع! جميع القيود المرنة والحدود القصوى محترمة 100%.')}</li>`;
                } else {
                    data.violations.soft.forEach(warn => {
                        softList.innerHTML += `<li style="margin-bottom: 5px;">${warn}</li>`;
                    });
                }
                
                repContainer.style.display = 'block';
            }
        }
}

// عند فتح الصفحة: عرض آخر جدول مولَّد محفوظ (حتى لو لم يُنشر بعد)
document.addEventListener('DOMContentLoaded', () => {
    fetch('/exams/api/last-generation')
        .then(res => res.ok ? res.json() : null)
        .then(data => {
            if (!data || !data.success || !data.schedule || lastGeneratedSchedule) return;
            showGenerationResult(data);
            const logBox = document.getElementById('live-log-box');
            if (logBox) logBox.innerHTML = `<span style="color:#2471a3; font-weight:bold;">${_t('📂 عُرض آخر جدول مولَّد محفوظ')} (${data.saved_at || ''})</span><br>`;
        })
        .catch(() => {});
});

// ==========================================
// 👥 أساتذة الحراسة الذين لا يقابلهم حساب في البوابة (لن يروا حراساتهم)
// ==========================================
function loadUnlinkedTeachers() {
    const box = document.getElementById('unlinked-teachers-box');
    if (!box) return;
    const esc = v => String(v ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
    fetch('/exams/api/unlinked-teachers').then(r => r.json()).then(data => {
        const list = data.unlinked || [];
        if (list.length === 0) { box.style.display = 'none'; box.innerHTML = ''; return; }
        box.innerHTML = `<b>⚠️ ${esc(_t('هؤلاء الأساتذة لا يقابلهم حساب في البوابة، فلن يروا مهامهم:'))}</b>
            <ul style="margin: 6px 0;">${list.map(u => `<li>${esc(u.name)}${u.suggestion ? ` — ${esc(_t('هل تقصد:'))} «${esc(u.suggestion)}»؟` : ''}</li>`).join('')}</ul>
            ${esc(_t('وحّد الاسم هنا أو في التدريس ليظهر للأستاذ.'))}`;
        box.style.display = 'block';
    }).catch(() => {});
}
document.addEventListener('DOMContentLoaded', loadUnlinkedTeachers);

// ==========================================
// 🔁 استبدال حارس بعد التوليد (غياب يوم الامتحان مثلاً) أو سد نقص يدوياً
// ==========================================
function escHtml(v) {
    return String(v ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
}

function closeReplaceGuard() {
    const m = document.getElementById('replace-guard-modal');
    if (m) m.remove();
}

function openReplaceGuard(uuid, index) {
    closeReplaceGuard();
    const modal = document.createElement('div');
    modal.id = 'replace-guard-modal';
    modal.style.cssText = 'position:fixed; inset:0; background:rgba(0,0,0,0.45); z-index:3000; display:flex; align-items:flex-start; justify-content:center; padding:40px 12px; overflow-y:auto;';
    modal.innerHTML = `<div id="replace-guard-box" style="background:#fff; border-radius:10px; width:min(760px,100%); padding:20px 22px; box-shadow:0 10px 30px rgba(0,0,0,0.25);">
        <p style="text-align:center; color:#666;">${_t('⏳ جاري البحث عن البدلاء المتاحين...')}</p></div>`;
    modal.addEventListener('click', e => { if (e.target === modal) closeReplaceGuard(); });
    document.body.appendChild(modal);

    fetch('/exams/api/replace-guard/candidates', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ uuid, index })
    })
    .then(res => res.json())
    .then(data => {
        if (!data.success) { closeReplaceGuard(); showNotification(data.error || _t('حدث خطأ'), 'error'); return; }
        renderReplaceGuard(data);
    })
    .catch(() => { closeReplaceGuard(); showNotification(_t('حدث خطأ في الاتصال'), 'error'); });
}

function renderReplaceGuard(data) {
    const box = document.getElementById('replace-guard-box');
    if (!box) return;
    const ex = data.exam;
    const who = data.is_shortage
        ? `<span style="color:#dc3545; font-weight:bold;">${_t('نقص!')}</span>`
        : `<strong>${escHtml(data.old)}</strong>`;
    const hall = data.large_position ? _t('قاعة كبيرة') : _t('قاعة أخرى');

    const removal = (data.removal_notes || []).length
        ? `<div style="background:#fff8e1; border:1px solid #ffe082; border-radius:6px; padding:8px 12px; margin:10px 0; font-size:13px;">
              <b>${_t('بعد إزالة الحارس الحالي:')}</b>
              <ul style="margin:4px 0 0; padding-inline-start:20px;">${data.removal_notes.map(m => `<li>${escHtml(m)}</li>`).join('')}</ul></div>`
        : '';

    const rows = (data.candidates || []).map((c, i) => {
        const notes = [
            ...c.errors.map(m => `<div style="color:#c0392b;">${escHtml(m)}</div>`),
            ...c.warnings.map(m => `<div style="color:#e67e22;">${escHtml(m)}</div>`)
        ].join('') || `<span style="color:#27ae60;">${_t('✅ لا يحدث أي خطأ')}</span>`;
        const bg = c.errors.length ? '#fdf2f2' : '#fff';
        return `<tr style="background:${bg};">
            <td style="padding:6px; text-align:center;"><input type="radio" name="replace-guard-choice" value="${i}" ${i === 0 && !c.errors.length ? 'checked' : ''}></td>
            <td style="padding:6px; font-weight:bold; white-space:nowrap;">${escHtml(c.name)}</td>
            <td style="padding:6px; text-align:center; white-space:nowrap;">${c.large} ${_t('كبيرة')} + ${c.other} ${_t('أخرى')}</td>
            <td style="padding:6px; text-align:center;">${c.same_day ? '✓' : ''}</td>
            <td style="padding:6px; font-size:12px;">${notes}</td></tr>`;
    }).join('');

    box.innerHTML = `
        <h3 style="margin:0 0 8px; color:#3f51b5;">${data.is_shortage ? _t('🔁 سد نقص في الحراسة') : _t('🔁 استبدال حارس')}</h3>
        <div style="font-size:14px; color:#444; line-height:1.8;">
            ${escHtml(ex.subject)} — ${escHtml(ex.level)}<br>
            ${escHtml(ex.date)} (${escHtml(ex.time)}) — ${hall}<br>
            ${_t('الحارس الحالي:')} ${who}
        </div>
        ${removal}
        ${rows ? `<div style="max-height:52vh; overflow-y:auto; border:1px solid #e0e0e0; border-radius:6px; margin-top:10px;">
            <table style="width:100%; border-collapse:collapse; font-size:14px;">
                <thead><tr style="background:#f1f3f9; position:sticky; top:0;">
                    <th></th><th style="padding:6px;">${_t('الأستاذ')}</th>
                    <th style="padding:6px;">${_t('حراساته الحالية')}</th>
                    <th style="padding:6px;">${_t('يحرس هذا اليوم')}</th>
                    <th style="padding:6px;">${_t('ما يحدث إن اختير')}</th></tr></thead>
                <tbody>${rows}</tbody></table></div>`
            : `<p style="color:#c0392b;">${_t('لا يوجد أستاذ غير مشغول في هذه الفترة.')}</p>`}
        <p style="font-size:12px; color:#777; margin:8px 0 0;">${_t('المرتَّبون أولاً لا يُحدثون أخطاء صارمة، ثم من يحرس في اليوم نفسه، ثم الأقل عبئاً.')}</p>
        <div style="display:flex; gap:10px; justify-content:flex-end; margin-top:14px;">
            <button type="button" class="btn" onclick="closeReplaceGuard()" style="background:#95a5a6; color:#fff;">${_t('إلغاء')}</button>
            ${rows ? `<button type="button" class="btn" id="replace-guard-apply" style="background:#2e7d32; color:#fff;">${_t('✅ اعتماد الاستبدال')}</button>` : ''}
        </div>`;

    const applyBtn = document.getElementById('replace-guard-apply');
    if (applyBtn) applyBtn.onclick = () => {
        const sel = box.querySelector('input[name="replace-guard-choice"]:checked');
        if (!sel) { showNotification(_t('اختر أستاذاً أولاً.'), 'error'); return; }
        const cand = data.candidates[Number(sel.value)];
        if (cand.errors.length && !confirm(_t('⚠️ هذا الاختيار يُحدث أخطاء صارمة في الجدول. هل تريد المتابعة؟'))) return;
        applyBtn.disabled = true;
        fetch('/exams/api/replace-guard', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ uuid: ex.uuid, index: ex.index, old: data.old, new_guard: cand.name })
        })
        .then(res => res.json())
        .then(res => {
            if (!res.success) { applyBtn.disabled = false; showNotification(res.error || _t('حدث خطأ'), 'error'); return; }
            closeReplaceGuard();
            showGenerationResult(res);
            showNotification(_t('✅ تم الاستبدال.') + (res.published_updated ? ' ' + _t('وحُدّث الجدول المنشور في حسابات الأساتذة.') : ''), 'success');
        })
        .catch(() => { applyBtn.disabled = false; showNotification(_t('حدث خطأ في الاتصال'), 'error'); });
    };
}

// زر «تحسين الملاحظات المرنة» على آخر جدول مولَّد
function improveOwnerGuarding() {
    if (!confirm(_t('يحاول التحسين إصلاح ملاحظات «حراسة المادة» و«بداية العمل ونهايته» و«كفاءة الحضور»، بادئاً بالمقدَّم على الانحراف ثم الأعلى عقوبة. ويُسمح له بكسر الأنماط في سبيل الإصلاح، فقد ينزل مؤشر العدالة، ويُعرض لك أثر ذلك. متابعة؟'))) return;
    const btn = document.getElementById('improve-owner-guarding-button');
    if (btn) btn.disabled = true;
    fetch('/exams/api/improve-owner-guarding', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
        .then(res => res.json())
        .then(res => {
            if (btn) btn.disabled = false;
            if (!res.success) { showNotification(res.error || _t('حدث خطأ'), 'error'); return; }
            if (res.owner_fixed) showGenerationResult(res);
            const summary = res.improve_summary || [];
            const msg = res.owner_fixed
                ? _t('✅ أُصلحت {fixed} من الملاحظات، وبقيت {left}.').replace('{fixed}', res.owner_fixed).replace('{left}', res.owner_left)
                : (res.owner_left ? _t('لم يُعثر على حركة تصلح الملاحظات الباقية دون نقص أو خطأ صارم. عددها: {left}.').replace('{left}', res.owner_left)
                                  : _t('لا توجد ملاحظات من هذه الأنواع في الجدول.'));
            showNotification(msg + (res.published_updated ? ' ' + _t('وحُدّث الجدول المنشور في حسابات الأساتذة.') : ''), res.owner_fixed || !res.owner_left ? 'success' : 'error');
            // تفاصيل التحسين في شاشة المتابعة لتبقى أمام المستخدم
            const logBox = document.getElementById('live-log-box');
            if (logBox && summary.length) {
                const arrow = getComputedStyle(document.body).direction === 'rtl' ? '←' : '→';
                const parts = summary.map(s => `${escHtml(s.label)}: ${s.before} ${arrow} ${s.after}`).join('، ');
                let html = `<br><span style="color:#80cbc4;">${escHtml(_t('🔄 التحسين (عدد الملاحظات قبل وبعد):'))} ${parts}</span>`;
                if (res.owner_fixed) html += `<br><span style="color:#ffd54f;">${escHtml(_t('الانحراف:'))} ${res.dev_before} ${arrow} ${res.dev_after}</span>`;
                logBox.innerHTML += html;
            }
            if (res.pattern_changes && res.pattern_changes.length) {
                const logBox2 = document.getElementById('live-log-box');
                const arrow2 = getComputedStyle(document.body).direction === 'rtl' ? '←' : '→';
                const lines = res.pattern_changes.map(c => `${c.large}+${c.other}: ${c.before} ${arrow2} ${c.after}`).join('، ');
                if (logBox2) logBox2.innerHTML += `<br><span style="color:#ffd54f;">${escHtml(_t('أعداد الأنماط بعد التحسين (عدد الأساتذة):'))} ${escHtml(lines)}</span>`;
            }
        })
        .catch(() => { if (btn) btn.disabled = false; showNotification(_t('حدث خطأ في الاتصال'), 'error'); });
}

function displayReplacementsLog(list) {
    const box = document.getElementById('replacements-log');
    if (!box) return;
    if (!list || !list.length) { box.style.display = 'none'; box.innerHTML = ''; return; }
    const arrow = getComputedStyle(document.body).direction === 'rtl' ? '←' : '→';
    box.innerHTML = `<b>${_t('🔁 سجل الاستبدالات اليدوية')}</b>
        <ul style="margin:6px 0 0; padding-inline-start:20px;">${list.map(r =>
            `<li>${escHtml(r.at)}: ${escHtml(r.date)} (${escHtml(r.time)}) — ${escHtml(r.subject)} [${escHtml(r.level)}]: ${r.old ? escHtml(r.old) : _t('نقص!')} ${arrow} <b>${escHtml(r.new)}</b></li>`).join('')}</ul>`;
    box.style.display = 'block';
}

// ↩️ التراجع عن آخر تغيير في الجدول المولَّد (توليد جديد، تحسين، استبدال حارس، استيراد من Excel)
function updateUndoButton(info) {
    const btn = document.getElementById('undo-last-change-button');
    if (!btn) return;
    if (!info || !info.undo_count) { btn.style.display = 'none'; return; }
    btn.style.display = 'inline-block';
    btn.textContent = _t('↩️ تراجع') + ` (${info.undo_count})`;
    btn.title = _t('تراجع عن: {label} ({at})').replace('{label}', info.undo_label || '').replace('{at}', info.undo_at || '');
    btn.dataset.label = info.undo_label || '';
    btn.dataset.at = info.undo_at || '';
}

function refreshUndoButton() {
    fetch('/exams/api/undo-info').then(r => r.json()).then(updateUndoButton).catch(() => {});
}

function undoLastChange() {
    const btn = document.getElementById('undo-last-change-button');
    const label = btn ? btn.dataset.label : '';
    const at = btn ? btn.dataset.at : '';
    if (!confirm(_t('سيعود الجدول إلى ما كان عليه قبل: {label} ({at}). متابعة؟').replace('{label}', label).replace('{at}', at))) return;
    if (btn) btn.disabled = true;
    fetch('/exams/api/undo-last-change', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
        .then(res => res.json())
        .then(res => {
            if (btn) btn.disabled = false;
            if (!res.success) { showNotification(res.error || _t('حدث خطأ'), 'error'); refreshUndoButton(); return; }
            showGenerationResult(res);
            const logBox = document.getElementById('live-log-box');
            if (logBox) logBox.innerHTML += `<br><span style="color:#bcaaa4;">${escHtml(_t('↩️ تم التراجع عن: {label}').replace('{label}', res.undone_label || ''))}</span>`;
            showNotification(_t('↩️ تم التراجع عن: {label}').replace('{label}', res.undone_label || '')
                + (res.published_updated ? ' ' + _t('وحُدّث الجدول المنشور في حسابات الأساتذة.') : ''), 'success');
        })
        .catch(() => { if (btn) btn.disabled = false; showNotification(_t('حدث خطأ في الاتصال'), 'error'); });
}

// 🔍 فحص الإعدادات قبل التوليد: يُعرض في شاشة المتابعة
function runPreCheck() {
    const btn = document.getElementById('btn-pre-check');
    if (btn) btn.disabled = true;
    fetch('/exams/api/pre-check').then(r => r.json()).then(res => {
        if (btn) btn.disabled = false;
        if (!res.success) { showNotification(res.error || _t('حدث خطأ'), 'error'); return; }
        const logBox = document.getElementById('live-log-box');
        const items = res.items || [];
        let html = `<br><b style="color:#90caf9;">${escHtml(_t('🔍 فحص الإعدادات قبل التوليد:'))}</b>`;
        if (!res.has_days) html += `<br><span style="color:#ffd54f;">${escHtml(_t('لم تُعدّ أيام الامتحانات وفتراتها بعد.'))}</span>`;
        else if (!items.length) html += `<br><span style="color:#a5d6a7;">${escHtml(_t('✅ لم يُعثر على تعارض ظاهر: ما في الإعدادات ممكن التحقيق من حيث المبدأ.'))}</span>`;
        items.forEach(it => {
            html += `<br><span style="color:${it.level === 'error' ? '#ef9a9a' : '#ffd54f'};">${escHtml(it.text)}</span>`;
        });
        if (!res.pinned) html += `<br><span style="color:#b0bec5;">${escHtml(_t('ℹ️ مخطط المواد غير مثبَّت: لا تُعرف أيام المواد قبل التوليد، فلا يُفحص «كفاءة الحضور».'))}</span>`;
        if (logBox) { logBox.innerHTML += html; logBox.scrollTop = logBox.scrollHeight; }
        showNotification(items.length ? _t('🔍 وُجدت {n} ملاحظة في الإعدادات، انظر شاشة المتابعة.').replace('{n}', items.length)
                                      : _t('✅ لم يُعثر على تعارض ظاهر في الإعدادات.'), items.some(i => i.level === 'error') ? 'error' : 'success');
    }).catch(() => { if (btn) btn.disabled = false; showNotification(_t('حدث خطأ في الاتصال'), 'error'); });
}
