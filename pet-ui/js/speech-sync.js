/**
 * 🎙️ projects/pet-ui/js/speech-sync.js
 * 桌面 AI 灵动萌宠 - 小智核心语音状态机同步器与打断协调器
 * 
 * 核心特性:
 * 1. 四态语音生命周期管理:
 *    - listening: 眼神上扬微仰倾听、情绪好奇 (curious)、小嘴微闭
 *    - thinking: 眼神偏右上方思考、情绪沉思 (thinking)、小嘴微抿 (flat)
 *    - speaking: 情绪联动大表情、外放音频 RMS 驱动小嘴动态开合
 *    - idle: 闲置恢复、回归 neutral 表情与微弧微笑 (smile)
 * 2. 毫秒级打断机制 (Barge-in): 播报中入声打断瞬时闭嘴、眼神秒切倾听
 * 3. 规范 JSON 事件流对接 (支持 SSE/WebSocket state_change, audio_level, barge_in, emotion)
 * 4. 规范 UMD 模块导出，完美协同 Node.js 单测与浏览器端
 */

(function (root, factory) {
  const exported = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.SpeechSync = exported.SpeechSync;
    module.exports.SPEECH_STATES = exported.SPEECH_STATES;
  } else {
    root.SpeechSync = exported.SpeechSync;
    root.SPEECH_STATES = exported.SPEECH_STATES;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const SPEECH_STATES = {
    IDLE: 'idle',
    LISTENING: 'listening',
    THINKING: 'thinking',
    SPEAKING: 'speaking',
    SLEEPING: 'sleeping'
  };

  const DEFAULT_OPTIONS = {
    engine: null,
    emotionEngine: null,
    mouthRenderer: null,
    idleLoop: null,
    onStateChange: null
  };

  const STATE_APPLIERS = {
    [SPEECH_STATES.LISTENING]: (inst, emo) => inst._applyListeningState(emo),
    [SPEECH_STATES.THINKING]: (inst, emo) => inst._applyThinkingState(emo),
    [SPEECH_STATES.SPEAKING]: (inst, emo, rms) => inst._applySpeakingState(emo, rms),
    [SPEECH_STATES.IDLE]: (inst) => inst._applyIdleState()
  };

  const EVENT_HANDLERS = {
    state_change: (inst, ev) => inst._handleStateChangeEvent(ev),
    barge_in: (inst) => inst._handleBargeInEvent(),
    audio_level: (inst, ev) => inst.setAudioLevel(ev.rms),
    emotion: (inst, ev) => inst.setEmotion(ev.emotion)
  };

  class SpeechSync {
    constructor(options = {}) {
      Object.assign(this, DEFAULT_OPTIONS, options);

      this._state = SPEECH_STATES.IDLE;
      this._currentEmotion = 'neutral';
    }

    getState() {
      return this._state;
    }

    getCurrentEmotion() {
      return this._currentEmotion;
    }

    setState(state, emotion = null, rms = 0) {
      const prevState = this._state;
      this._state = state;

      this._notifyActivity();

      const applier = STATE_APPLIERS[state] || STATE_APPLIERS[SPEECH_STATES.IDLE];
      applier(this, emotion, rms);

      if (this.onStateChange && prevState !== state) {
        this.onStateChange(this._state, prevState);
      }
    }

    _notifyActivity() {
      if (this.idleLoop && typeof this.idleLoop.notifyActivity === 'function') {
        this.idleLoop.notifyActivity();
      }
    }

    _applyListeningState(customEmotion) {
      this._currentEmotion = customEmotion || 'curious';
      if (this.emotionEngine) {
        this.emotionEngine.setEmotion(this._currentEmotion, 180);
      }
      if (this.engine) {
        this.engine.lookAt(0, -0.38);
      }
      if (this.mouthRenderer) {
        this.mouthRenderer.setRMS(0, true);
        this.mouthRenderer.setShape('smile');
      }
    }

    _applyThinkingState(customEmotion) {
      this._currentEmotion = customEmotion || 'thinking';
      if (this.emotionEngine) {
        this.emotionEngine.setEmotion(this._currentEmotion, 200);
      }
      if (this.engine) {
        this.engine.lookAt(0.38, -0.28);
      }
      if (this.mouthRenderer) {
        this.mouthRenderer.setRMS(0, true);
        this.mouthRenderer.setShape('flat');
      }
    }

    _applySpeakingState(customEmotion, rms) {
      this._currentEmotion = customEmotion || 'happy';
      if (this.emotionEngine) {
        this.emotionEngine.setEmotion(this._currentEmotion, 180);
      }
      if (this.engine) {
        this.engine.lookAt(0, 0);
      }
      if (this.mouthRenderer) {
        this.mouthRenderer.setShape('open');
        this.mouthRenderer.setRMS(rms || 0);
      }
    }

    _applyIdleState() {
      this._currentEmotion = 'neutral';
      if (this.emotionEngine) {
        this.emotionEngine.setEmotion('neutral', 200);
      }
      if (this.engine) {
        this.engine.lookAt(0, 0);
      }
      if (this.mouthRenderer) {
        this.mouthRenderer.snapClose();
      }
    }

    bargeIn() {
      if (this._state !== SPEECH_STATES.SPEAKING) {
        return false;
      }

      if (this.mouthRenderer) {
        this.mouthRenderer.snapClose();
      }

      this.setState(SPEECH_STATES.LISTENING);
      return true;
    }

    setAudioLevel(rms) {
      if (this.mouthRenderer) {
        this.mouthRenderer.setRMS(rms);
      }
    }

    setEmotion(emotion) {
      this._currentEmotion = emotion;
      if (this.emotionEngine) {
        this.emotionEngine.setEmotion(emotion, 200);
      }
    }

    update(dt = 16) {
      if (this.mouthRenderer) {
        this.mouthRenderer.update(dt);
      }
    }

    handleEvent(rawEvent) {
      const event = this._parseEvent(rawEvent);
      if (!event || !event.type) return;

      const handler = EVENT_HANDLERS[event.type];
      if (handler) {
        handler(this, event);
      }
    }

    _parseEvent(rawEvent) {
      if (typeof rawEvent === 'string') {
        try {
          return JSON.parse(rawEvent);
        } catch {
          return null;
        }
      }
      return (rawEvent && typeof rawEvent === 'object') ? rawEvent : null;
    }

    _handleStateChangeEvent(event) {
      if (this._state === SPEECH_STATES.SPEAKING && event.state === SPEECH_STATES.LISTENING) {
        this.bargeIn();
      } else {
        this.setState(event.state, event.emotion, event.rms);
      }
    }

    _handleBargeInEvent() {
      if (!this.bargeIn()) {
        this.setState(SPEECH_STATES.LISTENING);
      }
    }
  }

  return {
    SpeechSync: SpeechSync,
    SPEECH_STATES: SPEECH_STATES
  };
});
