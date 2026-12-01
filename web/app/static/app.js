const state = {
  tab: 'today',
  boot: null,
  day: null,
  session: null,
  meals: 0,
  trends: null,
  reviewWeek: null,
  settings: null,
  dietDate: null,
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

const esc = (value) =>
  String(value == null ? '' : value).replace(/[&<>"']/g, (char) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[char]));

const pad = (value) => String(value).padStart(2, '0');

function toISO(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function parseISO(iso) {
  return new Date(`${iso}T00:00:00`);
}

function shiftDate(iso, days) {
  const date = parseISO(iso);
  date.setDate(date.getDate() + days);
  return toISO(date);
}

function fmtMD(iso) {
  const date = parseISO(iso);
  return `${date.getMonth() + 1}.${date.getDate()}`;
}

function timeOf(iso) {
  const date = new Date(iso);
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function fmtCN(iso) {
  const date = parseISO(iso);
  const weekday = '日一二三四五六'[date.getDay()];
  return `${date.getMonth() + 1}月${date.getDate()}日 周${weekday}`;
}

function weekStartISO(iso) {
  const date = parseISO(iso);
  const offset = (date.getDay() + 6) % 7;
  date.setDate(date.getDate() - offset);
  return toISO(date);
}

function numOrNull(selector) {
  const element = $(selector);
  if (!element || element.value === '') return null;
  const value = Number(element.value);
  return Number.isFinite(value) ? value : null;
}

async function api(path, options = {}) {
  const config = { ...options };
  if (options.body instanceof FormData) {
    config.body = options.body;
  } else if (options.body && typeof options.body !== 'string') {
    config.body = JSON.stringify(options.body);
    config.headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  }
  const response = await fetch(path, config);
  if (!response.ok) {
    let detail = '请求失败';
    try {
      const payload = await response.json();
      detail = payload.detail || detail;
    } catch (error) {
      detail = response.statusText || detail;
    }
    throw new Error(detail);
  }
  return response.json();
}

let toastTimer = null;

function toast(message) {
  const element = $('#toast');
  element.textContent = message;
  element.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.remove('show'), 2200);
}

async function boot() {
  state.boot = await api('/api/bootstrap');
  $('#today-label').textContent = fmtCN(state.boot.today);
  $('#app').hidden = false;
  await renderTab(state.tab);
  const trends = await api('/api/trends').catch(() => null);
  if (trends) $('#streak-num').textContent = trends.streak || 0;
}

async function renderTab(name) {
  state.tab = name;
  $$('.tabs button').forEach((button) => button.classList.toggle('active', button.dataset.tab === name));
  $('#view').innerHTML = '<div class="loading">加载中</div>';
  try {
    if (name === 'today') await renderToday();
    else if (name === 'diet') await renderDiet();
    else if (name === 'trends') await renderTrends();
    else if (name === 'review') await renderReview();
    else await renderSettings();
  } catch (error) {
    $('#view').innerHTML = `<div class="empty">${esc(error.message)}</div>`;
  }
}

function planOptions() {
  const types = new Set(state.boot.exercises.map((exercise) => exercise.plan_type));
  const order = ['upper_a', 'upper_b', 'lower_a', 'lower_b'];
  const options = order
    .filter((type) => types.has(type))
    .map((type) => ({ value: type, label: state.boot.plan_labels[type] || type }));
  options.push({ value: 'other', label: '自由训练' });
  return options;
}

function buildSession(data, planType, existing) {
  const items = data.exercises.map((exercise) => {
    const logs = existing ? existing.sets.filter((set) => set.exercise_id === exercise.id) : [];
    const previous = data.prefill[String(exercise.id)];
    const sets = [];
    for (let index = 1; index <= exercise.target_sets; index += 1) {
      const log = logs.find((item) => item.set_index === index);
      const last = previous ? previous.sets.find((item) => item.set_index === index) : null;
      sets.push({
        set_index: index,
        weight: log ? log.weight : last ? last.weight : exercise.default_weight,
        reps: log ? log.reps : last ? last.reps : exercise.reps_max,
        left_reps: log ? log.left_reps : null,
      });
    }
    return { exercise, sets, previous };
  });
  return {
    id: existing ? existing.id : null,
    plan_type: planType,
    status: existing ? existing.status : 'done',
    duration_min: existing ? existing.duration_min : null,
    pain: existing ? Boolean(existing.pain) : false,
    note: existing ? existing.note || '' : '',
    items,
  };
}

async function renderToday() {
  const data = await api(`/api/day/${state.boot.today}`);
  const planType = data.plan_type || 'other';
  const existing = data.sessions.find((session) => session.plan_type === planType) || null;
  state.day = data;
  state.meals = data.day && data.day.meals != null ? data.day.meals : 0;
  state.session = buildSession(data, planType, existing);
  renderTodayView(data);
}

function renderTodayView(data) {
  const day = data.day || {};
  const options = planOptions();
  const existingLabel = state.session.id ? '已记录，可修改' : '未记录';
  const schedule = state.boot.schedule || {};
  const wakeAt = day.wake_at;
  const lastSleep = data.last_sleep;
  const todayISO = state.boot.today;
  const yesterdayISO = shiftDate(todayISO, -1);
  const sleepAt = day.sleep_at;
  const lastNight = lastSleep && lastSleep.date === yesterdayISO ? lastSleep : null;
  const sleepLabel = sleepAt ? `已睡觉 ${timeOf(sleepAt)}` : '睡觉打卡';
  $('#view').innerHTML = `
    <div class="card">
      <div class="card-head">
        <h2>作息</h2>
        <span class="muted" style="font-size:13px">目标 ${esc(schedule.wake_time || '07:00')} 起 · ${esc(schedule.sleep_time || '23:30')} 睡</span>
      </div>
      <div class="row">
        <button class="btn ${wakeAt ? '' : 'primary'}" data-act="checkin" data-kind="wake">${wakeAt ? `已起床 ${timeOf(wakeAt)}` : '起床打卡'}</button>
        <button class="btn ${sleepAt ? '' : 'primary'}" data-act="checkin" data-kind="sleep">${esc(sleepLabel)}</button>
      </div>
      ${lastNight ? `<p class="muted" style="font-size:13px;margin-top:10px">昨晚 ${timeOf(lastNight.sleep_at)} 睡觉</p>` : ''}
    </div>

    <div class="card">
      <div class="card-head">
        <h2>今日指标</h2>
        <span class="muted" style="font-size:13px">${esc(fmtCN(data.date))}</span>
      </div>
      <div class="fields">
        <label class="field">晨重 kg<input id="f-weight" type="number" step="0.1" inputmode="decimal" value="${day.morning_weight ?? ''}"></label>
        <label class="field">睡眠 h<input id="f-sleep" type="number" step="0.5" inputmode="decimal" value="${day.sleep_hours ?? ''}"></label>
        <label class="field">热量 kcal<input id="f-calories" type="number" step="50" inputmode="numeric" value="${day.calories ?? ''}"></label>
        <label class="field">蛋白质 g<input id="f-protein" type="number" step="5" inputmode="numeric" value="${day.protein_g ?? ''}"></label>
        <label class="field">腰围 cm<input id="f-waist" type="number" step="0.1" inputmode="decimal" value="${data.measurement && data.measurement.waist_cm != null ? data.measurement.waist_cm : ''}"></label>
      </div>
      <div class="row" style="margin-top:14px">
        <div class="seg" id="meals">
          ${[0, 1, 2, 3].map((value) => `<button data-meals="${value}" aria-pressed="${state.meals === value}">${value} 餐</button>`).join('')}
        </div>
      </div>
      <div style="margin-top:8px">
        <label class="switch-row">肌酸<input type="checkbox" id="f-creatine" ${day.creatine ? 'checked' : ''}></label>
        <label class="switch-row">今日饮食录完<input type="checkbox" id="f-done" ${day.entry_done ? 'checked' : ''}></label>
      </div>
      <label class="field" style="margin-top:12px">备注<input id="f-note" type="text" value="${esc(day.note || '')}" placeholder="只记影响执行的事"></label>
    </div>

    <div class="card-head" style="margin:22px 0 10px">
      <h2>训练</h2>
      <span class="muted" style="font-size:13px" id="session-state">${existingLabel}</span>
    </div>
    <div class="seg" id="plan-seg">
      ${options.map((item) => `<button data-plan="${item.value}" aria-pressed="${item.value === state.session.plan_type}">${esc(item.label)}</button>`).join('')}
    </div>
    <div id="ex-list" style="margin-top:14px"></div>
    <div class="row" style="margin:4px 0 8px">
      <select id="add-ex" aria-label="添加动作">${addExerciseOptions()}</select>
      <button class="btn small" data-act="add-ex">添加动作</button>
    </div>
    <details style="margin-top:8px">
      <summary>更多：时长、疼痛、训练备注</summary>
      <div class="fields" style="margin-top:10px">
        <label class="field">时长 min<input id="s-duration" type="number" step="5" inputmode="numeric" value="${state.session.duration_min ?? ''}"></label>
      </div>
      <label class="switch-row" style="margin-top:8px">今天有疼痛或不适<input type="checkbox" id="s-pain" ${state.session.pain ? 'checked' : ''}></label>
      <label class="field" style="margin-top:10px">训练备注<input id="s-note" type="text" value="${esc(state.session.note)}" placeholder="动作质量、下次要调整的"></label>
    </details>
    <div class="savebar">
      ${state.session.id ? '<button class="btn danger" data-act="delete-session">删除本次</button>' : ''}
      <button class="btn primary" data-act="save">保存今天</button>
    </div>
  `;
  $('#add-ex').classList.add('select-input');
  renderExercises();
}

function addExerciseOptions() {
  const used = new Set(state.session.items.map((item) => item.exercise.id));
  const candidates = state.boot.exercises.filter((exercise) => !used.has(exercise.id));
  if (!candidates.length) return '<option value="">动作库已全部添加</option>';
  return candidates
    .map((exercise) => `<option value="${exercise.id}">${esc(exercise.name)}</option>`)
    .join('');
}

function exerciseCard(item) {
  const exercise = item.exercise;
  const unit = exercise.reps_unit === 'sec' ? '秒' : '次';
  const repRange = exercise.reps_min === exercise.reps_max
    ? `${exercise.reps_max}`
    : `${exercise.reps_min}–${exercise.reps_max}`;
  const planText = `计划 ${exercise.target_sets} 组 × ${repRange}${unit}`;
  const lastText = item.previous
    ? `上次 ${fmtMD(item.previous.date)} · ${item.previous.sets.map((set) => `${set.weight ?? 0}×${set.reps ?? 0}`).join(' / ')}`
    : '没有上次记录';
  const setsHTML = item.sets
    .map((set, index) => `
      <div class="set-row">
        <span class="set-label">第 ${index + 1} 组</span>
        <input class="weight-input" data-role="set-weight" data-set="${index}" inputmode="decimal" value="${set.weight ?? ''}" aria-label="第 ${index + 1} 组重量">
        <div class="stepper">
          <button data-act="r-down" data-ex="${exercise.id}" data-set="${index}" aria-label="减少第 ${index + 1} 组次数">−</button>
          <span class="value" data-role="reps" data-set="${index}">${set.reps ?? 0}</span>
          <button data-act="r-up" data-ex="${exercise.id}" data-set="${index}" aria-label="增加第 ${index + 1} 组次数">+</button>
        </div>
      </div>
    `)
    .join('');
  const imageHTML = exercise.image
    ? `<img src="${esc(exercise.image)}" alt="${esc(exercise.name)} 器械示意" loading="lazy">`
    : '';
  return `
    <div class="ex" data-ex="${exercise.id}">
      <div class="ex-head">
        <div>
          <div class="ex-name">${esc(exercise.name)}</div>
          <div class="ex-last">${esc(planText)} · ${esc(lastText)}</div>
        </div>
        <span class="badge up" data-role="badge" hidden>可加重</span>
      </div>
      <div class="weight-row">
        <span class="label">重量 kg</span>
        <div class="stepper">
          <button data-act="w-down" data-ex="${exercise.id}" aria-label="减少重量">−</button>
          <input class="weight-input" data-role="weight" inputmode="decimal" value="${item.sets[0] ? item.sets[0].weight ?? '' : ''}" aria-label="重量">
          <button data-act="w-up" data-ex="${exercise.id}" aria-label="增加重量">+</button>
        </div>
      </div>
      ${setsHTML}
      <div class="ex-actions">
        <button class="btn small ghost" data-act="same" data-ex="${exercise.id}">同上次</button>
        <button class="btn small ghost" data-act="fill" data-ex="${exercise.id}">全部完成</button>
        <button class="btn small ghost" data-act="remove-ex" data-ex="${exercise.id}">移除</button>
      </div>
      <details>
        <summary>要领${exercise.reps_unit === 'sec' ? ' · 按秒记' : ` · ${exercise.reps_min}–${exercise.reps_max} ${unit}`}</summary>
        <p>${esc(exercise.instruction || '暂无要领')}</p>
        ${imageHTML}
      </details>
    </div>
  `;
}

function renderExercises() {
  const list = $('#ex-list');
  if (!list) return;
  if (!state.session.items.length) {
    list.innerHTML = '<div class="empty">这组还没有动作。用下面的下拉框添加，或切到自由训练。</div>';
  } else {
    list.innerHTML = state.session.items.map(exerciseCard).join('');
  }
  state.session.items.forEach((item) => updateBadge(item));
  const select = $('#add-ex');
  if (select) select.innerHTML = addExerciseOptions();
}

function currentItem(exerciseId) {
  return state.session.items.find((item) => item.exercise.id === Number(exerciseId));
}

function updateBadge(item) {
  const card = $(`[data-ex="${item.exercise.id}"]`);
  if (!card) return;
  const badge = $('[data-role="badge"]', card);
  if (!badge) return;
  const done = item.sets.every((set) => (set.reps || 0) >= (item.exercise.reps_max || 0));
  const any = item.sets.some((set) => (set.reps || 0) > 0);
  badge.hidden = !(done && any);
  badge.textContent = item.exercise.load_direction === 'down' ? '可减辅助' : '可加重';
}

function refreshItem(item) {
  const card = $(`[data-ex="${item.exercise.id}"]`);
  if (!card) return;
  const weight = $('[data-role="weight"]', card);
  if (weight) weight.value = item.sets[0] ? item.sets[0].weight ?? '' : '';
  item.sets.forEach((set, index) => {
    const weightInput = $(`[data-role="set-weight"][data-set="${index}"]`, card);
    if (weightInput) weightInput.value = set.weight ?? '';
    const reps = $(`[data-role="reps"][data-set="${index}"]`, card);
    if (reps) reps.textContent = set.reps ?? 0;
  });
  updateBadge(item);
}

function changeWeight(item, delta) {
  const step = Number(item.exercise.min_increment) || 1;
  item.sets.forEach((set) => {
    set.weight = Math.max(0, Number((Number(set.weight || 0) + delta * step).toFixed(2)));
  });
  refreshItem(item);
}

async function switchPlan(plan) {
  const data = await api(`/api/day/${state.boot.today}?plan_type=${encodeURIComponent(plan)}`);
  const existing = data.sessions.find((session) => session.plan_type === plan) || null;
  state.day = data;
  state.session = buildSession(data, plan, existing);
  renderTodayView(data);
}

function collectDay() {
  return {
    morning_weight: numOrNull('#f-weight'),
    sleep_hours: numOrNull('#f-sleep'),
    calories: numOrNull('#f-calories'),
    protein_g: numOrNull('#f-protein'),
    meals: state.meals,
    creatine: $('#f-creatine') ? $('#f-creatine').checked : false,
    entry_done: $('#f-done') ? $('#f-done').checked : false,
    note: $('#f-note') ? $('#f-note').value.trim() || null : null,
  };
}

function collectSession() {
  const sets = [];
  state.session.items.forEach((item) => {
    item.sets.forEach((set) => {
      if ((set.reps || 0) > 0) {
        sets.push({
          exercise_id: item.exercise.id,
          set_index: set.set_index,
          weight: set.weight == null ? null : Number(set.weight),
          reps: Number(set.reps),
          left_reps: set.left_reps == null ? null : Number(set.left_reps),
        });
      }
    });
  });
  return {
    date: state.boot.today,
    plan_type: state.session.plan_type,
    status: 'done',
    duration_min: numOrNull('#s-duration'),
    pain: $('#s-pain') ? $('#s-pain').checked : false,
    note: $('#s-note') ? $('#s-note').value.trim() || null : null,
    sets,
  };
}

async function saveToday() {
  const day = collectDay();
  await api(`/api/day/${state.boot.today}`, { method: 'PUT', body: day });
  const waist = numOrNull('#f-waist');
  if (waist != null) {
    await api(`/api/measurements/${state.boot.today}`, { method: 'PUT', body: { waist_cm: waist } });
  }
  const payload = collectSession();
  if (state.session.id) {
    await api(`/api/sessions/${state.session.id}`, { method: 'PUT', body: payload });
  } else if (payload.sets.length) {
    const created = await api('/api/sessions', { method: 'POST', body: payload });
    state.session.id = created.id;
  }
  toast(payload.sets.length ? '已保存' : '今日指标已保存');
  const trends = await api('/api/trends').catch(() => null);
  if (trends) $('#streak-num').textContent = trends.streak || 0;
  await renderToday();
}

async function deleteSession() {
  if (!state.session.id) return;
  if (!window.confirm('删除今天的这次训练记录？')) return;
  await api(`/api/sessions/${state.session.id}`, { method: 'DELETE' });
  toast('已删除');
  await renderToday();
}

function lineChart(container, points, options = {}) {
  const width = 640;
  const height = options.height || 220;
  const pad = { left: 44, right: 16, top: 18, bottom: 28 };
  const values = points.map((point) => point.value).filter((value) => value != null);
  if (values.length < 1) {
    container.innerHTML = '<div class="empty">还没有数据，先记几天。</div>';
    return;
  }
  let min = Math.min(...values);
  let max = Math.max(...values);
  if (max - min < 1) {
    min -= 0.5;
    max += 0.5;
  }
  min = Math.floor(min * 2) / 2;
  max = Math.ceil(max * 2) / 2;
  const x = (index) => pad.left + (index / Math.max(1, points.length - 1)) * (width - pad.left - pad.right);
  const y = (value) => pad.top + (1 - (value - min) / (max - min)) * (height - pad.top - pad.bottom);

  let svg = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="趋势图">`;
  for (let index = 0; index <= 3; index += 1) {
    const value = min + ((max - min) * index) / 3;
    const yy = y(value);
    svg += `<line class="grid" x1="${pad.left}" x2="${width - pad.right}" y1="${yy}" y2="${yy}"/>`;
    svg += `<text class="axis" x="${pad.left - 8}" y="${yy + 4}" text-anchor="end">${value.toFixed(1)}</text>`;
  }
  const showTarget = options.target != null && options.target >= min - 1.5 && options.target <= max + 1.5;
  if (showTarget) {
    const ty = y(options.target);
    svg += `<line class="target" x1="${pad.left}" x2="${width - pad.right}" y1="${ty}" y2="${ty}"/>`;
    svg += `<text class="target-label" x="${width - pad.right}" y="${ty - 6}" text-anchor="end">目标 ${options.target}</text>`;
  }
  points.forEach((point, index) => {
    if (point.value != null) {
      svg += `<circle cx="${x(index)}" cy="${y(point.value)}" r="2.4" fill="var(--muted)"/>`;
    }
  });
  const avgPoints = options.avg || [];
  const path = avgPoints
    .map((value, index) => (value == null ? null : `${x(index)},${y(value)}`))
    .filter(Boolean)
    .join(' L ');
  if (path) svg += `<path class="line" d="M ${path}" stroke="var(--accent)"/>`;
  const labels = [0, Math.floor((points.length - 1) / 2), points.length - 1];
  labels.forEach((index) => {
    const point = points[index];
    if (point) {
      svg += `<text class="axis" x="${x(index)}" y="${height - 8}" text-anchor="middle">${esc(point.label || point.date)}</text>`;
    }
  });
  svg += '</svg>';
  container.innerHTML = svg;
}

function photoCard(photo) {
  const status = photo.status === 'done' ? '已分析' : photo.status === 'error' ? '分析失败' : '待分析';
  const cls = photo.status === 'done' ? 'done' : photo.status === 'error' ? 'warn' : '';
  return `
    <div class="card photo">
      <img src="${esc(photo.url)}" alt="饮食照片" loading="lazy">
      <div class="row" style="justify-content:space-between;margin-top:10px">
        <span class="badge ${cls}">${status}</span>
        <button class="btn small ghost" data-act="delete-photo" data-id="${photo.id}">删除</button>
      </div>
      ${photo.analysis ? `<p class="photo-note">${esc(photo.analysis)}</p>` : ''}
    </div>
  `;
}

async function renderDiet() {
  if (!state.dietDate) state.dietDate = state.boot.today;
  const photos = await api(`/api/diet/photos?start=${state.dietDate}&end=${state.dietDate}`);
  $('#view').innerHTML = `
    <div class="card">
      <div class="card-head">
        <h2>饮食照片</h2>
        <input id="diet-date" class="select-input" type="date" value="${state.dietDate}">
      </div>
      <input id="diet-files" type="file" accept="image/*" capture="environment" multiple aria-label="选择饮食照片">
      <div class="row" style="margin-top:12px">
        <button class="btn primary" data-act="upload-diet">上传照片</button>
        <button class="btn" data-act="analyze-diet">立即分析</button>
      </div>
      <p class="muted" style="font-size:13px;margin-top:10px">${state.boot.analyzer_configured ? '分析模型已配置，每天 22:00 自动分析待处理照片。' : '分析模型未配置：在服务器设置 HEALTH_ANALYZER_URL、HEALTH_ANALYZER_MODEL 后生效。'}</p>
    </div>
    ${photos.length ? `<div class="photo-grid">${photos.map(photoCard).join('')}</div>` : '<div class="empty">这一天还没有上传照片。</div>'}
  `;
}

async function renderTrends() {
  const data = await api('/api/trends');
  state.trends = data;
  $('#streak-num').textContent = data.streak || 0;
  const last = data.weight[data.weight.length - 1];
  const targetWeight = state.boot.targets.target_weight;
  const summary = last
    ? `最新 ${last.value} kg · 7 日均 ${last.avg7 == null ? '—' : last.avg7} kg · 目标 ${targetWeight ?? '—'} kg`
    : '还没有晨重';
  const progressItems = data.progress.filter((item) => item.points.length >= 1);
  const progressOptions = progressItems
    .map((item) => `<option value="${item.id}">${esc(item.name)}</option>`)
    .join('');
  $('#view').innerHTML = `
    <div class="card">
      <div class="card-head"><h2>体重</h2><span class="muted" style="font-size:13px">${esc(summary)}</span></div>
      <div class="chart" id="weight-chart"></div>
      <div class="legend">
        <span><i style="background:var(--muted)"></i>每日</span>
        <span><i style="background:var(--accent)"></i>7 日均值</span>
        <span><i style="background:var(--primary)"></i>目标</span>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>腰围</h2></div>
      <div class="chart" id="waist-chart"></div>
    </div>

    <div class="card">
      <div class="card-head"><h2>训练依从性</h2><span class="muted" style="font-size:13px">最近 13 周</span></div>
      ${heatmap(data)}
      <div class="legend">
        <span><i class="i-logged"></i>只记录了饮食</span>
        <span><i class="i-done"></i>完成训练</span>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>动作进步</h2></div>
      ${progressItems.length ? `
        <select id="progress-select" class="select-input" aria-label="选择动作">${progressOptions}</select>
        <div class="chart" id="progress-chart" style="margin-top:12px"></div>
      ` : '<div class="empty">还没有训练明细。</div>'}
    </div>
  `;
  const avg = data.weight.map((point) => point.avg7);
  lineChart($('#weight-chart'), data.weight.map((point) => ({ date: point.date, label: fmtMD(point.date), value: point.value })), {
    avg,
    target: state.boot.targets.target_weight,
  });
  lineChart($('#waist-chart'), data.waist.map((point) => ({ date: point.date, label: fmtMD(point.date), value: point.waist_cm })), { height: 180 });
  if (progressItems.length) {
    const drawProgress = () => {
      const id = Number($('#progress-select').value);
      const item = data.progress.find((entry) => entry.id === id);
      const useWeight = item.points.some((point) => point.top_weight > 0);
      lineChart(
        $('#progress-chart'),
        item.points.map((point) => ({
          date: point.date,
          label: fmtMD(point.date),
          value: useWeight ? point.top_weight : point.top_reps,
        })),
        { height: 200 },
      );
    };
    $('#progress-select').addEventListener('change', drawProgress);
    drawProgress();
  }
}

function heatmap(data) {
  const today = parseISO(state.boot.today);
  const start = new Date(today);
  start.setDate(start.getDate() - 90);
  start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
  const done = new Set(data.session_dates);
  const logged = new Set(data.logged_dates);
  let html = '<div class="heat">';
  const cursor = new Date(start);
  while (cursor <= today) {
    const iso = toISO(cursor);
    let cls = '';
    if (done.has(iso)) cls = 'done';
    else if (logged.has(iso)) cls = 'logged';
    if (iso === state.boot.today) cls += ' today';
    html += `<span class="${cls}" title="${iso}"></span>`;
    cursor.setDate(cursor.getDate() + 1);
  }
  html += '</div>';
  return html;
}

async function renderReview() {
  if (!state.reviewWeek) state.reviewWeek = weekStartISO(state.boot.today);
  const data = await api(`/api/review/${state.reviewWeek}`);
  const stats = data.stats;
  const findings = data.findings || [];
  const confidence = stats.weight_count < 4 ? `本周晨重只记了 ${stats.weight_count} 天，均值仅供参考` : '';
  $('#view').innerHTML = `
    <div class="card">
      <div class="card-head">
        <h2>每周复盘</h2>
        <div class="week-nav">
          <button class="btn small ghost" data-act="week-prev" aria-label="上一周">←</button>
          <span class="label">${esc(stats.week_start.slice(5))} – ${esc(stats.week_end.slice(5))}</span>
          <button class="btn small ghost" data-act="week-next" aria-label="下一周">→</button>
        </div>
      </div>
      <div class="stats">
        <div class="stat"><div class="k">训练</div><div class="v">${stats.training_days}<small> 次</small></div></div>
        <div class="stat"><div class="k">平均晨重</div><div class="v">${stats.avg_weight ?? '—'}<small> kg</small></div></div>
        <div class="stat"><div class="k">平均热量</div><div class="v">${stats.avg_calories ?? '—'}<small> kcal</small></div></div>
        <div class="stat"><div class="k">平均蛋白</div><div class="v">${stats.avg_protein ?? '—'}<small> g</small></div></div>
      </div>
      ${stats.waist_cm != null ? `<p class="muted" style="margin-top:10px;font-size:13px">腰围 ${stats.waist_cm} cm</p>` : ''}
      ${(stats.avg_wake || stats.avg_sleep) ? `<p class="muted" style="margin-top:4px;font-size:13px">平均起床 ${stats.avg_wake || '—'} · 平均睡觉 ${stats.avg_sleep || '—'}</p>` : ''}
      ${confidence ? `<p class="muted" style="margin-top:4px;font-size:13px">${esc(confidence)}</p>` : ''}
    </div>

    <div class="card">
      <div class="card-head"><h2>需要关注</h2></div>
      ${findings.length ? `<div class="list">${findings.map((item) => `
        <div class="list-item"><span class="dot"></span><div><div class="t">${esc(item.title)}</div><div class="d">${esc(item.action)}</div></div></div>
      `).join('')}</div>` : '<div class="empty">本周没有明显问题。</div>'}
    </div>

    <div class="card">
      <div class="card-head"><h2>下周只改一件事</h2></div>
      <textarea id="adjustment" placeholder="例如：每天固定加一杯牛奶">${esc(data.review && data.review.adjustment ? data.review.adjustment : '')}</textarea>
      <div class="row" style="margin-top:12px">
        <button class="btn primary" data-act="save-adjustment">保存</button>
      </div>
    </div>
  `;
}

function planLabel(type) {
  return state.boot.plan_labels[type] || (type === 'extra' ? '额外动作' : type);
}

function ruleLabel(key) {
  return {
    morning_weight: '晨重未记',
    training_missing: '训练日没练',
    calories_low: '热量不足',
    protein_low: '蛋白质不足',
    no_data: '连续断记',
    weekly_training: '周训练不足',
    weight_flat: '体重不涨',
    waist_fast: '腰围增长过快',
  }[key] || key;
}

async function renderSettings() {
  const settings = await api('/api/settings');
  state.settings = settings;
  const targets = settings.targets || {};
  const days = settings.training_days || {};
  const alerts = settings.alerts || {};
  const rules = alerts.rules || {};
  const smtp = settings.smtp || {};
  const schedule = settings.schedule || {};
  const planChoices = [
    ['rest', '休息'],
    ['upper_a', '上肢 A'],
    ['upper_b', '上肢 B'],
    ['lower_a', '下肢 A'],
    ['lower_b', '下肢 B'],
    ['other', '自由训练'],
  ];
  const dayNames = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  $('#view').innerHTML = `
    <div class="card">
      <div class="card-head"><h2>目标</h2></div>
      <div class="fields">
        <label class="field">热量 kcal<input id="t-calories" type="number" step="50" value="${targets.calories ?? 3400}"></label>
        <label class="field">蛋白质 g<input id="t-protein" type="number" step="5" value="${targets.protein_g ?? 130}"></label>
        <label class="field">目标体重 kg<input id="t-weight" type="number" step="0.5" value="${targets.target_weight ?? 80}"></label>
        <label class="field">目标日期<input id="t-date" type="date" value="${esc(targets.target_date || '')}"></label>
      </div>
      <div class="row" style="margin-top:12px"><button class="btn primary" data-act="save-targets">保存目标</button></div>
    </div>

    <div class="card">
      <div class="card-head"><h2>训练日</h2></div>
      <div class="list">
        ${dayNames.map((name, index) => `
          <div class="switch-row" style="border:0;min-height:56px">
            <span>${name}</span>
            <select class="select-input" data-day="${index + 1}" style="min-width:140px">
              ${planChoices.map(([value, label]) => `<option value="${value}" ${((days[String(index + 1)] || 'rest') === value) ? 'selected' : ''}>${label}</option>`).join('')}
            </select>
          </div>
        `).join('')}
      </div>
      <div class="row" style="margin-top:12px"><button class="btn primary" data-act="save-days">保存训练日</button></div>
    </div>

    <div class="card">
      <div class="card-head"><h2>动作库</h2><span class="muted" style="font-size:13px">${(state.boot.exercises_all || []).filter((item) => item.active).length} 个</span></div>
      <details>
        <summary>查看与停用</summary>
        <div class="list" style="margin-top:10px">
          ${(state.boot.exercises_all || []).map((item) => `
            <div class="switch-row" style="border:0">
              <span>${esc(item.name)} <span class="muted" style="font-size:12px">${esc(planLabel(item.plan_type))}${item.active ? '' : ' · 已停用'}</span></span>
              <button class="btn small ghost" data-act="toggle-ex" data-id="${item.id}" data-active="${item.active ? 0 : 1}">${item.active ? '停用' : '启用'}</button>
            </div>
          `).join('')}
        </div>
      </details>
      <details style="margin-top:8px">
        <summary>添加动作</summary>
        <div class="fields" style="margin-top:10px">
          <label class="field">名称<input id="e-name" type="text"></label>
          <label class="field">所属计划<select id="e-plan" class="select-input">
            ${[['upper_a', '上肢 A'], ['upper_b', '上肢 B'], ['lower_a', '下肢 A'], ['lower_b', '下肢 B'], ['extra', '额外动作'], ['other', '自由训练']].map(([value, label]) => `<option value="${value}">${label}</option>`).join('')}
          </select></label>
          <label class="field">组数<input id="e-sets" type="number" value="4"></label>
          <label class="field">次数下限<input id="e-repmin" type="number" value="8"></label>
          <label class="field">次数上限<input id="e-repmax" type="number" value="12"></label>
          <label class="field">最小增量 kg<input id="e-inc" type="number" step="0.5" value="1"></label>
          <label class="field">起始重量 kg<input id="e-weight" type="number" step="0.5"></label>
          <label class="field">计量<select id="e-unit" class="select-input"><option value="reps">次数</option><option value="sec">秒</option></select></label>
        </div>
        <label class="field" style="margin-top:10px">要领<input id="e-instruction" type="text"></label>
        <div class="row" style="margin-top:12px"><button class="btn" data-act="create-exercise">添加动作</button></div>
      </details>
    </div>

    <div class="card">
      <div class="card-head"><h2>作息提醒</h2></div>
      <label class="switch-row">启用作息打卡提醒<input type="checkbox" id="sched-enabled" ${schedule.enabled ? 'checked' : ''}></label>
      <div class="fields" style="margin-top:12px">
        <label class="field">起床时间<input id="sched-wake" type="time" value="${esc(schedule.wake_time || '07:00')}"></label>
        <label class="field">睡觉时间<input id="sched-sleep" type="time" value="${esc(schedule.sleep_time || '23:30')}"></label>
        <label class="field">宽限分钟<input id="sched-grace" type="number" value="${schedule.grace_minutes ?? 15}"></label>
      </div>
      <div class="row" style="margin-top:12px"><button class="btn primary" data-act="save-schedule">保存作息</button></div>
    </div>

    <div class="card">
      <div class="card-head"><h2>预警</h2></div>
      <label class="switch-row">启用预警邮件<input type="checkbox" id="a-enabled" ${alerts.enabled ? 'checked' : ''}></label>
      <label class="field" style="margin-top:12px">适应期到<input id="a-adaptation" type="date" value="${esc(alerts.adaptation_until || '')}"></label>
      <div style="margin-top:10px">
        ${Object.keys(rules).map((key) => `
          <label class="switch-row">${esc(ruleLabel(key))}<input type="checkbox" data-rule="${key}" ${rules[key] ? 'checked' : ''}></label>
        `).join('')}
      </div>
      <div class="row" style="margin-top:12px"><button class="btn primary" data-act="save-alerts">保存预警</button></div>
    </div>

    <div class="card">
      <div class="card-head"><h2>邮件</h2><span class="badge ${smtp.configured ? 'done' : ''}">${smtp.configured ? '已配置' : '未配置'}</span></div>
      <div class="fields">
        <label class="field">SMTP 服务器<input id="m-host" type="text" value="${esc(smtp.host || '')}" placeholder="smtp.qq.com"></label>
        <label class="field">端口<input id="m-port" type="number" value="${smtp.port ?? 465}"></label>
        <label class="field">账号<input id="m-user" type="text" value="${esc(smtp.user || '')}"></label>
        <label class="field">授权码<input id="m-pass" type="password" value="" placeholder="留空表示不修改"></label>
        <label class="field">发件人<input id="m-sender" type="text" value="${esc(smtp.sender || '')}"></label>
        <label class="field">收件人<input id="m-recipient" type="text" value="${esc(smtp.recipient || '')}"></label>
      </div>
      <label class="switch-row" style="margin-top:10px">SSL<input type="checkbox" id="m-ssl" ${smtp.ssl !== false ? 'checked' : ''}></label>
      <div class="row" style="margin-top:12px">
        <button class="btn primary" data-act="save-smtp">保存邮件设置</button>
        <button class="btn" data-act="test-mail">发送测试邮件</button>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>数据</h2></div>
      <div class="row">
        <a class="btn" href="/api/export" download="health-export.json">导出 JSON</a>
      </div>
      <p class="muted" style="font-size:13px;margin-top:10px">服务器每天 03:00 自动导出备份到 data/backup/。</p>
    </div>

  `;
}

async function saveTargets() {
  await api('/api/settings', {
    method: 'PUT',
    body: {
      targets: {
        ...(state.settings.targets || {}),
        calories: numOrNull('#t-calories'),
        protein_g: numOrNull('#t-protein'),
        target_weight: numOrNull('#t-weight'),
        target_date: $('#t-date').value || null,
      },
    },
  });
  toast('目标已保存');
  state.boot.targets = { ...(state.boot.targets || {}), calories: numOrNull('#t-calories'), protein_g: numOrNull('#t-protein'), target_weight: numOrNull('#t-weight'), target_date: $('#t-date').value };
}

async function saveDays() {
  const days = {};
  $$('select[data-day]').forEach((select) => {
    days[select.dataset.day] = select.value;
  });
  await api('/api/settings', { method: 'PUT', body: { training_days: days } });
  state.boot.training_days = days;
  toast('训练日已保存');
}

async function saveSchedule() {
  const schedule = {
    ...(state.settings.schedule || {}),
    enabled: $('#sched-enabled').checked,
    wake_time: $('#sched-wake').value || '07:00',
    sleep_time: $('#sched-sleep').value || '23:30',
    grace_minutes: Number($('#sched-grace').value) || 0,
  };
  await api('/api/settings', { method: 'PUT', body: { schedule } });
  state.boot.schedule = schedule;
  toast('作息设置已保存');
}

async function saveAlerts() {
  const rules = {};
  $$('input[data-rule]').forEach((input) => {
    rules[input.dataset.rule] = input.checked;
  });
  const alerts = {
    ...(state.settings.alerts || {}),
    enabled: $('#a-enabled').checked,
    adaptation_until: $('#a-adaptation').value || null,
    rules,
  };
  await api('/api/settings', { method: 'PUT', body: { alerts } });
  toast('预警设置已保存');
}

async function saveSmtp() {
  const smtp = {
    host: $('#m-host').value.trim(),
    port: Number($('#m-port').value) || 465,
    user: $('#m-user').value.trim(),
    password: $('#m-pass').value,
    sender: $('#m-sender').value.trim(),
    recipient: $('#m-recipient').value.trim(),
    ssl: $('#m-ssl').checked,
  };
  await api('/api/settings', { method: 'PUT', body: { smtp } });
  toast('邮件设置已保存');
  await renderSettings();
}

async function onViewClick(event) {
  const button = event.target.closest('button');
  if (!button) return;
  try {
    if (button.dataset.meals !== undefined) {
      state.meals = Number(button.dataset.meals);
      $$('#meals button').forEach((item) => item.setAttribute('aria-pressed', String(Number(item.dataset.meals) === state.meals)));
      return;
    }
    if (button.dataset.plan) {
      if (button.dataset.plan !== state.session.plan_type) await switchPlan(button.dataset.plan);
      return;
    }
    const action = button.dataset.act;
    if (!action) return;
    if (action === 'w-up' || action === 'w-down') {
      const item = currentItem(button.dataset.ex);
      if (item) changeWeight(item, action === 'w-up' ? 1 : -1);
      return;
    }
    if (action === 'r-up' || action === 'r-down') {
      const item = currentItem(button.dataset.ex);
      if (!item) return;
      const index = Number(button.dataset.set);
      const set = item.sets[index];
      set.reps = Math.max(0, Math.min(999, (set.reps || 0) + (action === 'r-up' ? 1 : -1)));
      refreshItem(item);
      return;
    }
    if (action === 'same') {
      const item = currentItem(button.dataset.ex);
      if (!item || !item.previous) {
        toast('没有上次记录');
        return;
      }
      item.sets.forEach((set, index) => {
        const previous = item.previous.sets.find((entry) => entry.set_index === index + 1);
        if (previous) {
          set.weight = previous.weight;
          set.reps = previous.reps;
        }
      });
      refreshItem(item);
      return;
    }
    if (action === 'fill') {
      const item = currentItem(button.dataset.ex);
      if (!item) return;
      item.sets.forEach((set) => {
        set.reps = item.exercise.reps_max;
      });
      refreshItem(item);
      return;
    }
    if (action === 'remove-ex') {
      const id = Number(button.dataset.ex);
      state.session.items = state.session.items.filter((item) => item.exercise.id !== id);
      renderExercises();
      return;
    }
    if (action === 'add-ex') {
      const id = Number($('#add-ex').value);
      const exercise = state.boot.exercises.find((item) => item.id === id);
      if (!exercise) return;
      const sets = Array.from({ length: exercise.target_sets }, (_, index) => ({
        set_index: index + 1,
        weight: exercise.default_weight,
        reps: exercise.reps_max,
        left_reps: null,
      }));
      state.session.items.push({ exercise, sets, previous: null });
      renderExercises();
      return;
    }
    if (action === 'checkin') {
      await api(`/api/checkin/${button.dataset.kind}`, { method: 'POST' });
      toast(button.dataset.kind === 'wake' ? '起床已打卡' : '睡觉已打卡');
      await renderToday();
      return;
    }
    if (action === 'upload-diet') {
      const files = Array.from($('#diet-files').files || []);
      if (!files.length) {
        toast('先选择照片');
        return;
      }
      for (const file of files) {
        const form = new FormData();
        form.append('file', file);
        form.append('date_str', state.dietDate);
        await api('/api/diet/photos', { method: 'POST', body: form });
      }
      toast(`已上传 ${files.length} 张`);
      await renderDiet();
      return;
    }
    if (action === 'analyze-diet') {
      const result = await api('/api/diet/analyze', { method: 'POST' });
      toast(result.configured ? `已分析 ${result.analyzed} 张，待处理 ${result.pending} 张` : '分析模型未配置');
      await renderDiet();
      return;
    }
    if (action === 'delete-photo') {
      if (!window.confirm('删除这张饮食照片？')) return;
      await api(`/api/diet/photos/${button.dataset.id}`, { method: 'DELETE' });
      toast('已删除');
      await renderDiet();
      return;
    }
    if (action === 'save') {
      await saveToday();
      return;
    }
    if (action === 'delete-session') {
      await deleteSession();
      return;
    }
    if (action === 'week-prev' || action === 'week-next') {
      state.reviewWeek = shiftDate(state.reviewWeek, action === 'week-prev' ? -7 : 7);
      await renderReview();
      return;
    }
    if (action === 'save-adjustment') {
      await api(`/api/review/${state.reviewWeek}`, { method: 'PUT', body: { adjustment: $('#adjustment').value } });
      toast('复盘已保存');
      return;
    }
    if (action === 'toggle-ex') {
      await api(`/api/exercises/${button.dataset.id}/active`, {
        method: 'PUT',
        body: { active: button.dataset.active === '1' },
      });
      state.boot = await api('/api/bootstrap');
      await renderSettings();
      toast('动作库已更新');
      return;
    }
    if (action === 'create-exercise') {
      const name = $('#e-name').value.trim();
      if (!name) {
        toast('先填动作名称');
        return;
      }
      await api('/api/exercises', {
        method: 'POST',
        body: {
          name,
          plan_type: $('#e-plan').value,
          target_sets: numOrNull('#e-sets') || 4,
          reps_min: numOrNull('#e-repmin') || 8,
          reps_max: numOrNull('#e-repmax') || 12,
          min_increment: numOrNull('#e-inc') || 1,
          default_weight: numOrNull('#e-weight'),
          reps_unit: $('#e-unit').value,
          instruction: $('#e-instruction').value.trim(),
        },
      });
      state.boot = await api('/api/bootstrap');
      await renderSettings();
      toast('已添加动作');
      return;
    }
    if (action === 'save-targets') {
      await saveTargets();
      return;
    }
    if (action === 'save-days') {
      await saveDays();
      return;
    }
    if (action === 'save-schedule') {
      await saveSchedule();
      return;
    }
    if (action === 'save-alerts') {
      await saveAlerts();
      return;
    }
    if (action === 'save-smtp') {
      await saveSmtp();
      return;
    }
    if (action === 'test-mail') {
      const result = await api('/api/email/test', { method: 'POST' });
      toast(result.ok ? '测试邮件已发送' : `发送失败：${result.error}`);
      return;
    }

  } catch (error) {
    toast(error.message);
  }
}

function onViewInput(event) {
  const input = event.target;
  if (input.dataset.role === 'weight') {
    const item = currentItem(input.closest('[data-ex]').dataset.ex);
    if (!item) return;
    const value = input.value === '' ? null : Number(input.value);
    item.sets.forEach((set) => {
      set.weight = value;
    });
    item.sets.forEach((set, index) => {
      const target = $(`[data-role="set-weight"][data-set="${index}"]`, input.closest('[data-ex]'));
      if (target) target.value = set.weight ?? '';
    });
    updateBadge(item);
    return;
  }
  if (input.dataset.role === 'set-weight') {
    const item = currentItem(input.closest('[data-ex]').dataset.ex);
    if (!item) return;
    const index = Number(input.dataset.set);
    item.sets[index].weight = input.value === '' ? null : Number(input.value);
    updateBadge(item);
  }
}

function onViewChange(event) {
  if (event.target.id === 'diet-date') {
    state.dietDate = event.target.value || state.boot.today;
    renderDiet();
  }
}

document.addEventListener('DOMContentLoaded', () => {
  $$('.tabs button').forEach((button) => {
    button.addEventListener('click', () => renderTab(button.dataset.tab));
  });
  $('#view').addEventListener('click', onViewClick);
  $('#view').addEventListener('input', onViewInput);
  $('#view').addEventListener('change', onViewChange);
  boot();
});
