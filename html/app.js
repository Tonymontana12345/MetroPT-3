const elements = {
  simulatedTime: document.querySelector('#simulatedTime'),
  dataAsOf: document.querySelector('#dataAsOf'),
  totalRows: document.querySelector('#totalRows'),
  statePill: document.querySelector('#statePill'),
  replayStatus: document.querySelector('#replayStatus'),
  replayCount: document.querySelector('#replayCount'),
  replayProgress: document.querySelector('#replayProgress'),
  errorBanner: document.querySelector('#errorBanner'),
  activityList: document.querySelector('#activityList'),
  mainChart: document.querySelector('#mainChart'),
  startButton: document.querySelector('#startButton'),
  pauseButton: document.querySelector('#pauseButton'),
  resetButton: document.querySelector('#resetButton'),
  openAiButton: document.querySelector('#openAiButton'),
  modelInfoButton: document.querySelector('#modelInfoButton'),
  aiModal: document.querySelector('#aiModal'),
  closeModalButton: document.querySelector('#closeModalButton'),
  recordAnalysisButton: document.querySelector('#recordAnalysisButton'),
  runIdText: document.querySelector('#runIdText'),
  inspectionFlow: document.querySelector('#inspectionFlow'),
  inspectionBadge: document.querySelector('#inspectionBadge'),
  inspectionNoticeTitle: document.querySelector('#inspectionNoticeTitle'),
  inspectionNoticeText: document.querySelector('#inspectionNoticeText'),
  inspectionProgressText: document.querySelector('#inspectionProgressText'),
  inspectionProgress: document.querySelector('#inspectionProgress'),
  inspectionAsOf: document.querySelector('#inspectionAsOf')
};

const sensorConfig = {
  TP2: { valueId: 'valueTP2', sparkId: 'sparkTP2', color: '#08a69a', digits: 2 },
  TP3: { valueId: 'valueTP3', sparkId: 'sparkTP3', color: '#2878c8', digits: 2 },
  Oil_temperature: { valueId: 'valueOil', sparkId: 'sparkOil', color: '#e49a24', digits: 1 },
  Motor_current: { valueId: 'valueMotor', sparkId: 'sparkMotor', color: '#7d64c4', digits: 1 }
};

const statusLabels = {
  ready: '재생 준비',
  running: '재생 중',
  paused: '일시정지',
  complete: '재생 완료'
};

let pollInFlight = false;
let resettingReplay = false;
let replayVersion = 0;
let inspectionRunning = false;
let scheduleEnabled = false;
let scheduleChanging = false;
let scheduleVersion = 0;
const scheduleButton = document.querySelector('#scheduleButton');

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || `요청 실패 (${response.status})`);
  return payload;
}

function showError(error) {
  elements.errorBanner.textContent = `서버 연결 오류: ${error.message}`;
  elements.errorBanner.hidden = false;
}

function clearError() {
  elements.errorBanner.hidden = true;
}

function dateValue(value) {
  return new Date(String(value).replace(' ', 'T'));
}

function replayPercent(state) {
  if (state.status === 'complete') return 100;
  const start = dateValue(state.replay_start).getTime();
  const end = dateValue(state.replay_end).getTime();
  const current = dateValue(state.simulated_time).getTime();
  if (![start, end, current].every(Number.isFinite) || end <= start) return 0;
  return Math.max(0, Math.min(100, ((current - start) / (end - start)) * 100));
}

let scoreRules = {};

function renderRuleLabels(rules, selector) {
  const labels = {...rules, watch_minutes: rules.watch_seconds / 60, alarm_minutes: rules.alarm_seconds / 60};
  for (const node of document.querySelectorAll(selector)) {
    const text = String(labels[node.dataset.rule]);
    if (node.textContent !== text) node.textContent = text;
  }
}

function applyScoreRules(rules) {
  if (!rules || Object.entries(rules).every(([key, value]) => scoreRules[key] === value)) return;
  scoreRules = rules;
  renderRuleLabels(rules, '.modal [data-rule]');
}

function renderDashboard(payload, requestVersion) {
  applyScoreRules(payload.rules);
  clearError();
  const { state, latest, series, activity, total_rows: totalRows } = payload;
  reportDashboard = { asOf: state.simulated_time, latest };
  elements.simulatedTime.textContent = state.simulated_time;
  elements.dataAsOf.textContent = state.simulated_time;
  elements.totalRows.textContent = Number(totalRows).toLocaleString('ko-KR');
  elements.statePill.textContent = String(state.status).toUpperCase();
  elements.replayStatus.textContent = statusLabels[state.status] || state.status;
  elements.replayCount.textContent = `${Number(state.rows_replayed).toLocaleString('ko-KR')}행 재생`;
  elements.replayProgress.style.width = `${replayPercent(state)}%`;
  elements.startButton.disabled = state.status === 'running' || state.status === 'complete';
  elements.pauseButton.disabled = state.status !== 'running';

  Object.entries(sensorConfig).forEach(([key, config]) => {
    const valueNode = document.querySelector(`#${config.valueId}`);
    const value = latest ? Number(latest[key]) : NaN;
    valueNode.textContent = Number.isFinite(value) ? value.toFixed(config.digits) : '—';
    renderSparkline(document.querySelector(`#${config.sparkId}`), series.map(row => Number(row[key])), config.color);
  });

  renderInspection(payload.inspection, state.simulated_time);
  syncOpenReport(payload.inspection);
  if (!scheduleChanging && requestVersion === scheduleVersion) renderSchedule(payload.schedule);
  renderMainChart(series);
  renderActivity(activity);
}

