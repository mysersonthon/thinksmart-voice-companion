/**
 * 🌀 projects/pet-ui/js/emotion-engine.js
 * 桌面 AI 灵动萌宠 - 贝塞尔曲线眼睑形变与平滑补间插值算法引擎
 * 
 * 核心特性:
 * 1. 贝塞尔多边形眼睑形变 (上下眼睑弯曲度、开合度、倾角、缩放平滑插值)
 * 2. 150~250ms 缓动插值无跳帧 (Ease-in-out Quadratic/Cubic 曲线)
 * 3. 左右眼独立拓扑解析与非对称情绪支持 (如 curious, winking)
 * 4. 零依赖数学纯函数与状态机，完全支持 Node.js 离线单测与浏览器端 60FPS 渲染
 */

(function (root, factory) {
  const EmotionsDefModule = (typeof module === 'object' && module.exports)
    ? require('./emotions-def.js')
    : { EmotionsDef: root.EmotionsDef };
  const exported = factory(EmotionsDefModule.EmotionsDef);
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.EmotionEngine = exported;
  } else {
    root.EmotionEngine = exported;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function (DefaultEmotionsDef) {
  'use strict';

  const BASELINE_EYE = {
    openness: 1.0,
    curvatureTop: -0.04,
    curvatureBottom: 0.05,
    topSlope: -0.08,
    bottomArc: 0.05,
    innerSlope: 0.0,
    outerSlope: 0.0,
    tilt: 0.0,
    scaleX: 1.0,
    scaleY: 1.0,
    offsetX: 0,
    offsetY: 0,
    shape: 'cozmo',
    glowColor: 'rgba(0, 229, 255, 0.55)',
    colorTop: '#00e5ff',
    colorBottom: '#0077b6'
  };

  class EmotionEngine {
    constructor(options = {}) {
      this.emotionsDef = options.emotionsDef || DefaultEmotionsDef || {};
      this.currentEmotion = 'neutral';
      this.targetEmotion = 'neutral';
      this.transitionDuration = 200;
      this.transitionElapsed = 0;
      this.isTransitioning = false;

      this.currentParams = {
        left: EmotionEngine.resolveEyeParams('neutral', 'left', this.emotionsDef),
        right: EmotionEngine.resolveEyeParams('neutral', 'right', this.emotionsDef)
      };
      this.fromParams = this._cloneParams(this.currentParams);
      this.targetParams = this._cloneParams(this.currentParams);
    }

    /**
     * 解析特定情绪下单侧眼睛的完整生效参数
     */
    static resolveEyeParams(emotionName, side = 'left', defs = DefaultEmotionsDef) {
      const emoDef = EmotionEngine._getEmotionDef(defs, emotionName);
      const base = Object.assign({}, BASELINE_EYE, emoDef);
      delete base.left;
      delete base.right;

      base.tilt = EmotionEngine._resolveSideTilt(side, emoDef);

      const sideOverrides = side === 'left' ? emoDef.left : emoDef.right;
      if (sideOverrides) {
        Object.assign(base, sideOverrides);
      }

      return base;
    }

    static _getEmotionDef(defs, name) {
      const allDefs = defs || DefaultEmotionsDef || {};
      return allDefs[name] || allDefs.neutral || {};
    }

    static _resolveSideTilt(side, emoDef) {
      if (side !== 'right') {
        return emoDef.tilt !== undefined ? emoDef.tilt : 0.0;
      }
      if (emoDef.right && emoDef.right.tilt !== undefined) {
        return emoDef.right.tilt;
      }
      if (emoDef.tilt !== undefined) {
        return -emoDef.tilt;
      }
      return 0.0;
    }

    /**
     * 触发切换情绪 (平滑补间过渡)
     */
    setEmotion(name, durationMs = 200) {
      const validName = (this.emotionsDef && this.emotionsDef[name]) ? name : 'neutral';

      if (durationMs <= 0) {
        this.currentEmotion = validName;
        this.targetEmotion = validName;
        this.isTransitioning = false;
        this.transitionElapsed = 0;
        this.transitionDuration = 0;
        this.targetParams = {
          left: EmotionEngine.resolveEyeParams(validName, 'left', this.emotionsDef),
          right: EmotionEngine.resolveEyeParams(validName, 'right', this.emotionsDef)
        };
        this.fromParams = this._cloneParams(this.targetParams);
        this.currentParams = this._cloneParams(this.targetParams);
        return;
      }

      this.targetEmotion = validName;
      this.transitionDuration = Math.max(1, durationMs);
      this.transitionElapsed = 0;
      this.isTransitioning = true;
      this.fromParams = this._cloneParams(this.currentParams);
      this.targetParams = {
        left: EmotionEngine.resolveEyeParams(validName, 'left', this.emotionsDef),
        right: EmotionEngine.resolveEyeParams(validName, 'right', this.emotionsDef)
      };
    }

    /**
     * 获取当前情绪与过渡状态
     */
    getEmotion() {
      const progress = this.isTransitioning && this.transitionDuration > 0
        ? Math.min(1.0, this.transitionElapsed / this.transitionDuration)
        : 1.0;

      return {
        name: this.currentEmotion,
        targetName: this.targetEmotion,
        isTransitioning: this.isTransitioning,
        progress
      };
    }

    /**
     * 获取当前帧双眼形变插值参数 (用于传递给 EyeRenderer)
     */
    getCurrentParams() {
      return this.currentParams;
    }

    /**
     * 每帧物理心跳推进 (dt 毫秒)
     */
    update(dt) {
      if (!this.isTransitioning) return;

      this.transitionElapsed += dt;
      const rawProgress = Math.min(1.0, Math.max(0.0, this.transitionElapsed / this.transitionDuration));
      const easedT = this._easeInOutQuad(rawProgress);

      this.currentParams = {
        left: this._interpolateEye(this.fromParams.left, this.targetParams.left, easedT),
        right: this._interpolateEye(this.fromParams.right, this.targetParams.right, easedT)
      };

      if (rawProgress >= 1.0) {
        this.isTransitioning = false;
        this.currentEmotion = this.targetEmotion;
        this.currentParams = this._cloneParams(this.targetParams);
      }
    }

    /**
     * 二次缓入缓出插值曲线 (Ease-In-Out Quadratic)
     */
    _easeInOutQuad(t) {
      return t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t;
    }

    /**
     * 单眼参数插值 (支持 Cozmo 矢量眼睑斜度与下月牙弧度平滑插值)
     */
    _interpolateEye(from, to, t) {
      const numKeys = [
        'openness', 'curvatureTop', 'curvatureBottom',
        'topSlope', 'bottomArc', 'innerSlope', 'outerSlope',
        'tilt', 'scaleX', 'scaleY', 'offsetX', 'offsetY'
      ];
      const res = {};

      for (let i = 0; i < numKeys.length; i++) {
        const k = numKeys[i];
        const fv = from[k] !== undefined ? from[k] : BASELINE_EYE[k];
        const tv = to[k] !== undefined ? to[k] : BASELINE_EYE[k];
        res[k] = fv + (tv - fv) * t;
      }

      // 离散/样式属性在中点切换
      const styleKeys = ['shape', 'glowColor', 'colorTop', 'colorBottom'];
      for (let i = 0; i < styleKeys.length; i++) {
        const k = styleKeys[i];
        res[k] = t < 0.5 ? from[k] : to[k];
      }

      return res;
    }

    /**
     * 深度克隆几何状态快照
     */
    _cloneParams(p) {
      return {
        left: Object.assign({}, p.left),
        right: Object.assign({}, p.right)
      };
    }
  }

  return EmotionEngine;
});
