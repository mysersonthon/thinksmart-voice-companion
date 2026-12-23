// M2-7: Dad & Little Crab (小螃蟹) speaker role theme, voiceprint enrollment UI, and quiet greeting.
(() => {
  const DEFAULT_SPEAKER = {
    role: 'dad',
    label: '爸爸',
    source: 'default',
    enrolled: { dad: false, crab: false },
    enrolling: null,
    auto_greet: true,
    greeting: false,
    greet_text: '',
    model_ready: false,
  };

  function normalizeSpeaker(ui) {
    const raw = (ui && ui.status && ui.status.speaker) || {};
    const role = raw.role === 'crab' ? 'crab' : 'dad';
    return {
      role,
      label: raw.label || (role === 'crab' ? '小螃蟹' : '爸爸'),
      source: raw.source || 'default',
      enrolled: Object.assign({ dad: false, crab: false }, raw.enrolled || {}),
      enrolling: raw.enrolling || null,
      auto_greet: raw.auto_greet !== false,
      greeting: Boolean(raw.greeting),
      greet_text: raw.greet_text || '',
      model_ready: Boolean(raw.model_ready),
    };
  }

  function createPetRole(doc, options = {}) {
    const body = doc && doc.body;
    const postFn = options.post || (typeof fetch === 'function'
      ? (url, data) => fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data || {}),
      }).then(r => r.json()).catch(() => ({ ok: false }))
      : () => Promise.resolve({ ok: false }));
    const toastFn = options.toast || (() => {});

    let lastSpeaker = normalizeSpeaker(null);
    let lastClientState = 'idle';
    let demoOverrides = null;

    const el = id => (doc && typeof doc.getElementById === 'function' ? doc.getElementById(id) : null);

    function applyBodyState(sp, clientState) {
      if (!body) return;
      if (body.dataset) body.dataset.role = sp.role;
      if (body.classList) {
        const showGreet = Boolean(sp.greeting && clientState === 'idle' && !body.classList.contains('sleeping'));
        body.classList.toggle('pet-greeting', showGreet);
      }
    }

    function renderTopPill(sp) {
      const pill = el('rolePill');
      const label = el('roleLabel');
      if (pill && pill.classList) pill.classList.toggle('crab', sp.role === 'crab');
      if (label) label.textContent = sp.role === 'crab' ? '小螃蟹模式' : '爸爸模式';
    }

    function renderGreetBubble(sp, clientState) {
      const bubble = el('petGreetBubble');
      if (!bubble) return;
      const show = Boolean(sp.greeting && sp.greet_text && clientState === 'idle');
      bubble.hidden = !show;
      if (show) bubble.textContent = sp.greet_text;
    }

    function renderEnrollment(sp) {
      const btnDad = el('roleBtnDad');
      const btnCrab = el('roleBtnCrab');
      if (btnDad && btnDad.classList) btnDad.classList.toggle('on', sp.role === 'dad');
      if (btnCrab && btnCrab.classList) btnCrab.classList.toggle('on', sp.role === 'crab');

      const dadStatus = el('enrollDadStatus');
      const crabStatus = el('enrollCrabStatus');
      const dadBtn = el('enrollDadBtn');
      const crabBtn = el('enrollCrabBtn');
      const delDad = el('delDadBtn');
      const delCrab = el('delCrabBtn');

      if (dadStatus) dadStatus.textContent = sp.enrolled.dad ? '已记住爸爸的声音' : '未录入（可说“我是爸爸”切换）';
      if (crabStatus) crabStatus.textContent = sp.enrolled.crab ? '已记住小螃蟹的声音' : '未录入（可说“我是小螃蟹”切换）';
      if (dadBtn) {
        dadBtn.textContent = sp.enrolled.dad ? '重录' : '录 4 秒';
        dadBtn.disabled = Boolean(sp.enrolling);
      }
      if (crabBtn) {
        crabBtn.textContent = sp.enrolled.crab ? '重录' : '录 4 秒';
        crabBtn.disabled = Boolean(sp.enrolling);
      }
      if (delDad) delDad.hidden = !sp.enrolled.dad || Boolean(sp.enrolling);
      if (delCrab) delCrab.hidden = !sp.enrolled.crab || Boolean(sp.enrolling);

      const box = el('enrollBox');
      if (box) {
        box.hidden = !sp.enrolling;
        if (sp.enrolling) {
          const hint = el('enrollHint');
          const fill = el('enrollFill');
          const pct = Math.max(0, Math.min(100, Number(sp.enrolling.progress || 0)));
          if (hint) {
            hint.textContent = `正在记住「${sp.enrolling.label}」的声音（${pct}%）：请靠近屏幕自然说 3~5 秒，比如“你好小麦，我是${sp.enrolling.label}”`;
          }
          if (fill && fill.style) fill.style.transform = `scaleX(${pct / 100})`;
        }
      }

      const greetSw = el('autoGreetSwitch');
      const greetNote = el('autoGreetNote');
      if (greetSw && typeof greetSw.setAttribute === 'function') {
        greetSw.setAttribute('aria-checked', String(sp.auto_greet));
      }
      if (greetNote) {
        if (!sp.auto_greet) {
          greetNote.textContent = '已关闭：平时需要喊“小麦小麦”或点屏幕唤醒。';
        } else if (!sp.enrolled.crab) {
          greetNote.textContent = '已开启：先为“小螃蟹”录一段声音，安静 15 分钟后初次听到她说话就会亮屏变粉轻声问好；22:00~07:00 睡眠时段保持静默。';
        } else {
          greetNote.textContent = '已开启：安静/熄屏 15 分钟后，初次认出小螃蟹说话会亮屏变粉轻声问好，说完进入 90 分钟长冷却期防打扰；睡眠时段静默。';
        }
      }
    }

    function sync(ui, clientState = 'idle') {
      lastClientState = clientState || 'idle';
      const base = normalizeSpeaker(ui);
      lastSpeaker = demoOverrides ? Object.assign({}, base, demoOverrides) : base;
      applyBodyState(lastSpeaker, lastClientState);
      renderTopPill(lastSpeaker);
      renderGreetBubble(lastSpeaker, lastClientState);
      renderEnrollment(lastSpeaker);
    }

    async function selectRole(role) {
      if (options.isDemo && options.isDemo()) {
        demoOverrides = Object.assign({}, demoOverrides || {}, { role, label: role === 'crab' ? '小螃蟹' : '爸爸' });
        sync({ status: { speaker: Object.assign({}, lastSpeaker, demoOverrides) } }, lastClientState);
        toastFn(`已切换到${role === 'crab' ? '小螃蟹' : '爸爸'}模式`);
        return { ok: true };
      }
      const r = await postFn('/api/speaker/select', { role });
      if (r && r.ok !== false) toastFn(`已切换到${role === 'crab' ? '小螃蟹' : '爸爸'}模式`);
      else toastFn((r && r.error) || '切换角色失败', 'error');
      return r;
    }

    async function startEnroll(role) {
      if (options.isDemo && options.isDemo()) {
        toastFn('演示模式不录音，请在真机设置页录 4 秒声音');
        return { ok: false };
      }
      const r = await postFn('/api/speaker/enroll/start', { role });
      if (r && r.ok === false) toastFn(r.error || '无法开始录音', 'error');
      return r;
    }

    async function cancelEnroll() {
      return postFn('/api/speaker/enroll/cancel', {});
    }

    async function deleteVoiceprint(role) {
      const r = await postFn('/api/speaker/delete', { role });
      if (r && r.ok !== false) toastFn(`已清除${role === 'crab' ? '小螃蟹' : '爸爸'}的声音`);
      return r;
    }

    async function toggleAutoGreet() {
      const next = !lastSpeaker.auto_greet;
      if (options.isDemo && options.isDemo()) {
        demoOverrides = Object.assign({}, demoOverrides || {}, { auto_greet: next });
        sync({ status: { speaker: Object.assign({}, lastSpeaker, demoOverrides) } }, lastClientState);
        return { ok: true };
      }
      const r = await postFn('/api/speaker/settings', { auto_greet: next });
      if (r && r.ok === false) toastFn(r.error || '保存失败', 'error');
      return r;
    }

    function attach() {
      const on = (id, fn) => {
        const node = el(id);
        if (node && typeof node.addEventListener === 'function') node.addEventListener('click', fn);
      };
      on('rolePill', () => selectRole(lastSpeaker.role === 'crab' ? 'dad' : 'crab'));
      on('roleBtnDad', () => selectRole('dad'));
      on('roleBtnCrab', () => selectRole('crab'));
      on('enrollDadBtn', () => startEnroll('dad'));
      on('enrollCrabBtn', () => startEnroll('crab'));
      on('delDadBtn', () => deleteVoiceprint('dad'));
      on('delCrabBtn', () => deleteVoiceprint('crab'));
      on('enrollCancelBtn', () => cancelEnroll());
      on('autoGreetSwitch', () => toggleAutoGreet());
    }

    function setDemoState(patch) {
      demoOverrides = patch ? Object.assign({}, patch) : null;
    }

    return {
      attach,
      sync,
      selectRole,
      startEnroll,
      cancelEnroll,
      deleteVoiceprint,
      toggleAutoGreet,
      setDemoState,
      getState: () => Object.assign({}, lastSpeaker),
    };
  }

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    const petRole = createPetRole(document, {
      isDemo: () => typeof DEMO !== 'undefined' && DEMO !== null,
      toast: (msg, kind) => (typeof toast === 'function' ? toast(msg, kind) : undefined),
    });
    petRole.attach();
    window.PetRole = petRole;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      normalizeSpeaker,
      createPetRole,
    };
  }
})();