function svgElement(name, attributes = {}) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', name);
  Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
  return node;
}

function normalizedPoints(values, width, height, padding = 2) {
  const finite = values.filter(Number.isFinite);
  if (!finite.length) return [];
  let min = Math.min(...finite);
  let max = Math.max(...finite);
  if (max === min) { min -= 1; max += 1; }
  return values.map((value, index) => {
    const x = padding + (index / Math.max(1, values.length - 1)) * (width - padding * 2);
    const y = padding + (1 - ((value - min) / (max - min))) * (height - padding * 2);
    return [x, y];
  });
}

function pointsAttribute(points) {
  return points.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(' ');
}

function renderSparkline(container, rawValues, color) {
  const values = rawValues.filter(Number.isFinite).slice(-20);
  container.replaceChildren();
  if (values.length < 2) return;
  const svg = svgElement('svg', { viewBox: '0 0 160 31', preserveAspectRatio: 'none', 'aria-hidden': 'true' });
  const points = normalizedPoints(values, 160, 31, 2);
  const areaPoints = [[points[0][0], 31], ...points, [points.at(-1)[0], 31]];
  svg.append(
    svgElement('polygon', { points: pointsAttribute(areaPoints), fill: color, opacity: '.08' }),
    svgElement('polyline', { points: pointsAttribute(points), fill: 'none', stroke: color, 'stroke-width': '1.5', 'vector-effect': 'non-scaling-stroke' })
  );
  container.append(svg);
}

function renderMainChart(series) {
  elements.mainChart.replaceChildren();
  if (!series || series.length < 2) {
    const message = document.createElement('div');
    message.className = 'empty-chart';
    message.textContent = '차트를 표시할 데이터가 부족합니다.';
    elements.mainChart.append(message);
    return;
  }

  const width = 720;
  const height = 250;
  const margins = { top: 10, right: 12, bottom: 30, left: 39 };
  const innerWidth = width - margins.left - margins.right;
  const innerHeight = height - margins.top - margins.bottom;
  const values = series.flatMap(row => [Number(row.TP2), Number(row.TP3)]).filter(Number.isFinite);
  let min = Math.min(...values);
  let max = Math.max(...values);
  const gap = Math.max(1, (max - min) * .12);
  min = Math.max(0, min - gap);
  max += gap;

  const x = index => margins.left + (index / Math.max(1, series.length - 1)) * innerWidth;
  const y = value => margins.top + (1 - ((value - min) / Math.max(.001, max - min))) * innerHeight;
  const svg = svgElement('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': '최근 24시간 TP2와 TP3 추이' });

  for (let index = 0; index <= 4; index += 1) {
    const py = margins.top + (index / 4) * innerHeight;
    const labelValue = max - (index / 4) * (max - min);
    svg.append(svgElement('line', { x1: margins.left, y1: py, x2: width - margins.right, y2: py, class: 'grid-line' }));
    const label = svgElement('text', { x: margins.left - 8, y: py + 3, 'text-anchor': 'end', class: 'axis-label' });
    label.textContent = labelValue.toFixed(1);
    svg.append(label);
  }

  const tickIndexes = [0, Math.floor((series.length - 1) / 4), Math.floor((series.length - 1) / 2), Math.floor((series.length - 1) * .75), series.length - 1];
  [...new Set(tickIndexes)].forEach(index => {
    const label = svgElement('text', { x: x(index), y: height - 8, 'text-anchor': index === 0 ? 'start' : (index === series.length - 1 ? 'end' : 'middle'), class: 'axis-label' });
    label.textContent = String(series[index].bucket).slice(11, 16);
    svg.append(label);
  });

  [['TP2', '#08a69a'], ['TP3', '#2878c8']].forEach(([key, color]) => {
    const points = series.map((row, index) => [x(index), y(Number(row[key]))]);
    const areaPoints = [[points[0][0], margins.top + innerHeight], ...points, [points.at(-1)[0], margins.top + innerHeight]];
    svg.append(svgElement('polygon', { points: pointsAttribute(areaPoints), fill: color, class: 'series-area' }));
    svg.append(svgElement('polyline', { points: pointsAttribute(points), stroke: color, class: 'series-line' }));
  });

  elements.mainChart.append(svg);
}

function renderActivity(activity) {
  elements.activityList.replaceChildren();
  activity.forEach((item, index) => {
    const row = document.createElement('div');
    row.className = 'activity-row';
    const icon = document.createElement('div');
    icon.className = 'activity-icon';
    icon.textContent = ['DB', '≤', 'AI'][index] || '•';
    const copy = document.createElement('div');
    copy.className = 'activity-copy';
    const title = document.createElement('strong');
    title.textContent = item.title;
    const detail = document.createElement('span');
    detail.textContent = item.detail;
    copy.append(title, detail);
    const state = document.createElement('span');
    state.className = 'activity-state';
    state.textContent = item.status;
    if (['정상', '관찰', '주의', '경보'].includes(item.status)) state.dataset.level = item.status;
    row.append(icon, copy, state);
    elements.activityList.append(row);
  });
}

