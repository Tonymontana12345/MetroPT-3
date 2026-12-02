let sensorRequest = 0;

function clearEventSensors() {
  sensorRequest++;
  document.querySelector('#eventSensors').hidden = true;
  document.querySelector('#eventSensorCharts').replaceChildren();
  document.querySelector('#eventSensorRange').textContent = '';
}

function sensorFigure(channel, readings, start, end, reference) {
  const figure = document.createElement('figure');
  const caption = document.createElement('figcaption');
  caption.textContent = `${channel.label} · ${channel.column} (${channel.unit})`;
  const svg = svgElement('svg', {viewBox: '0 0 500 98', role: 'img', 'aria-label': caption.textContent});
  const samples = readings.map((row, i) => {
    const phase = reference.phases[i];
    const group = reference.groups[phase];
    return {row, time: dateValue(row.timestamp).getTime(), value: row[channel.column],
      phase, limits: group?.limits[channel.column], median: group?.median?.[channel.column],
      referenceCount: group?.samples};
  }).filter(sample => Number.isFinite(sample.value));
  figure.append(caption, svg);
  if (!samples.length) {
    svg.remove();
    figure.append('측정값이 없습니다.');
    return figure;
  }
  const number = n => n.toLocaleString('ko-KR', {maximumFractionDigits: 5});
  const ranges = new Map();
  for (const {limits, phase} of samples) {
    if (limits) ranges.set(phase.split('/').slice(0, 2).join('/'), limits);
  }
  // Scale from the fixed catalogue of April limits, independent of this event's readings.
  const bounds = [...ranges.values()];
  let low = Infinity, high = -Infinity;
  for (const [lower, upper] of bounds) {
    low = Math.min(low, lower);
    high = Math.max(high, upper);
  }
  if (!bounds.length) {
    for (const {value} of samples) { low = Math.min(low, value); high = Math.max(high, value); }
  } else {
    const note = document.createElement('span');
    note.className = 'sensor-limits';
    note.textContent = [...ranges].map(([state, [lo, hi]]) =>
      `고정 범위 ${number(lo)} ~ ${number(hi)} ${channel.unit} (COMP/DV ${state})`).join(' · ');
    caption.append(note);
  }
  const spread = high - low || Math.max(Math.abs(high) * .05, .001);
  const step = 10 ** Math.floor(Math.log10(spread)) / 2;
  low = Math.floor((low - spread * .1) / step) * step;
  high = Math.ceil((high + spread * .1) / step) * step;
  const label = (x, y, anchor, text) => {
    const node = svgElement('text', {x, y, 'text-anchor': anchor, class: 'sensor-axis'});
    node.textContent = text;
    svg.append(node);
  };
  const y = n => high === low ? 40 : 68 - (n - low) / (high - low) * 56;
  for (const tick of new Set([low, high])) {
    svg.append(svgElement('line', {x1: 64, x2: 487, y1: y(tick), y2: y(tick), class: 'grid-line'}));
    label(59, y(tick) + 4, 'end', number(tick));
  }
  const from = dateValue(start).getTime(), to = dateValue(end).getTime();
  const xAt = time => to === from ? 276 : 64 + 423 * (time - from) / (to - from);
  for (const [i, sample] of samples.entries()) {
    if (!sample.limits) continue;
    const [lower, upper] = sample.limits;
    const x = xAt(sample.time);
    const next = samples[i + 1];
    const width = next && next.time - sample.time <= 15000 ? xAt(next.time) - x : 2;
    svg.append(svgElement('rect', {x: x - (width === 2 ? 1 : 0), y: y(upper), width,
      height: Math.max(1.5, y(lower) - y(upper)), class: 'sensor-band'}));
  }
  const typical = svgElement('path', {class: 'sensor-typical'});
  const path = svgElement('path', {class: 'sensor-trace'});
  svg.append(typical, path);
  let previous = null;
  let previousMedianTime = null, previousState = null;
  const commands = [], trend = [];
  let offscaleCount = 0;
  for (const {row, value, time, phase, limits, median, referenceCount} of samples) {
    const x = xAt(time);
    const state = phase?.split('/').slice(0, 2).join('/');
    if (Number.isFinite(median) && median >= low && median <= high) {
      const continuous = previousMedianTime !== null && time - previousMedianTime <= 15000 && previousState === state;
      trend.push(continuous ? `H${x} V${y(median)}` : `M${x},${y(median)} h0`);
      previousMedianTime = time;
    } else previousMedianTime = null;
    previousState = state;
    const offscale = value < low || value > high;
    const cy = y(Math.min(high, Math.max(low, value)));
    if (!offscale) commands.push(`${previous === null || time - previous > 15000 ? 'M' : 'L'}${x.toFixed(2)},${cy.toFixed(2)}`);
    const measured = Number(value.toFixed(10));
    const outside = limits && (measured < limits[0] || measured > limits[1]);
    const dot = offscale
      ? svgElement('path', {d: `M${x},${cy} l-4,${value > high ? 6 : -6} h8 Z`})
      : svgElement('circle', {cx: x, cy, r: outside ? 4 : 2.8});
    dot.setAttribute('class', outside ? 'sensor-point outside' : 'sensor-point');
    const title = svgElement('title');
    title.textContent = `${row.timestamp} · ${number(value)} ${channel.unit}`;
    if (limits) {
      const [comp, dv, minute] = phase.split('/');
      title.textContent += ` · 고정 범위 ${number(limits[0])} ~ ${number(limits[1])} ${channel.unit}`
        + ` · COMP ${comp}, DV_eletric ${dv} · 기준 관측 ${referenceCount}건`;
      if (Number.isFinite(median)) {
        const phaseTime = minute === '10' ? '10분 이상' : `${minute}분대`;
        title.textContent += ` · 전환 후 ${phaseTime} 중앙값 ${number(median)} ${channel.unit}`;
      }
      if (outside) {
        const above = measured > limits[1];
        const delta = above ? measured - limits[1] : limits[0] - measured;
        title.textContent += ` · ${above ? '상한 초과' : '하한 미달'} ${number(delta)} ${channel.unit}`;
      }
    } else {
      title.textContent += ' · 비교 기준 부족';
    }
    dot.append(title);
    svg.append(dot);
    if (offscale) offscaleCount++;
    previous = offscale ? null : time;
  }
  typical.setAttribute('d', trend.join(' '));
  path.setAttribute('d', commands.join(' '));
  label(64, 92, 'start', start.slice(11));
  if (from !== to) label(487, 92, 'end', end.slice(11));
  const stats = reference.summary[channel.column];
  const details = document.createElement('p');
  const parts = [`비교 ${stats.compared}건 중 이탈 ${stats.above + stats.below}건`];
  if (stats.above) parts.push(`상한 초과 ${stats.above}건 · 최대 +${number(stats.max_above)} ${channel.unit}`);
  if (stats.below) parts.push(`하한 미달 ${stats.below}건 · 최대 −${number(stats.max_below)} ${channel.unit}`);
  if (stats.compared < samples.length) parts.push(`비교 기준 부족 ${samples.length - stats.compared}건`);
  if (offscaleCount) parts.push(`축 밖 ${offscaleCount}건 · 삼각형에서 실측값 확인`);
  details.textContent = parts.join(' / ');
  details.className = 'sensor-deviation';
  figure.append(details);
  return figure;
}

