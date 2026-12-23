// Indoor air quality compact card (#airCard) and detail drawer (#airSheet).
// UMD pattern matching pet-role.js so Node unit tests can require() it directly.
(() => {
  const DEFAULT_ORDER = ['temperature', 'humidity', 'co2', 'tvoc', 'pm25', 'pm10'];
  const DEFAULT_TITLES = {
    temperature: { label: '温度', sub: '室内体感温度', unit: '°C' },
    humidity: { label: '湿度', sub: '相对湿度', unit: '%' },
    co2: { label: '二氧化碳 CO₂', sub: '通风与含氧量', unit: 'ppm' },
    tvoc: { label: 'TVOC', sub: '建议参考 ≤300 ppb', unit: 'ppb' },
    pm25: { label: 'PM2.5', sub: '细颗粒物', unit: 'µg/m³' },
    pm10: { label: 'PM10', sub: '可吸入颗粒物', unit: 'µg/m³' },
  };
  const ASK_AIR_TEXT = '现在屋里空气和温湿度怎么样？需要开窗或除湿吗？';
  const ALERT_DURATION_MS = 5000;

  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;',
  }[c]));

  function normLevel(level) {
    if (level === 'alert') return 'bad';
    return level === 'ok' || level === 'warn' || level === 'bad' || level === 'offline' ? level : 'offline';
  }

  function isAbnormalLevel(level) {
    return level === 'warn' || level === 'bad' || level === 'alert';
  }

  function isAbnormalAir(air) {
    if (!air || !air.online) return false;
    return isAbnormalLevel(air.worst_level) || isAbnormalLevel(air.overall && air.overall.level);
  }

  /**
   * Normalize raw air.view() payload into a predictable view model.
   */
  function normalizeAir(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const overallRaw = raw.overall && typeof raw.overall === 'object' ? raw.overall : {};
    const overallLevel = normLevel(overallRaw.level || raw.worst_level || (raw.online ? 'ok' : 'offline'));
    const overallLabel = overallRaw.label || (overallLevel === 'offline' ? '暂无数据' : '良好');
    const worstLevel = normLevel(raw.worst_level || overallLevel);
    const spotRaw = raw.spotlight && typeof raw.spotlight === 'object' ? raw.spotlight : {};
    const spotlight = {
      key: spotRaw.key || 'air',
      label: spotRaw.label || '空气',
      feeling: spotRaw.feeling || (overallLevel === 'offline' ? '暂无' : '清新'),
      sub: spotRaw.sub || (overallLevel === 'offline' ? '暂无数据' : 'CO₂/TVOC 正常'),
      level: normLevel(spotRaw.level || overallLevel),
    };
    const order = Array.isArray(raw.order) && raw.order.length ? raw.order.slice() : DEFAULT_ORDER.slice();
    const rawMetrics = raw.metrics && typeof raw.metrics === 'object' ? raw.metrics : {};
    const metrics = {};
    for (const key of order) {
      const m = rawMetrics[key] && typeof rawMetrics[key] === 'object' ? rawMetrics[key] : {};
      const meta = DEFAULT_TITLES[key] || { label: key, sub: '', unit: '' };
      const valid = Boolean(m.valid);
      const ratioNum = Number(m.ratio);
      metrics[key] = {
        key,
        label: m.label || meta.label,
        sub: m.sub || meta.sub,
        value: m.value ?? null,
        display: m.display != null && m.display !== '' ? String(m.display) : (m.value != null ? String(m.value) : '—'),
        unit: m.unit != null ? String(m.unit) : meta.unit,
        level: normLevel(m.level || (valid ? 'ok' : 'offline')),
        feeling: m.feeling || (valid ? '正常' : (Number(m.warmup_seconds) > 0 ? '预热中' : '暂无数据')),
        advice: m.advice || (valid ? '' : (Number(m.warmup_seconds) > 0 ? `传感器预热中（约 ${Math.ceil(Number(m.warmup_seconds))} 秒）` : '等待传感器上报')),
        ratio: Number.isFinite(ratioNum) ? Math.max(0, Math.min(1, ratioNum)) : 0,
        valid,
        warmup_seconds: Math.max(0, Math.ceil(Number(m.warmup_seconds) || 0)),
      };
    }
    return {
      online: Boolean(raw.online),
      proactive_voice: raw.proactive_voice !== false,
      updated_at: Number(raw.updated_at) || 0,
      overall: { level: overallLevel, label: overallLabel },
      worst_level: worstLevel,
      spotlight,
      headline: raw.headline || (overallLevel === 'offline' ? '传感器暂未就绪' : '室内舒适 · 空气清新'),
      advice: raw.advice || '',
      metrics,
      order,
    };
  }

  /**
   * Format sensor update timestamp as concise Chinese relative time.
   */
  function formatUpdatedAt(updatedAt, nowSec = Math.floor(Date.now() / 1000)) {
    if (!updatedAt) return '尚未更新';
    const diff = Math.max(0, Math.round(nowSec - updatedAt));
    if (diff < 15) return '刚刚更新';
    if (diff < 60) return `${diff} 秒前更新`;
    if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前更新`;
    return `${Math.floor(diff / 3600)} 小时前更新`;
  }

  /**
   * Format compact metric readout for the 3-cell home strip.
   */
  function formatCompactMetric(metric, kind) {
    if (!metric || !metric.valid) {
      return {
        value: '—',
        feeling: metric && metric.warmup_seconds > 0 ? '预热中' : '暂无',
        level: 'offline',
      };
    }
    const suffix = kind === 'temperature' ? '°' : kind === 'humidity' ? '%' : (metric.unit || '');
    return {
      value: `${metric.display}${suffix}`,
      feeling: metric.feeling || '舒适',
      level: metric.level || 'ok',
    };
  }

  /**
   * Build HTML for a single 2x3 detail metric card.
   */
  function renderMetricCardHtml(metric) {
    const valid = Boolean(metric.valid);
    const pct = Math.max(2, Math.min(98, Math.round((metric.ratio || 0) * 100)));
    const statusText = metric.warmup_seconds > 0 ? `预热中 ${metric.warmup_seconds} 秒` : '暂无数据';
    const valHtml = valid
      ? `<b>${esc(metric.display)}</b><span>${esc(metric.unit)}</span>`
      : `<b>—</b><small class="air-m-status">${esc(statusText)}</small>`;
    return `<article class="air-m-card" data-key="${esc(metric.key)}" data-level="${esc(metric.level)}">`
      + `<div class="air-m-head">`
      + `<div class="air-m-title"><b>${esc(metric.label)}</b>${metric.sub ? `<small>${esc(metric.sub)}</small>` : ''}</div>`
      + `<span class="air-pill" data-level="${esc(metric.level)}">${esc(metric.feeling)}</span>`
      + `</div>`
      + `<div class="air-m-val">${valHtml}</div>`
      + `<div class="air-scale${valid ? '' : ' is-off'}">`
      + `<div class="air-scale-track"><i class="seg-ok"></i><i class="seg-warn"></i><i class="seg-bad"></i></div>`
      + `<span class="air-scale-marker" style="left:${pct}%"></span>`
      + `</div>`
      + `<div class="air-m-tip">${esc(metric.advice || '状态正常')}</div>`
      + `</article>`;
  }

  /**
   * Create the air quality widget controller bound to DOM document.
   */
  function createAirWidget(doc, options = {}) {
    const el = id => (doc && typeof doc.getElementById === 'function' ? doc.getElementById(id) : null);
    const toastFn = options.toast || (() => {});
    const isDemoFn = options.isDemo || (() => false);
    const postFn = options.post || (() => Promise.resolve({ ok: false }));
    const postJsonFn = options.postJson || postFn;

    let currentAir = null;
    let activeAlert = null;
    let alertTimer = null;
    let pulseTimer = null;
    let wasAbnormal = false;

    function addClass(node, cls) {
      if (node && node.classList && !node.classList.contains(cls)) node.classList.add(cls);
    }

    function removeClass(node, cls) {
      if (node && node.classList && node.classList.contains(cls)) node.classList.remove(cls);
    }

    function pulseBriefly(card) {
      if (!card || !card.classList) return;
      if (doc && doc.body && doc.body.classList && doc.body.classList.contains('screen-off')) return;
      removeClass(card, 'is-pulsing');
      if (typeof card.offsetWidth === 'number') void card.offsetWidth;
      addClass(card, 'is-pulsing');
      clearTimeout(pulseTimer);
      pulseTimer = setTimeout(() => {
        pulseTimer = null;
        removeClass(card, 'is-pulsing');
      }, ALERT_DURATION_MS);
    }

    function setAttr(node, name, val) {
      if (!node) return;
      if (node.dataset && name.startsWith('data-')) {
        node.dataset[name.slice(5)] = val;
      }
      if (typeof node.setAttribute === 'function') node.setAttribute(name, val);
    }

    function setText(id, value) {
      const node = el(id);
      if (node) node.textContent = value;
    }

    function renderCompactCard(air) {
      const card = el('airCard');
      if (!card) return;
      const abnormal = isAbnormalAir(air);
      if (!abnormal && !activeAlert) {
        wasAbnormal = false;
        clearTimeout(pulseTimer);
        pulseTimer = null;
        removeClass(card, 'is-pulsing');
        card.hidden = true;
        return;
      }
      const justEntered = abnormal && !wasAbnormal;
      wasAbnormal = abnormal;
      card.hidden = false;
      const cardLevel = activeAlert
        ? normLevel(activeAlert.level || 'warn')
        : normLevel(air.worst_level || (air.overall && air.overall.level) || 'warn');
      setAttr(card, 'data-level', cardLevel);
      const summary = activeAlert
        ? (activeAlert.headline || activeAlert.advice || '空气质量异常')
        : (air.headline || (air.spotlight && `${air.spotlight.label}${air.spotlight.feeling}`) || '空气异常');
      setText('airHeadline', summary);
      if (justEntered && !activeAlert) pulseBriefly(card);
    }

    function renderDetailSheet(air) {
      if (!air) return;
      const statusText = air.online ? '传感器在线' : '传感器离线或预热中';
      setText('airSheetSub', `${statusText} · ${formatUpdatedAt(air.updated_at)}`);

      const badge = el('airSheetOverallBadge');
      if (badge) {
        badge.textContent = air.overall.label;
        setAttr(badge, 'data-level', air.overall.level);
      }
      setText('airSheetHeadline', air.headline);
      setText('airSheetAdvice', air.advice || '当前室内空气指标已更新');

      const sw = el('airVoiceSwitch');
      if (sw) setAttr(sw, 'aria-checked', String(Boolean(air.proactive_voice)));

      const grid = el('airGrid');
      if (grid) {
        grid.innerHTML = air.order.map(k => renderMetricCardHtml(air.metrics[k])).join('');
      }
    }

    function sync(rawAir) {
      currentAir = normalizeAir(rawAir);
      renderCompactCard(currentAir);
      renderDetailSheet(currentAir);
      return currentAir;
    }

    function onAlert(alert) {
      if (!alert || typeof alert !== 'object') return;
      if (!isAbnormalLevel(alert.level || 'warn')) return;
      activeAlert = alert;
      renderCompactCard(currentAir);
      const card = el('airCard');
      pulseBriefly(card);
      clearTimeout(alertTimer);
      alertTimer = setTimeout(() => {
        activeAlert = null;
        removeClass(card, 'is-pulsing');
        renderCompactCard(currentAir);
      }, ALERT_DURATION_MS);
    }

    function openSheet(open) {
      const sheet = el('airSheet');
      if (!sheet || !sheet.classList) return;
      const show = Boolean(open);
      sheet.classList.toggle('on', show);
      setAttr(sheet, 'aria-hidden', String(!show));
      if (show && currentAir) renderDetailSheet(currentAir);
    }

    async function toggleVoice() {
      const next = !(currentAir && currentAir.proactive_voice);
      if (currentAir) {
        currentAir = Object.assign({}, currentAir, { proactive_voice: next });
        renderDetailSheet(currentAir);
      }
      if (isDemoFn()) {
        await postFn('/api/air/settings', { proactive_voice: next });
        toastFn(next ? '已开启异常语音提醒' : '已关闭异常语音提醒');
        return { ok: true, proactive_voice: next };
      }
      const r = await postJsonFn('/api/air/settings', { proactive_voice: next });
      if (r && r.air) sync(r.air);
      else if (r && r.ok === false && currentAir) {
        currentAir = Object.assign({}, currentAir, { proactive_voice: !next });
        renderDetailSheet(currentAir);
      }
      if (r && r.ok !== false) toastFn(next ? '已开启异常语音提醒' : '已关闭异常语音提醒');
      return r;
    }

    function askAssistant() {
      openSheet(false);
      return postFn('/api/text', { text: ASK_AIR_TEXT });
    }

    async function speakSummary() {
      if (isDemoFn()) {
        await postFn('/api/air/speak');
        toastFn('演示模式：正在播报当前空气质量评估');
        return { ok: true };
      }
      const r = await postJsonFn('/api/air/speak', {});
      if (r && r.ok !== false) toastFn('正在为你播报室内空气评估');
      return r;
    }

    function attach() {
      const card = el('airCard');
      if (card && typeof card.addEventListener === 'function') {
        card.addEventListener('click', e => {
          if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
          if (currentAir || activeAlert) openSheet(true);
        });
        card.addEventListener('keydown', e => {
          if ((e.key === 'Enter' || e.key === ' ') && (currentAir || activeAlert)) {
            e.preventDefault();
            openSheet(true);
          }
        });
      }
      const onClick = (id, fn) => {
        const node = el(id);
        if (node && typeof node.addEventListener === 'function') {
          node.addEventListener('click', e => {
            if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
            fn();
          });
        }
      };
      onClick('airSheetClose', () => openSheet(false));
      onClick('airCloseBtn', () => openSheet(false));
      onClick('airVoiceSwitch', () => toggleVoice());
      onClick('airAskBtn', () => askAssistant());
      onClick('airSpeakBtn', () => speakSummary());
    }

    return {
      attach,
      sync,
      onAlert,
      openSheet,
      toggleVoice,
      askAssistant,
      speakSummary,
      getState: () => currentAir,
    };
  }

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    const airWidget = createAirWidget(document, {
      isDemo: () => typeof DEMO !== 'undefined' && DEMO !== null,
      toast: (msg, kind) => (typeof toast === 'function' ? toast(msg, kind) : undefined),
      post: (url, body) => (typeof post === 'function'
        ? post(url, body)
        : fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body || {}),
        }).then(r => r.json()).catch(() => ({ ok: false }))),
      postJson: (url, body) => (typeof postJson === 'function'
        ? postJson(url, body)
        : fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body || {}),
        }).then(r => r.json()).catch(() => ({ ok: false }))),
    });
    airWidget.attach();
    window.AirWidget = airWidget;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      ASK_AIR_TEXT,
      isAbnormalAir,
      normalizeAir,
      formatUpdatedAt,
      formatCompactMetric,
      renderMetricCardHtml,
      createAirWidget,
    };
  }
})();