async function refreshDashboard() {
  if (pollInFlight || resettingReplay) return;
  pollInFlight = true;
  try {
    const requestVersion = scheduleVersion;
    const version = replayVersion;
    const dashboard = await api('/api/dashboard');
    if (version === replayVersion) renderDashboard(dashboard, requestVersion);
  } catch (error) {
    showError(error);
  } finally {
    pollInFlight = false;
  }
}

async function controlReplay(action) {
  const reset = action === 'reset';
  if (resettingReplay) return;
  if (reset) {
    resettingReplay = true;
    replayVersion++;
    elements.resetButton.disabled = true;
    openReportButton.disabled = true;
    resetReportView();
  }
  try {
    clearError();
    await api(`/api/replay/${action}`, { method: 'POST', body: '{}' });
    if (reset) renderInspection({phase: 'idle'});
  } catch (error) {
    showError(error);
  } finally {
    if (reset) {
      resettingReplay = false;
      elements.resetButton.disabled = false;
      openReportButton.disabled = false;
    }
  }
  await refreshDashboard();
}

function setText(selector, value) {
  document.querySelector(selector).textContent = value || '—';
}

function dateRange(start, end) {
  return `${String(start).slice(0, 10)} ~ ${String(end).slice(0, 10)}`;
}

let currentInspection = { phase: 'idle' };
let currentClock = '';

function formatWatchMinutes(seconds) {
  if (seconds == null) return '—';
  return (seconds / 60).toLocaleString('ko-KR', {maximumFractionDigits: 2}) + '분';
}

function setLevelBadge(element, level, emptyText) {
  element.dataset.level = level || '';
  element.textContent = level || emptyText;
}

function renderInspection(info = { phase: 'idle' }, clock = currentClock) {
  currentInspection = info;
  currentClock = clock;
  const { phase, cursor, processed = 0, samples = 0 } = info;
  const available = phase === 'complete';
  const missing = Math.max(0, 60 - samples);
  const phaseLabels = { idle: '실행 전', importing: '과거 데이터 적재 중', scanning: '이력 점검 중', error: '점검 오류' };
  const period = available ? info.period_level : null;
  const status = available ? (period || '데이터 대기') : phaseLabels[phase];
  const score = value => available && value != null ? Number(value).toFixed(2) : '—';
  const cnn = score(info.cnn);
  const adjusted = score(info.adjusted);
  let message = '점검 창에서 수동 점검 또는 30분마다 점검을 선택하세요.';
  if (phase === 'importing') message = '4월 11일부터의 센서 기록을 DB에 준비하고 있습니다.';
  if (phase === 'scanning') message = '시연 시각까지 점검 중 · ' + processed.toLocaleString('ko-KR') + '개 관측 처리';
  if (phase === 'error') message = info.error || '점검 실행을 다시 눌러 주세요.';
  if (available) message = missing ? `연속 관측 ${samples}/60개 · ${missing}개 더 필요` : '';
  const stamp = available ? `점검 기준 ${info.as_of}` : '';
  setLevelBadge(document.querySelector('#analysisLevel'), period, status);
  setLevelBadge(elements.inspectionBadge, period, status);
  const reportButtonLevel = document.querySelector('#reportButtonLevel');
  setLevelBadge(reportButtonLevel, period, '');
  reportButtonLevel.hidden = !period;
  document.querySelector('#bannerLevel').textContent = status;
  document.querySelector('#inspectionBanner').dataset.level = period || '';
  setText('#analysisCnn', cnn);
  setText('#analysisAdjusted', adjusted);
  setText('#analysisComp', available && cursor ? (info.comp_check ? `점검 · +${scoreRules.comp_bonus ?? '—'}점` : '꺼짐') : '—');
  document.querySelector('#analysisMessage').textContent = message;
  document.querySelector('#analysisTime').textContent = stamp;
  elements.inspectionNoticeTitle.textContent = available ? '구간 판정' : message;
  let range = '';
  if (available && info.period_start) {
    range = info.timestamp && info.timestamp >= info.period_start
      ? `점검 구간 ${info.period_start} ~ ${info.timestamp}`
      : `점검 구간 ${info.period_start} ~ ${info.as_of} · 구간 내 측정값 없음`;
  }
  elements.inspectionNoticeText.textContent = available ? [range, message].filter(Boolean).join(' · ') : '';
  elements.inspectionFlow.hidden = phase === 'idle' || !inspectionMode;
  setText('#inspectionFlowTitle', available ? '점검 결과' : '점검 진행');
  elements.inspectionProgressText.hidden = available;
  elements.inspectionProgressText.textContent = processed.toLocaleString('ko-KR') + '행';
  elements.inspectionProgress.hidden = !['importing', 'scanning'].includes(phase);
  elements.inspectionAsOf.textContent = info.as_of || '—';
  setText('#modalCnn', cnn);
  setText('#modalAdjusted', adjusted);
  setText('#modalWatchDuration', available ? formatWatchMinutes(info.watch_seconds) : '—');
  elements.runIdText.textContent = available ? '' : status;
  elements.recordAnalysisButton.disabled = inspectionRunning || ['importing','scanning'].includes(phase);
  elements.recordAnalysisButton.textContent = '점검';
}

