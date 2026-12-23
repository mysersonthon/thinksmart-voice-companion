/**
 * 👄 projects/pet-ui/js/mouth-renderer.js
 * 桌面 AI 灵动萌宠 - Canvas 2D 硬件加速拟人发光小嘴与开合算法
 * 
 * 核心特性:
 * 1. 双眼下方居中绘制拟人灵动发光小嘴 (微弧微笑、O型发光张嘴、平线微抿)
 * 2. 模拟音频电平 RMS (0.0~1.0) 驱动嘴型垂直高度与宽度自然律动与物理阻尼
 * 3. 毫秒级瞬时闭嘴复原 (snapClose)，严密配合 Barge-in 打断机制
 * 4. 纯几何计算与 Canvas 绘制解耦，100% 兼容 Node.js 离线单测与浏览器端 60FPS 渲染
 */

(function (root, factory) {
  const exported = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.MouthRenderer = exported;
  } else {
    root.MouthRenderer = exported;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const DEFAULT_OPTIONS = {
    canvasWidth: 1280,
    canvasHeight: 800,
    centerX: 640,
    centerY: 580,
    baseWidth: 50,
    maxWidth: 110,
    baseHeight: 6,
    maxHeight: 60,
    strokeColor: '#38bdf8',
    fillColor: 'rgba(2, 132, 199, 0.45)',
    glowColor: 'rgba(0, 240, 255, 0.65)',
    glowBlur: 18,
    lineWidth: 4,
    damping: 0.85,
    shape: 'smile'
  };

  function clamp(val, min, max) {
    return Math.max(min, Math.min(max, val));
  }

  const SHAPE_RENDER_MAP = {
    smile: (inst, ctx, g) => inst._renderSmileMouth(ctx, g),
    flat: (inst, ctx, g) => inst._renderFlatMouth(ctx, g),
    pucker: (inst, ctx, g) => inst._renderPuckerMouth(ctx, g),
    open: (inst, ctx, g) => (g.openness > 0.05 ? inst._renderOpenMouth(ctx, g) : inst._renderSmileMouth(ctx, g))
  };

  class MouthRenderer {
    constructor(options = {}) {
      Object.assign(this, DEFAULT_OPTIONS, options);

      this._targetRMS = 0;
      this._currentOpenness = 0;
      this._currentHeight = this.baseHeight;
      this._currentWidth = this.baseWidth;
      this._shape = this.shape;
      this._autoShape = true;
    }

    /**
     * 设置音频电平 RMS 信号 (0.0 ~ 1.0)
     */
    setRMS(rms, immediate = false) {
      this._targetRMS = clamp(Number(rms) || 0, 0, 1);
      if (this._autoShape) {
        this._shape = this._targetRMS > 0.05 ? 'open' : 'smile';
      }
      if (immediate) {
        this._currentOpenness = this._targetRMS;
        this._currentHeight = this.baseHeight + (this.maxHeight - this.baseHeight) * this._targetRMS;
        this._currentWidth = this.baseWidth + (this.maxWidth - this.baseWidth) * this._targetRMS;
      }
    }

    getRMS() {
      return this._targetRMS;
    }

    setShape(shape) {
      this._shape = shape;
      this._autoShape = false;
    }

    getShape() {
      return this._shape;
    }

    /**
     * 瞬时闭嘴复原 (Snap Close)
     */
    snapClose() {
      this._targetRMS = 0;
      this._currentOpenness = 0;
      this._currentHeight = this.baseHeight;
      this._currentWidth = this.baseWidth;
      this._shape = 'smile';
      this._autoShape = true;
    }

    /**
     * 帧步进与阻尼插值更新
     */
    update(dt = 16) {
      const step = Math.max(1, Number(dt) || 16);
      const lerpFactor = 1 - Math.exp(-step * 0.05);

      this._currentOpenness += (this._targetRMS - this._currentOpenness) * lerpFactor;
      this._currentOpenness = clamp(this._currentOpenness, 0, 1);

      const targetHeight = this.baseHeight + (this.maxHeight - this.baseHeight) * this._currentOpenness;
      const targetWidth = this.baseWidth + (this.maxWidth - this.baseWidth) * this._currentOpenness;

      this._currentHeight += (targetHeight - this._currentHeight) * lerpFactor;
      this._currentWidth += (targetWidth - this._currentWidth) * lerpFactor;
    }

    /**
     * 纯几何计算
     */
    computeGeometry() {
      const w = this._currentWidth;
      const h = this._currentHeight;
      const cx = this.centerX;
      const cy = this.centerY;
      const shape = this._shape;
      const openness = this._currentOpenness;

      return {
        centerX: cx,
        centerY: cy,
        width: w,
        height: h,
        openness: openness,
        shape: shape,
        points: this._calculateShapePoints(cx, cy, w, h, shape, openness),
        strokeColor: this.strokeColor,
        fillColor: this.fillColor,
        glowColor: this.glowColor,
        glowBlur: this.glowBlur,
        lineWidth: this.lineWidth
      };
    }

    _calculateShapePoints(cx, cy, w, h, shape, openness) {
      const halfW = w / 2;
      const halfH = h / 2;

      if (shape === 'smile') {
        const curvature = Math.max(4, 12 - openness * 6);
        return [
          { x: cx - halfW, y: cy - curvature / 3 },
          { x: cx, y: cy + curvature },
          { x: cx + halfW, y: cy - curvature / 3 }
        ];
      }

      if (shape === 'flat') {
        return [
          { x: cx - halfW, y: cy },
          { x: cx + halfW, y: cy }
        ];
      }

      if (shape === 'pucker') {
        return [{ x: cx, y: cy, radius: Math.max(6, 14 * openness) }];
      }

      return [
        { x: cx - halfW, y: cy },
        { x: cx, y: cy - halfH, ctrlTop: true },
        { x: cx + halfW, y: cy },
        { x: cx, y: cy + halfH, ctrlBottom: true }
      ];
    }

    /**
     * Canvas 2D 真实绘制方法
     */
    render(ctx, geom = null) {
      if (!ctx) return;
      const g = geom || this.computeGeometry();

      ctx.save();
      ctx.shadowColor = g.glowColor;
      ctx.shadowBlur = g.glowBlur;
      ctx.strokeStyle = g.strokeColor;
      ctx.fillStyle = g.fillColor;
      ctx.lineWidth = g.lineWidth;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';

      const renderFn = SHAPE_RENDER_MAP[g.shape] || SHAPE_RENDER_MAP.smile;
      renderFn(this, ctx, g);

      ctx.restore();
    }

    _renderSmileMouth(ctx, g) {
      const p = g.points;
      if (!p || p.length < 3) return;
      ctx.beginPath();
      ctx.moveTo(p[0].x, p[0].y);
      ctx.quadraticCurveTo(p[1].x, p[1].y, p[2].x, p[2].y);
      ctx.stroke();
    }

    _renderFlatMouth(ctx, g) {
      const p = g.points;
      if (!p || p.length < 2) return;
      ctx.beginPath();
      ctx.moveTo(p[0].x, p[0].y);
      ctx.lineTo(p[1].x, p[1].y);
      ctx.stroke();
    }

    _renderPuckerMouth(ctx, g) {
      const p = g.points;
      if (!p || p.length < 1) return;
      ctx.beginPath();
      ctx.arc(p[0].x, p[0].y, p[0].radius, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }

    _renderOpenMouth(ctx, g) {
      const cx = g.centerX;
      const cy = g.centerY;
      const halfW = g.width / 2;
      const halfH = g.height / 2;

      ctx.beginPath();
      ctx.moveTo(cx - halfW, cy);
      ctx.quadraticCurveTo(cx, cy - halfH, cx + halfW, cy);
      ctx.quadraticCurveTo(cx, cy + halfH, cx - halfW, cy);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
  }

  return MouthRenderer;
});
