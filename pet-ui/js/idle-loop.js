/**
 * 🌲 projects/pet-ui/js/idle-loop.js
 * 桌面 AI 灵动萌宠 - 闲置自主漫游行为树与打盹状态机
 * 
 * 核心特性:
 * 1. 四阶段自主闲置状态机:
 *    - awake (0~60s): 精神清醒、好奇张望、伸懒腰、30s 内必有自主小动作
 *    - bored (60~180s): 无聊发呆、轻微叹气、打小哈欠
 *    - drowsy (180~300s): 困倦耷拉、眼皮沉重、眨眼变缓
 *    - sleeping (>300s): 深度睡眠闭眼、Zzz 粒子浮动、进入休眠打呼噜
 * 2. 毫秒级瞬间唤醒: wake() 接口在 50ms 内清除粒子并将眼睛开合度恢复至 100%
 * 3. 极速虚拟时间步进: advanceTime(ms) 支持无头单测超光速模拟
 * 4. 规范 UMD 模块导出，完美协同 Node.js 单测与浏览器渲染循环
 */

(function (root, factory) {
  const exported = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.IdleLoop = exported;
  } else {
    root.IdleLoop = exported;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const DEFAULT_OPTIONS = {
    minActionInterval: 6000,
    maxActionInterval: 12000,
    boredThreshold: 60000,
    drowsyThreshold: 180000,
    sleepThreshold: 300000
  };

  const ACTION_POOLS = {
    awake: ['look_around', 'stretch', 'peek', 'sigh', 'yawn'],
    bored: ['sigh', 'look_around', 'yawn', 'stretch'],
    drowsy: ['yawn', 'sigh']
  };

  function triggerGaze(engine, x, y) {
    if (engine && engine.lookAt) {
      engine.lookAt(x, y);
    }
  }

  const ACTION_CONFIGS = {
    stretch: {
      duration: 2000,
      init: () => ({ modifiers: { scaleY: 1.15, openness: 1.05 } })
    },
    sigh: {
      duration: 2200,
      init: () => ({ modifiers: { offsetY: 10, scaleY: 0.9, openness: 0.88 } })
    },
    yawn: {
      duration: 2400,
      init: () => ({ modifiers: { openness: 0.3 } })
    },
    look_around: {
      duration: 1800,
      init: (engine) => {
        triggerGaze(engine, Math.random() * 1.0 - 0.5, Math.random() * 0.6 - 0.3);
        return { modifiers: {} };
      }
    },
    peek: {
      duration: 1500,
      init: (engine) => {
        const rx = Math.random() > 0.5 ? 0.65 : -0.65;
        triggerGaze(engine, rx, -0.2);
        return { modifiers: {} };
      }
    }
  };

  function updateYawnModifiers(act) {
    const prog = act.elapsed / act.duration;
    if (prog > 0.3 && prog < 0.7) {
      act.modifiers = { openness: 1.25, scaleY: 1.12 };
    } else if (prog >= 0.7) {
      act.modifiers = { openness: 0.95, scaleY: 1.0 };
    }
  }

  function resetActionGaze(actName, engine) {
    if (actName === 'look_around' || actName === 'peek') {
      triggerGaze(engine, 0, 0);
    }
  }

  function applyModifiers(base, modifiers) {
    if (!modifiers) return;
    if (modifiers.openness !== undefined) {
      base.openness *= modifiers.openness;
    }
    if (modifiers.scaleY !== undefined) {
      base.scaleY *= modifiers.scaleY;
    }
    if (modifiers.offsetY !== undefined) {
      base.offsetY += modifiers.offsetY;
    }
  }

  function resolveBaseParams(emotionEngine, side) {
    const base = {
      openness: 1.0,
      curvatureTop: 0.0,
      curvatureBottom: 0.0,
      tilt: 0.0,
      scaleX: 1.0,
      scaleY: 1.0,
      offsetX: 0,
      offsetY: 0
    };

    if (emotionEngine && emotionEngine.getCurrentParams) {
      const p = emotionEngine.getCurrentParams();
      if (p && p[side]) {
        Object.assign(base, p[side]);
      }
    }
    return base;
  }

  class IdleLoop {
    constructor(options = {}) {
      this.minActionInterval = options.minActionInterval || DEFAULT_OPTIONS.minActionInterval;
      this.maxActionInterval = options.maxActionInterval || DEFAULT_OPTIONS.maxActionInterval;
      this.boredThreshold = options.boredThreshold || DEFAULT_OPTIONS.boredThreshold;
      this.drowsyThreshold = options.drowsyThreshold || DEFAULT_OPTIONS.drowsyThreshold;
      this.sleepThreshold = options.sleepThreshold || DEFAULT_OPTIONS.sleepThreshold;

      this.engine = options.engine || null;
      this.emotionEngine = options.emotionEngine || null;
      this.particleSystem = options.particleSystem || null;

      this.idleTime = 0;
      this.boredom_level = 0;
      this.fatigue_level = 0;
      this.state = 'awake';

      this._activeAction = null;
      this._actionTimer = 0;
      this._nextActionTime = this._randomInterval();
      this._listeners = {};
    }

    _randomInterval() {
      const span = this.maxActionInterval - this.minActionInterval;
      return this.minActionInterval + Math.random() * span;
    }

    getIdleTime() {
      return this.idleTime;
    }

    getState() {
      return this.state;
    }

    getBoredomLevel() {
      return this.boredom_level;
    }

    getFatigueLevel() {
      return this.fatigue_level;
    }

    on(event, handler) {
      if (!this._listeners[event]) {
        this._listeners[event] = [];
      }
      this._listeners[event].push(handler);
      return this;
    }

    off(event, handler) {
      if (!this._listeners[event]) return this;
      this._listeners[event] = this._listeners[event].filter(h => h !== handler);
      return this;
    }

    emit(event, ...args) {
      const handlers = this._listeners[event];
      if (handlers) {
        for (let i = 0; i < handlers.length; i++) {
          handlers[i](...args);
        }
      }
    }

    notifyActivity() {
      if (this.state === 'sleeping') {
        this.wake();
      } else {
        this.idleTime = 0;
        this.boredom_level = 0;
        this.fatigue_level = 0;
        this._setState('awake');
      }
    }

    wake() {
      this.idleTime = 0;
      this.boredom_level = 0;
      this.fatigue_level = 0;
      this._activeAction = null;
      this._actionTimer = 0;
      this._nextActionTime = this._randomInterval();

      if (this.particleSystem) {
        this.particleSystem.clear();
        this.particleSystem.stop();
      }

      if (this.emotionEngine) {
        this.emotionEngine.setEmotion('neutral', 40);
      }

      this._setState('awake');
      this.emit('wake');
    }

    advanceTime(ms) {
      const step = 500;
      let remaining = ms;
      while (remaining > 0) {
        const slice = Math.min(step, remaining);
        this.update(slice);
        remaining -= slice;
      }
    }

    update(dt) {
      this.idleTime += dt;
      this._updateLevels();
      this._checkStateTransitions();

      if (this._activeAction) {
        this._updateActiveAction(dt);
      } else if (this.state !== 'sleeping') {
        this._checkActionTrigger(dt);
      }

      if (this.particleSystem) {
        this.particleSystem.update(dt);
      }
    }

    _updateLevels() {
      if (this.state === 'sleeping') {
        this.boredom_level = 1.0;
        this.fatigue_level = 1.0;
        return;
      }

      this._calculateBoredom();
      this._calculateFatigue();
    }

    _calculateBoredom() {
      if (this.idleTime < this.boredThreshold) {
        this.boredom_level = (this.idleTime / this.boredThreshold) * 0.4;
      } else if (this.idleTime < this.drowsyThreshold) {
        const ratio = (this.idleTime - this.boredThreshold) / (this.drowsyThreshold - this.boredThreshold);
        this.boredom_level = 0.4 + ratio * 0.5;
      } else {
        this.boredom_level = 0.9;
      }
    }

    _calculateFatigue() {
      if (this.idleTime < this.boredThreshold) {
        this.fatigue_level = (this.idleTime / this.boredThreshold) * 0.15;
      } else if (this.idleTime < this.drowsyThreshold) {
        const ratio = (this.idleTime - this.boredThreshold) / (this.drowsyThreshold - this.boredThreshold);
        this.fatigue_level = 0.15 + ratio * 0.35;
      } else if (this.idleTime < this.sleepThreshold) {
        const ratio = (this.idleTime - this.drowsyThreshold) / (this.sleepThreshold - this.drowsyThreshold);
        this.fatigue_level = 0.50 + ratio * 0.50;
      } else {
        this.fatigue_level = 1.0;
      }
    }

    _checkStateTransitions() {
      let nextState = 'awake';
      if (this.idleTime >= this.sleepThreshold) {
        nextState = 'sleeping';
      } else if (this.idleTime >= this.drowsyThreshold) {
        nextState = 'drowsy';
      } else if (this.idleTime >= this.boredThreshold) {
        nextState = 'bored';
      }

      if (nextState !== this.state) {
        this._setState(nextState);
      }
    }

    _setState(nextState) {
      const prevState = this.state;
      this.state = nextState;

      if (nextState === 'sleeping') {
        this._handleSleepTransition();
      } else if (nextState === 'drowsy' && this.emotionEngine) {
        this.emotionEngine.setEmotion('sleepy', 400);
      }

      this.emit('stateChange', { from: prevState, to: nextState, idleTime: this.idleTime });
    }

    _handleSleepTransition() {
      this.boredom_level = 1.0;
      this.fatigue_level = 1.0;
      this._activeAction = null;

      if (this.particleSystem) {
        this.particleSystem.start();
        this.particleSystem.spawn({ text: 'Z' });
      }

      if (this.emotionEngine) {
        this.emotionEngine.setEmotion('sleepy', 300);
      }

      this.emit('sleep', { idleTime: this.idleTime });
    }

    _checkActionTrigger(dt) {
      this._actionTimer += dt;
      if (this._actionTimer >= this._nextActionTime) {
        this._actionTimer = 0;
        this._nextActionTime = this._randomInterval();
        this._triggerRandomAction();
      }
    }

    _triggerRandomAction() {
      const pool = ACTION_POOLS[this.state] || ACTION_POOLS.awake;
      const actionName = pool[Math.floor(Math.random() * pool.length)];
      this._startAction(actionName);
      this.emit('action', actionName, { time: this.idleTime, state: this.state });
    }

    _startAction(actionName) {
      const cfg = ACTION_CONFIGS[actionName] || ACTION_CONFIGS.look_around;
      const extra = cfg.init(this.engine);
      this._activeAction = {
        name: actionName,
        elapsed: 0,
        duration: cfg.duration,
        modifiers: extra.modifiers || {}
      };
    }

    _updateActiveAction(dt) {
      const act = this._activeAction;
      act.elapsed += dt;

      if (act.name === 'yawn') {
        updateYawnModifiers(act);
      }

      if (act.elapsed >= act.duration) {
        resetActionGaze(act.name, this.engine);
        this._activeAction = null;
      }
    }

    getEffectiveEyeParams(side = 'left') {
      const base = resolveBaseParams(this.emotionEngine, side);

      if (this.state === 'sleeping') {
        base.openness = Math.min(base.openness, 0.08);
      }

      if (this._activeAction) {
        applyModifiers(base, this._activeAction.modifiers);
      }

      return base;
    }
  }

  return IdleLoop;
});