let inspectionMode = false;

function renderSchedule(schedule) {
  if (!schedule) return;
  scheduleEnabled = schedule.enabled;
  scheduleButton.disabled = scheduleChanging;
  scheduleButton.setAttribute('aria-pressed', String(scheduleEnabled));
  document.querySelector('#scheduleStatus').textContent = scheduleEnabled
    ? '자동 점검 켜짐 · 다음 점검 ' + schedule.next_due + ' (시연 시각)'
    : '자동 점검 꺼짐 · 시연 시각 기준';
}

async function changeSchedule() {
  if (scheduleChanging) return;
  scheduleChanging = true;
  scheduleButton.disabled = true;
  scheduleVersion++;
  try {
    const action = scheduleEnabled ? 'stop' : 'start';
    renderSchedule(await api('/api/analysis/schedule/' + action, { method: 'POST' }));
  } catch (error) {
    document.querySelector('#scheduleStatus').textContent = '자동 점검 설정 실패 · ' + error.message;
  } finally {
    scheduleVersion++;
    scheduleChanging = false;
    scheduleButton.disabled = false;
  }
}

async function openModelModal(showInspection = false) {
  inspectionMode = showInspection;
  elements.aiModal.hidden = false;
  document.body.style.overflow = 'hidden';
  document.querySelector('#modelMore').hidden = showInspection;
  setText('#modalTitle', showInspection ? 'AI 점검' : 'AI 모델 정보');
  renderInspection(currentInspection);
  try {
    const model = await api('/api/model');
    applyScoreRules(model.rules);
    setText('#modelName', model.model_name);
    setText('#modelType', model.model_type);
    setText('#trainRange', dateRange(model.train_start, model.train_end));
    setText('#validationRange', dateRange(model.validation_start, model.validation_end));
    setText('#testRange', model.test_start?.slice(0, 10));
    setText('#inputWindow', model.input_window);
    setText('#decisionPrinciple', model.decision_principle);
    setText('#outputMeaning', model.output_meaning);
    setText('#limitation', model.limitation);

  } catch (error) {
    elements.runIdText.textContent = error.message;
  }
}

function closeModelModal() {
  elements.aiModal.hidden = true;
  document.body.style.overflow = '';
}

async function recordAnalysis() {
  if (inspectionRunning || ['scanning', 'importing'].includes(currentInspection.phase)) return;
  inspectionMode = true;
  document.querySelector('#modelMore').hidden = true;
  setText('#modalTitle', 'AI 점검');
  inspectionRunning = true;
  elements.inspectionFlow.hidden = false;
  elements.recordAnalysisButton.disabled = true;
  try {
    const info = await api('/api/analysis', { method: 'POST', body: '{}' });
    renderInspection(info);
  } catch (error) {
    showError(error);
    elements.runIdText.textContent = error.message;
  } finally {
    inspectionRunning = false;
    elements.recordAnalysisButton.disabled = ['importing', 'scanning'].includes(currentInspection.phase);
  }
}

elements.startButton.addEventListener('click', () => controlReplay('start'));
elements.pauseButton.addEventListener('click', () => controlReplay('pause'));
elements.resetButton.addEventListener('click', () => controlReplay('reset'));
elements.openAiButton.addEventListener('click', () => openModelModal(true));
elements.modelInfoButton.addEventListener('click', () => openModelModal(false));
elements.closeModalButton.addEventListener('click', closeModelModal);
scheduleButton.addEventListener('click', changeSchedule);
elements.recordAnalysisButton.addEventListener('click', recordAnalysis);
elements.aiModal.addEventListener('click', event => { if (event.target === elements.aiModal) closeModelModal(); });
document.addEventListener('keydown', event => { if (event.key === 'Escape' && !elements.aiModal.hidden) closeModelModal(); });

const reportDialog = document.querySelector('#sensorReport');
const openReportButton = document.querySelector('#openReportButton');
const reportTime = document.querySelector('#reportTime');
const reportQuestion = document.querySelector('#reportQuestion');
const reportMessages = document.querySelector('#reportMessages');
const sendReportQuestion = document.querySelector('#sendReportQuestion');
const reportsByTime = new Map();
const filePreview = location.protocol === 'file:';
let reportDashboard = null;
let activeReport = null;

function appendReportQuestion(entry) {
  const message = document.createElement('p');
  message.className = 'report-message';
  message.textContent = `${entry.scope} · ${entry.question}`;
  const reply = document.createElement('p');
  reply.className = 'report-reply';
  reply.textContent = entry.answer;
  const source = document.createElement('small');
  source.textContent = [entry.provider, entry.model, entry.as_of, entry.source, entry.source_event_id].filter(Boolean).join(' · ');
  reply.append(source);
  reportMessages.append(message, reply);
  reportMessages.scrollTop = reportMessages.scrollHeight;
}