async function showEventSensors(report, index, button) {
  const request = ++sensorRequest;
  const event = report.above_80_runs[index].event;
  const panel = document.querySelector('#eventSensors');
  const range = document.querySelector('#eventSensorRange');
  const charts = document.querySelector('#eventSensorCharts');
  for (const other of document.querySelectorAll('#reportRunRows button')) {
    other.setAttribute('aria-pressed', String(other === button));
  }
  document.querySelector('#eventSensorsTitle').textContent = scoreRunHeading(index) + ' 센서 실측값';
  range.textContent = '측정값을 불러오는 중입니다.';
  charts.replaceChildren();
  panel.hidden = false;
  panel.scrollIntoView({block: 'nearest'});
  try {
    const params = new URLSearchParams({as_of: report.asOf, event_id: event.event_id});
    const data = await api('/api/event-sensors?' + params);
    if (request !== sensorRequest || !reportDialog.open) return;
    range.textContent = `점검 ${data.as_of} · 관측 ${data.readings.length}건\n${data.start_time} ~ ${data.confirmed_until} · 누적 ${exactDuration(event.duration_seconds)}`;
    if (!data.readings.length) {
      charts.textContent = '이 구간에 저장된 측정값이 없습니다.';
      return;
    }
    const ref = data.reference;
    if (ref?.method !== 'fixed_valve_state') {
      charts.textContent = '고정 범위 그래프를 사용하려면 시연 서버를 다시 시작한 뒤 구간을 열어 주세요.';
      return;
    }
    const legend = document.createElement('p');
    legend.className = 'sensor-reference-key';
    legend.textContent = ref.message || `4월 1~10일 기준 · 파란 띠는 같은 밸브 상태에서 관측된 가운데 95%\n초록 실선은 실측값 · 보라 점선은 같은 경과시간대의 중앙값 · 빨간 점은 고정 범위 밖`;
    charts.replaceChildren(legend, ...data.channels.map(channel =>
      sensorFigure(channel, data.readings, data.start_time, data.confirmed_until, ref)));
  } catch (error) {
    if (request === sensorRequest && reportDialog.open) range.textContent = error.message;
  }
}
