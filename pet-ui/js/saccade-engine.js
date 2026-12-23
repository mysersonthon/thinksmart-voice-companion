/**
 * 👁️ projects/pet-ui/js/saccade-engine.js
 * 桌面 AI 灵动萌宠 - 拟人生理扫视与自主眨眼引擎
 * 
 * 核心特性:
 * 1. 自主呼吸微动 (Breathing Saccade): 正弦波轻柔微动
 * 2. 自主眨眼状态机 (Blink FSM): 2~6秒随机眨眼、双眨眼、三次平滑缓动
 * 3. 自主跳视与物理阻尼 (Gaze Saccade): 拟人跳跃注视与阻尼跟踪
 */

(function (root, factory) {
  const exported = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.SaccadeEngine = exported;
  } else {
    root.SaccadeEngine = exported;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const DEFAULT_OPTIONS = {
    minBlinkInterval: 2000,
    maxBlinkInterval: 6000,
    blinkDuration: 160,
    doubleBlinkChance: 0.25,
    minSaccadeInterval: 1500,
    maxSaccadeInterval: 4000,
    saccadeDamping: 0.14,
    breathingCycle: 3200
  };

  function randomRange(min, max) {
    return min + Math.random() * (max - min);
  }

  function easeInOutCubic(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  class SaccadeEngine {
    constructor(options = {}) {
      Object.assign(this, DEFAULT_OPTIONS, options);

      this._timeSinceLastBlink = 0;
      this._nextBlinkInterval = randomRange(this.minBlinkInterval, this.maxBlinkInterval);
      this._isBlinking = false;
      this._blinkTime = 0;
      this._blinkCount = 0;
      this._pendingDoubleBlink = false;
      this._doubleBlinkTimer = 0;

      this._timeSinceLastSaccade = 0;
      this._nextSaccadeInterval = randomRange(this.minSaccadeInterval, this.maxSaccadeInterval);
      this._targetLookAtX = 0;
      this._targetLookAtY = 0;
      this._lookAtX = 0;
      this._lookAtY = 0;

      this._breathingPhase = 0;
      this._lidScaleY = 1.0;
    }

    triggerBlink() {
      this._isBlinking = true;
      this._blinkTime = 0;
      this._timeSinceLastBlink = 0;
    }

    triggerDoubleBlink() {
      this.triggerBlink();
      this._pendingDoubleBlink = true;
      this._doubleBlinkTimer = 90;
    }

    lookAt(x, y) {
      this._targetLookAtX = Math.max(-1, Math.min(1, x));
      this._targetLookAtY = Math.max(-1, Math.min(1, y));
    }

    update(dtMs) {
      const dt = Math.max(0, dtMs);
      this._updateBreathing(dt);
      this._updateSaccade(dt);
      this._updateBlink(dt);
    }

    _updateBreathing(dt) {
      this._breathingPhase += (dt / this.breathingCycle) * Math.PI * 2;
      if (this._breathingPhase > Math.PI * 2) {
        this._breathingPhase -= Math.PI * 2;
      }
    }

    _updateSaccade(dt) {
      this._timeSinceLastSaccade += dt;
      if (this._timeSinceLastSaccade >= this._nextSaccadeInterval) {
        this._timeSinceLastSaccade = 0;
        this._nextSaccadeInterval = randomRange(this.minSaccadeInterval, this.maxSaccadeInterval);
        this._pickNextGazeTarget();
      }

      const factor = 1 - Math.exp(-this.saccadeDamping * (dt / 16.6));
      this._lookAtX += (this._targetLookAtX - this._lookAtX) * factor;
      this._lookAtY += (this._targetLookAtY - this._lookAtY) * factor;
    }

    _pickNextGazeTarget() {
      const isAtCenter = Math.abs(this._targetLookAtX) < 0.08 && Math.abs(this._targetLookAtY) < 0.08;
      if (!isAtCenter && Math.random() < 0.5) {
        this._targetLookAtX = 0;
        this._targetLookAtY = 0;
        return;
      }
      this._explorePeripheralTarget();
    }

    _explorePeripheralTarget() {
      const mode = Math.random();
      if (mode < 0.5) {
        const sign = Math.random() > 0.5 ? 1 : -1;
        this._targetLookAtX = sign * randomRange(0.35, 0.75);
        this._targetLookAtY = randomRange(-0.2, 0.2);
      } else {
        const signY = Math.random() > 0.5 ? 1 : -1;
        this._targetLookAtX = randomRange(-0.3, 0.3);
        this._targetLookAtY = signY * randomRange(0.25, 0.55);
      }
    }

    _updateBlink(dt) {
      this._checkPendingDoubleBlink(dt);

      if (!this._isBlinking) {
        this._handleIdleBlink(dt);
        return;
      }

      this._handleActiveBlink(dt);
    }

    _checkPendingDoubleBlink(dt) {
      if (this._pendingDoubleBlink && !this._isBlinking) {
        this._doubleBlinkTimer -= dt;
        if (this._doubleBlinkTimer <= 0) {
          this._pendingDoubleBlink = false;
          this.triggerBlink();
        }
      }
    }

    _handleIdleBlink(dt) {
      this._timeSinceLastBlink += dt;
      if (this._timeSinceLastBlink >= this._nextBlinkInterval) {
        this.triggerBlink();
        this._nextBlinkInterval = randomRange(this.minBlinkInterval, this.maxBlinkInterval);
        if (Math.random() < this.doubleBlinkChance) {
          this._pendingDoubleBlink = true;
          this._doubleBlinkTimer = randomRange(80, 160);
        }
      }
      this._lidScaleY = 1.0;
    }

    _handleActiveBlink(dt) {
      this._blinkTime += dt;
      const progress = Math.min(1.0, this._blinkTime / this.blinkDuration);

      if (progress < 0.5) {
        const t = progress / 0.5;
        this._lidScaleY = 1.0 - easeInOutCubic(t);
      } else {
        const t = (progress - 0.5) / 0.5;
        this._lidScaleY = easeInOutCubic(t);
      }

      if (progress >= 1.0) {
        this._isBlinking = false;
        this._lidScaleY = 1.0;
        this._blinkCount++;
      }
    }

    getState() {
      const breathSin = Math.sin(this._breathingPhase);
      return {
        lookAtX: this._lookAtX,
        lookAtY: this._lookAtY,
        targetLookAtX: this._targetLookAtX,
        targetLookAtY: this._targetLookAtY,
        lidScaleY: this._lidScaleY,
        isBlinking: this._isBlinking,
        blinkCount: this._blinkCount,
        breathingScale: 1.0 + breathSin * 0.02,
        breathingOffsetY: breathSin * 3.0
      };
    }
  }

  return SaccadeEngine;
});