function alertDurationText(alert) {
  const start = alert.continued ? '구간 시작부터 이어짐 · ' : '';
  const ends = {gap: ' · 관측 중단', last_observation: ' · 마지막 관측까지'};
  return `${start}${alert.start} ~ ${alert.end} · ${formatWatchMinutes(alert.seconds)}${ends[alert.end_reason] || ''}`;
}

function exactDuration(seconds) {
  const minutes = Math.floor(seconds / 60);
  if (minutes && seconds % 60 === 0) return `${minutes}분`;
  return minutes ? `${minutes}분 ${seconds % 60}초` : `${seconds}초`;
}

function reportScoreRuns(snapshot) {
  // Both the chart and the saved snapshot end at the confirmed observation.
  // Only the chart's start is clipped when an event spans two inspections.
  const byEnd = new Map((snapshot?.event_snapshots || [])
    .filter(event => event.kind === 'score_above_threshold')
    .map(event => [event.confirmed_until, event]));
  return (snapshot?.above_80_runs || []).map(run => {
    const event = byEnd.get(run.end);
    return {...run, event: event && event.start_time <= run.start ? event : null};
  });
}

function runOutcome(run, rules) {
  const issued = ['주의', '경보'].includes(run.peak_level);
  let outcome;
  if (issued) outcome = `구간 중 ${run.peak_level} 판정`;
  else if (run.continued) outcome = '이전부터 지속 · 표시 구간 내 주의 없음';
  else if (run.seconds < rules.watch_seconds) outcome = `주의 기준 ${rules.watch_seconds / 60}분 미만`;
  else outcome = '지속시간 충족 후 새 CNN 점수로 주의가 확인되기 전';
  return outcome;
}

function scoreRunText(run, rules) {
  const ending = {ended: `${rules.watch_threshold}점 미만으로 내려감`, last_observation: '마지막 관측까지 지속', gap: '관측 중단'};
  const end = run.start.slice(0, 10) === run.end.slice(0, 10) ? run.end.slice(11) : run.end;
  return `${run.start} ~ ${end} · 점검 구간 내 ${exactDuration(run.seconds)} · ${ending[run.end_reason]} · ${runOutcome(run, rules)}`;
}

const runOrdinals = ['첫', '두', '세', '네', '다섯', '여섯', '일곱', '여덟', '아홉', '열'];

function scoreRunHeading(index, event) {
  const ordinal = runOrdinals[index];
  const label = ordinal ? `${ordinal} 번째 구간` : `${index + 1}번째 구간`;
  return event ? `${label} · 점검 당시 누적 ${exactDuration(event.duration_seconds)}` : label;
}

function renderRunTimeline(report, hasScores) {
  const crossings = document.querySelector('#reportCrossings');
  const runs = report.above_80_runs || [];
  const runRows = document.querySelector('#reportRunRows');
  runRows.replaceChildren();
  document.querySelector('#reportRuns').hidden = !report.inspected;
  if (!report.inspected) return;
  document.querySelector('#reportRunCount').textContent = hasScores || runs.length ? `${runs.length}회` : '집계 대기';
  if (!runs.length) {
    crossings.textContent = hasScores ? '이 점검에서 기준선 이상인 구간이 없습니다.' : '구간 횟수 집계에 필요한 점수가 없습니다.';
    return;
  }
  crossings.textContent = `새로 시작 ${report.above_80_entries}회　·　이전부터 이어짐 ${Number(report.above_80_carried)}회`;
  const start = dateValue(report.period_start).getTime();
  const span = dateValue(report.asOf).getTime() - start;
  const percent = stamp => span ? Math.max(0, Math.min(100, 100 * (dateValue(stamp).getTime() - start) / span)) : 50;
  const time = stamp => stamp.slice(0, 10) === report.asOf.slice(0, 10) ? stamp.slice(11) : stamp.slice(5);
  const axis = document.createElement('div');
  axis.className = 'run-axis';
  for (const stamp of [report.period_start, report.asOf]) {
    const tick = document.createElement('span');
    tick.textContent = time(stamp);
    axis.append(tick);
  }
  runRows.append(axis);
  // Stagger colliding labels while keeping every band at its true time.
  const lanes = [];
  for (const [index, run] of runs.entries()) {
    const left = percent(run.start), right = percent(run.end);
    const middle = (left + right) / 2;
    const width = 47;
    const labelLeft = Math.max(0, Math.min(100 - width, middle - width / 2));
    let lane = lanes.find(item => item.until + 2 <= labelLeft);
    if (!lane) {
      const element = document.createElement('div');
      element.className = 'run-lane';
      runRows.append(element);
      lane = {element, until: 0};
      lanes.push(lane);
    }
    lane.until = labelLeft + width;
    const band = document.createElement('span');
    band.className = 'run-band';
    band.dataset.end = run.end_reason;
    band.style.left = left + '%';
    band.style.width = (right - left) + '%';
    band.title = scoreRunText(run, report.rules);
    const identity = document.createElement(run.event ? 'button' : 'div');
    identity.className = 'score-event';
    identity.dataset.runIndex = index;
    identity.style.marginLeft = labelLeft + '%';
    identity.style.width = width + '%';
    identity.style.setProperty('--anchor', (middle - labelLeft) / width * 100 + '%');
    const title = document.createElement('strong');
    title.textContent = scoreRunHeading(index) + ' · ' + exactDuration(run.seconds);
    const times = document.createElement('span');
    times.textContent = `${time(run.start)} – ${time(run.end)}`;
    const state = document.createElement('span');
    state.className = 'run-status';
    state.textContent = {ended: `${report.rules.watch_threshold}점 미만으로 종료`, gap: '관측 중단',
      last_observation: '마지막 관측까지 지속'}[run.end_reason];
    const rule = document.createElement('small');
    rule.textContent = runOutcome(run, report.rules);
    identity.append(title, times, state, rule);
    if (run.event && run.event.duration_seconds !== run.seconds) {
      const total = document.createElement('small');
      total.textContent = `이전부터 이어짐 · 누적 ${exactDuration(run.event.duration_seconds)}`;
      identity.append(total);
    }
    if (run.event) {
      identity.type = 'button';
      identity.title = `센서 실측값 보기 · ${run.event.event_id}`;
      identity.setAttribute('aria-controls', 'eventSensors');
      identity.setAttribute('aria-pressed', 'false');
      identity.addEventListener('click', () => {
        if (report.selectedRun === index) {
          report.selectedRun = null;
          identity.setAttribute('aria-pressed', 'false');
          clearEventSensors();
          updateChatControls(report);
          return;
        }
        report.selectedRun = index;
        updateChatControls(report);
        showEventSensors(report, index, identity);
      });
      band.addEventListener('click', () => identity.click());
    }
    lane.element.append(band, identity);
  }
}

function renderReportHistory(report, hasScores) {
  const history = document.querySelector('#reportAlertHistory');
  const rows = document.querySelector('#reportAlertRows');
  renderRunTimeline(report, hasScores);
  history.hidden = !report.inspected;
  rows.replaceChildren();
  if (!report.inspected) return;
  const alerts = report.alerts;
  const watches = alerts.filter(alert => alert.level === '주의').length;
  document.querySelector('#reportAlertSummary').textContent = hasScores || alerts.length
    ? `주의 ${watches}구간 · 경보 ${alerts.length - watches}구간` : '판정 가능한 관측이 없습니다.';
  for (const alert of alerts) {
    const row = document.createElement('p');
    const badge = document.createElement('strong');
    badge.className = 'analysis-level';
    badge.dataset.level = badge.textContent = alert.level;
    row.append(badge, document.createTextNode(alertDurationText(alert)));
    rows.append(row);
  }
}

function renderScoreChart(report) {
  const chart = document.querySelector('#reportScoreChart');
  const result = report.result;
  const periodBadge = document.querySelector('#reportPeriodLevel');
  setLevelBadge(periodBadge, report.period_level, report.inspected ? '데이터 대기' : '점검 전');
  const fmt = v => v == null ? '—' : v.toFixed(2);
  document.querySelector('#reportScores').textContent = report.inspected
    ? `CNN 원점수 ${fmt(result?.cnn)} · 보정점수 ${fmt(result?.adjusted)} · 보정점수 ${report.rules.watch_threshold}점 이상 지속시간 ${formatWatchMinutes(result?.watch_seconds)}` : '';
  chart.replaceChildren();
  const end = report.inspected ? dateValue(report.asOf).getTime() : null;
  const start = report.inspected ? dateValue(report.period_start).getTime() : null;
  const span = end - start;
  const timeLabel = t => new Date(t).toLocaleTimeString('ko-KR', {hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit'});
  document.querySelector('#reportChartRange').textContent = report.inspected
    ? `${report.period_start} ~ ${report.period_start.slice(0, 10) === report.asOf.slice(0, 10) ? report.asOf.slice(11) : report.asOf} (${formatWatchMinutes(span / 1000)})` : '';
  const rows = report.series || [];
  const hasScores = rows.some(r => r.cnn != null);
  renderReportHistory(report, hasScores);
  document.querySelector('#reportLegend').hidden = !hasScores;
  if (!hasScores && !report.alerts?.length) {
    chart.textContent = report.inspected ? '이 구간에 계산된 점수가 없습니다.' : '점검을 실행하면 점수 그래프가 표시됩니다.';
    return;
  }

  const svg = svgElement('svg', {viewBox: '0 0 540 188', role: 'img', 'aria-label': `점검 구간 점수 추이. 파란 막대는 ${report.rules.watch_threshold}점 이상, 주황은 주의, 빨강은 경보 구간`});
  const x = t => span ? 32 + 488 * (t - start) / span : 276;
  const y = v => 140 - 1.27 * v;
  const label = (px, py, value, anchor) => {
    const node = svgElement('text', {x: px, y: py, 'text-anchor': anchor, class: 'axis-label'});
    node.textContent = value;
    svg.append(node);
  };
  for (const alert of report.alerts) {
    const left = x(dateValue(alert.start).getTime()), right = x(dateValue(alert.end).getTime());
    const band = svgElement('rect', {x: left, y: 10, width: Math.max(1, right - left), height: 130,
      fill: alert.level === '주의' ? '#ffad59' : '#ee515e', opacity: 0.4});
    const title = svgElement('title');
    title.textContent = alert.level + ' · ' + alertDurationText(alert);
    band.append(title);
    svg.append(band);
  }
  for (const v of [0, 50, report.rules.watch_threshold, report.rules.alarm_threshold]) {
    svg.append(svgElement('line', {x1:32, x2:520, y1:y(v), y2:y(v), class:'grid-line'}));
    label(27, y(v)+3, v, 'end');
  }
  const axisTime = t => span >= 86400000 ? new Date(t).toLocaleDateString('ko-KR', {month:'numeric',day:'numeric'}) + ' ' + timeLabel(t) : timeLabel(t);
  let lastNumberX = -Infinity;
  for (const [index, run] of (report.above_80_runs || []).entries()) {
    const left = x(dateValue(run.start).getTime()), right = x(dateValue(run.end).getTime());
    const middle = (left + right) / 2;
    const group = svgElement('g', {class: 'crossing-marker'});
    if (run.event) {
      group.style.cursor = 'pointer';
      group.append(svgElement('rect', {x: left - 3, y: 144, width: Math.max(7, right - left + 6),
        height: 23, fill: 'transparent'}));
      group.addEventListener('click', () => document.querySelector(`#reportRunRows button[data-run-index="${index}"]`).click());
    }
    const title = svgElement('title');
    title.textContent = `${scoreRunHeading(index, run.event)} · ${scoreRunText(run, report.rules)}`;
    group.append(title, svgElement('line', {x1:left, x2:Math.max(right,left+1), y1:150, y2:150,
      stroke:'#2866a2', 'stroke-width':5, 'stroke-linecap':'round'}));
    if (middle - lastNumberX >= 16) {
      const number = svgElement('text', {x:middle, y:165, 'text-anchor':'middle', fill:'#225d96', 'font-size':10});
      number.textContent = String(index + 1);
      group.append(number);
      lastNumberX = middle;
    }
    svg.append(group);
  }
  if (span) {
    label(32, 182, axisTime(start), 'start');
    label(520, 182, axisTime(end), 'end');
  }
  label(276, 182, axisTime(start + span / 2), 'middle');
  for (const [key, color] of [['cnn', '#087f77'], ['adjusted', '#744697']]) {
    let path = '', previous = null;
    for (const row of rows) {
      const t = dateValue(row.timestamp).getTime();
      if (row[key] == null) { previous = null; continue; }
      const px = x(t).toFixed(2), py = y(row[key]).toFixed(2);
      if (previous === null || t - previous > 15000) {
        path += `M${px} ${py} `;
        svg.append(svgElement('circle', {cx:px, cy:py, r:1.4, fill:color}));
      } else {
        path += `H${px} V${py} `;
      }
      previous = t;
    }
    svg.append(svgElement('path', {d:path, fill:'none', stroke:color, 'stroke-width':key === 'cnn' ? 2.5 : 1.7,
      'stroke-dasharray': key === 'adjusted' ? '5 3' : 'none'}));
  }
  chart.append(svg);
}

function renderReport() {
  const report = reportsByTime.get(reportTime.value);
  activeReport = report;
  renderScoreChart(report);
  const latest = report.latest;
  const readings = document.querySelector('#reportReadings');
  readings.replaceChildren();
  const sampleTime = document.querySelector('#reportSampleTime');
  sampleTime.textContent = latest
    ? `최근 측정 시각 · ${latest.timestamp}`
    : '이 시각까지 수집된 측정값이 없습니다.';
  if (reportTime.value === 'preview') {
    sampleTime.textContent = filePreview
      ? '파일 미리보기입니다. 실제 측정값은 로컬 서버에서 확인할 수 있습니다.'
      : '측정 데이터를 기다리는 중입니다. 대시보드 연결 후 보고서를 다시 열어 주세요.';
  }
  document.querySelector('#liveReportLink').hidden = !filePreview;
  if (latest) {
    for (const [key, label, unit] of [
      ['TP2', '압축기 압력', 'bar'], ['TP3', '공압 패널 압력', 'bar'],
      ['Oil_temperature', '오일 온도', '°C'], ['Motor_current', '모터 전류', 'A']
    ]) {
      const pair = document.createElement('div');
      const name = document.createElement('dt');
      const value = document.createElement('dd');
      name.textContent = label;
      value.textContent = `${latest[key].toLocaleString('ko-KR', { maximumFractionDigits: 4 })} ${unit}`;
      pair.append(name, value);
      readings.append(pair);
    }
  }
  reportMessages.replaceChildren();
  report.questions.forEach(appendReportQuestion);
  reportQuestion.value = report.draft;
  updateChatControls(report);
}

function updateChatControls(report) {
  const scope = report.selectedRun == null ? '보고서 전체' : scoreRunHeading(report.selectedRun);
  document.querySelector('#chatAvailability').textContent = !report.inspected
    ? '점검이 완료된 보고서에서 질문을 보낼 수 있습니다.'
    : `${scope} · ${report.chatError || (report.sending ? '점검 근거를 확인하는 중…' : '판정 이유나 센서 변화를 질문하세요.')}`;
  reportQuestion.disabled = !report.inspected || Boolean(report.sending);
  sendReportQuestion.disabled = reportQuestion.disabled || !report.draft.trim();
}

function resetReportView() {
  reportRequest++;
  if (reportDialog.open) reportDialog.close();
  reportsByTime.clear();
  reportTime.replaceChildren();
  reportDashboard = null;
  lastCompletedReport = null;
  clearReportContents();
}

let reportRequest = 0;
let lastCompletedReport = null;
let followLatestReport = true;

function clearReportContents() {
  activeReport = null;
  clearEventSensors();
  renderScoreChart({inspected: false});
  document.querySelector('#reportReadings').replaceChildren();
  document.querySelector('#reportSampleTime').textContent = '';
  reportMessages.replaceChildren();
  reportQuestion.value = '';
  reportQuestion.disabled = true;
  sendReportQuestion.disabled = true;
  document.querySelector('#chatAvailability').textContent = '';
}

function syncOpenReport(inspection) {
  if (inspection?.phase === 'idle') {
    if (lastCompletedReport && reportDialog.open) {
      reportsByTime.clear();
      reportTime.replaceChildren();
      followLatestReport = true;
      showReport();
    }
    lastCompletedReport = null;
    return;
  }
  if (inspection?.phase !== 'complete' || inspection.as_of === lastCompletedReport) return;
  lastCompletedReport = inspection.as_of;
  if (reportDialog.open && followLatestReport) showReport();
  else if (reportDialog.open && !Array.from(reportTime.options).some(o => o.value === inspection.as_of)) {
    reportTime.add(new Option(inspection.as_of, inspection.as_of), 0);
  }
}

async function showReport(selected) {
  const request = ++reportRequest;
  clearReportContents();
  document.querySelector('#reportScoreChart').textContent = '점검 결과를 불러오는 중입니다.';
  try {
    const snapshot = !filePreview && await api('/api/inspection-report' +
      (selected ? '?as_of=' + encodeURIComponent(selected) : ''));
    if (request !== reportRequest || !reportDialog.open) return;
    if (snapshot?.rules) renderRuleLabels(snapshot.rules, '#sensorReport [data-rule]');
    const inspected = Boolean(snapshot?.as_of);
    const asOf = inspected ? snapshot.as_of : reportDashboard?.asOf || 'preview';
    const latest = inspected ? snapshot.latest : reportDashboard?.latest;
    const options = inspected ? [...snapshot.times] : [asOf];
    if (inspected && lastCompletedReport > options[0]) options.unshift(lastCompletedReport);
    reportTime.replaceChildren(...options.map(t => new Option(t === 'preview' ? '미리보기' : t, t)));
    reportTime.value = asOf;
    const saved = reportsByTime.get(asOf) || {questions: [], draft: ''};
    Object.assign(saved, snapshot, {above_80_runs: reportScoreRuns(snapshot), asOf, latest, inspected, selectedRun: null});
    reportsByTime.set(asOf, saved);
    renderReport();
  } catch (error) {
    if (request !== reportRequest || !reportDialog.open) return;
    reportDialog.close();
    showError(error);
  }
}

function openReport() {
  if (resettingReplay) return;
  followLatestReport = true;
  reportTime.replaceChildren();
  reportDialog.showModal();
  showReport();
}

openReportButton.addEventListener('click', openReport);

document.querySelector('#closeReport').addEventListener('click', () => reportDialog.close());
reportTime.addEventListener('change', () => {
  followLatestReport = reportTime.selectedIndex === 0;
  showReport(reportTime.value);
});
reportQuestion.addEventListener('input', () => {
  if (!activeReport) return;
  activeReport.draft = reportQuestion.value;
  activeReport.chatError = '';
  updateChatControls(activeReport);
});
document.querySelector('#reportQuestionForm').addEventListener('submit', async event => {
  event.preventDefault();
  const report = activeReport;
  const question = reportQuestion.value.trim();
  if (!report?.inspected || report.sending || !question) return;
  const index = report.selectedRun;
  const eventId = index == null ? null : report.above_80_runs[index].event.event_id;
  const scope = index == null ? '보고서 전체' : scoreRunHeading(index);
  report.sending = true;
  report.chatError = '';
  updateChatControls(report);
  try {
    const receipt = await api('/api/report-chat', {
      method: 'POST', body: JSON.stringify({question, as_of: report.asOf, event_id: eventId})
    });
    const entry = {...receipt, scope};
    report.questions.push(entry);
    report.draft = receipt.status === 'needs_event' ? question : '';
    if (activeReport === report) {
      appendReportQuestion(entry);
      reportQuestion.value = report.draft;
    }
  } catch (error) {
    report.chatError = `전송 실패 · ${error.message}`;
  } finally {
    report.sending = false;
    if (activeReport === report) updateChatControls(report);
  }
});

if (filePreview) {
  elements.errorBanner.textContent = '파일 미리보기 · 실제 센서값과 재생 기능은 로컬 대시보드에서 사용할 수 있습니다. ';
  const link = document.createElement('a');
  link.href = 'http://127.0.0.1:8000/';
  link.textContent = '로컬 대시보드 열기';
  elements.errorBanner.append(link);
  elements.errorBanner.hidden = false;
} else {
  refreshDashboard().then(() => {
    if (location.hash === '#report' && !reportDialog.open) openReport();
  });
  window.setInterval(refreshDashboard, 800);
}
