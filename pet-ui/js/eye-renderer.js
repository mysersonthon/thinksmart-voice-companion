/**
 * 🎨 projects/pet-ui/js/eye-renderer.js
 * 桌面 AI 灵动萌宠 - Canvas 2D 硬件加速 Cozmo/RoboEyes 矢量拟人眼眸渲染器
 * 
 * 核心特性 (工单 14 重构):
 * 1. 采纳 Anki Cozmo 与 FluxGarage RoboEyes 参数化多边形拓扑
 * 2. 独立眼睑倾角 (topSlope / innerSlope / outerSlope) 与下眼睑月牙弧度 (bottomArc)
 * 3. 赛博荧光青蓝双层光晕 (Cyan Phosphor Glow, #00e5ff -> #0077b6)
 * 4. 8 关键控制点顶点数组 (vertices) 纯数学计算，100% 支撑 Node.js 离线单测
 * 5. 保留仿生双高光倒影与 Geek 代码方块降级
 */

(function (root, factory) {
  const exported = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.EyeRenderer = exported;
  } else {
    root.EyeRenderer = exported;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const DEFAULT_OPTIONS = {
    canvasWidth: 1280,
    canvasHeight: 800,
    eyeWidth: 220,
    eyeHeight: 260,
    eyeGap: 120,
    eyeRadius: 55,
    maxLookOffsetX: 50,
    maxLookOffsetY: 35,
    glowColor: 'rgba(0, 229, 255, 0.55)',
    glowBlur: 28,
    colorTop: '#00e5ff',
    colorBottom: '#0077b6',
    defaultShape: 'cozmo'
  };

  const DEFAULT_STATE = {
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    breathingScale: 1.0,
    breathingOffsetY: 0
  };

  class EyeRenderer {
    constructor(options = {}) {
      Object.assign(this, DEFAULT_OPTIONS, options);
    }

    /**
     * 解析并归一化状态入参
     */
    _parseState(state = {}) {
      const s = Object.assign({}, DEFAULT_STATE, state);
      return {
        lookX: s.lookAtX,
        lookY: s.lookAtY,
        lidScale: s.lidScaleY,
        breathScale: s.breathingScale,
        breathOffsetY: s.breathingOffsetY,
        shape: s.shape,
        emoLeft: this._getSideEmotion(s.emotionParams, 'left', s.shape),
        emoRight: this._getSideEmotion(s.emotionParams, 'right', s.shape)
      };
    }

    _getSideEmotion(emotionParams, side, stateShape) {
      const sideTilt = side === 'left' ? 2.5 : -2.5;
      const baseNeutral = {
        shape: stateShape || 'cozmo',
        topSlope: -0.08,
        bottomArc: 0.05,
        tilt: sideTilt,
        curvatureTop: -0.04,
        curvatureBottom: 0.05
      };
      const sideOverride = emotionParams ? emotionParams[side] : null;
      if (!sideOverride) return baseNeutral;

      if (sideOverride.curvatureTop !== undefined && sideOverride.topSlope === undefined) {
        delete baseNeutral.topSlope;
      }
      if (sideOverride.curvatureBottom !== undefined && sideOverride.bottomArc === undefined) {
        delete baseNeutral.bottomArc;
      }
      return Object.assign(baseNeutral, sideOverride);
    }

    /**
     * 根据当前引擎状态计算双眼几何拓扑、特征顶点与高光坐标
     */
    computeGeometry(state = {}) {
      const p = this._parseState(state);
      const offsetX = p.lookX * this.maxLookOffsetX;
      const offsetY = p.lookY * this.maxLookOffsetY + p.breathOffsetY;

      const baseWidth = this.eyeWidth * p.breathScale;
      const baseHeight = this.eyeHeight * p.breathScale;

      const centerX = this.centerX !== undefined ? this.centerX : (this.canvasWidth / 2);
      const centerY = this.centerY !== undefined ? this.centerY : (this.canvasHeight / 2);
      const halfGap = this.eyeGap / 2;

      const leftGeom = this._calcSingleEyeGeom(
        'left',
        centerX - halfGap - baseWidth / 2,
        centerY,
        baseWidth,
        baseHeight,
        offsetX,
        offsetY,
        p.lidScale,
        p.emoLeft
      );

      const rightGeom = this._calcSingleEyeGeom(
        'right',
        centerX + halfGap + baseWidth / 2,
        centerY,
        baseWidth,
        baseHeight,
        offsetX,
        offsetY,
        p.lidScale,
        p.emoRight
      );

      return {
        left: leftGeom,
        right: rightGeom,
        lidScaleY: p.lidScale,
        breathingScale: p.breathScale
      };
    }

    /**
     * 计算单眼物理外框、倾角与多边形特征顶点
     */
    _calcSingleEyeGeom(side, eyeCenterX, centerY, baseWidth, baseHeight, offsetX, offsetY, lidScale, emo) {
      const scaleX = emo.scaleX !== undefined ? emo.scaleX : 1.0;
      const scaleY = emo.scaleY !== undefined ? emo.scaleY : 1.0;
      const openness = emo.openness !== undefined ? emo.openness : 1.0;
      const emoOffsetX = emo.offsetX || 0;
      const emoOffsetY = emo.offsetY || 0;

      const totalOffsetX = offsetX + emoOffsetX;
      const totalOffsetY = offsetY + emoOffsetY;

      const curWidth = baseWidth * scaleX;
      const fullOpenHeight = Math.max(10, baseHeight * scaleY * openness);

      // Procedural Eyelid Cut 机制: 82% 上眼睑下切压低, 18% 下眼睑微提配合
      const minSlitHeight = 6;
      const closureDist = Math.max(0, fullOpenHeight - minSlitHeight);
      const clampedLid = Math.max(0.0, Math.min(1.0, lidScale));
      const closedRatio = 1.0 - clampedLid;

      const topDescent = closureDist * closedRatio * 0.82;
      const bottomLift = closureDist * closedRatio * 0.18;

      const openTopY = centerY - fullOpenHeight / 2 + totalOffsetY;
      const openBottomY = centerY + fullOpenHeight / 2 + totalOffsetY;

      const curTopY = openTopY + topDescent;
      const curBottomY = openBottomY - bottomLift;
      const curHeight = Math.max(minSlitHeight, curBottomY - curTopY);

      const x = eyeCenterX - curWidth / 2 + totalOffsetX;
      const y = curTopY;

      return this._buildEyeParams(side, x, y, curWidth, curHeight, totalOffsetX, totalOffsetY, clampedLid * openness, emo);
    }

    /**
     * 提取眼睑倾角与弧度特征
     */
    _extractSlopes(emo = {}) {
      return {
        topSlope: emo.topSlope !== undefined ? emo.topSlope : (emo.curvatureTop || 0),
        bottomArc: emo.bottomArc !== undefined ? emo.bottomArc : (emo.curvatureBottom || 0),
        innerSlope: emo.innerSlope || 0,
        outerSlope: emo.outerSlope || 0
      };
    }

    /**
     * 辅助构造单眼几何参数、多边形顶点与高光位置
     */
    _buildEyeParams(side, x, y, width, height, offsetX, offsetY, lidScale, emo = {}) {
      const radius = Math.min(this.eyeRadius, height / 2, width / 2);
      const highlights = this._createHighlights(x, y, width, height, offsetX, offsetY, lidScale);
      const slopes = this._extractSlopes(emo);
      const vertices = this._computeEyeVertices(side, x, y, width, height, slopes.topSlope, slopes.bottomArc, emo);
      const pupil = this._computePupil(x, y, width, height, offsetX, offsetY, lidScale, side);

      const defaults = {
        tilt: 0,
        curvatureTop: 0,
        curvatureBottom: 0,
        shape: this.defaultShape || 'cozmo',
        glowColor: this.glowColor,
        colorTop: this.colorTop,
        colorBottom: this.colorBottom
      };
      const merged = Object.assign(defaults, emo);

      return {
        side,
        x,
        y,
        width,
        height,
        effectiveHeight: height,
        radius,
        offsetX,
        offsetY,
        tilt: merged.tilt,
        curvatureTop: merged.curvatureTop,
        curvatureBottom: merged.curvatureBottom,
        topSlope: slopes.topSlope,
        bottomArc: slopes.bottomArc,
        innerSlope: slopes.innerSlope,
        outerSlope: slopes.outerSlope,
        shape: merged.shape,
        glowColor: merged.glowColor,
        colorTop: merged.colorTop,
        colorBottom: merged.colorBottom,
        pupil,
        highlights,
        vertices
      };
    }

    /**
     * 计算高通光瞳孔/内聚光核几何与深度聚焦
     */
    _computePupil(x, y, width, height, offsetX, offsetY, lidScale, side) {
      const cx = x + width / 2;
      const cy = y + height / 2;

      return {
        side,
        x: cx + offsetX * 0.45,
        y: cy + offsetY * 0.45,
        radiusX: Math.max(8, width * 0.22),
        radiusY: Math.max(8, height * 0.26),
        alpha: Math.max(0.0, Math.min(1.0, lidScale * 0.95)),
        colorGlow: 'rgba(0, 229, 255, 0.45)',
        colorCore: '#ffffff'
      };
    }

    /**
     * 计算 Cozmo 拟人眼眶的 8 个多边形关键控制点
     */
    _computeEyeVertices(side, x, y, width, height, topSlope, bottomArc, emo = {}) {
      // 斜率带来的内外眼角垂直位移
      const slopeDelta = topSlope * height * 0.35;
      
      // 内眼角 vs 外眼角：
      // 左眼: 外眼角在左 (x), 内眼角在右 (x + width)
      // 右眼: 内眼角在左 (x), 外眼角在右 (x + width)
      const isLeft = side === 'left';
      const topYLeft = isLeft ? y - slopeDelta : y + slopeDelta;
      const topYRight = isLeft ? y + slopeDelta : y - slopeDelta;

      // 下眼睑月牙笑眼 (向上弧度)
      const bottomArcDelta = bottomArc * height * 0.45;
      const bottomMidY = y + height - bottomArcDelta;

      // 上眼睑中点 (支持微下压或微弯)
      const topMidY = (topYLeft + topYRight) / 2 + (emo.curvatureTop || 0) * height * 0.2;

      return [
        { name: 'topLeft', x: x, y: topYLeft },
        { name: 'topMid', x: x + width / 2, y: topMidY },
        { name: 'topRight', x: x + width, y: topYRight },
        { name: 'rightMid', x: x + width, y: y + height / 2 },
        { name: 'bottomRight', x: x + width, y: y + height },
        { name: 'bottomMid', x: x + width / 2, y: bottomMidY },
        { name: 'bottomLeft', x: x, y: y + height },
        { name: 'leftMid', x: x, y: y + height / 2 }
      ];
    }

    /**
     * 构建水润高光倒影列表 (仿生双高光)
     */
    _createHighlights(x, y, width, height, offsetX, offsetY, lidScale) {
      if (lidScale <= 0.25) {
        return [];
      }

      const parallaxFactor = 0.35;
      const highlightBaseX = x + width * 0.32 + offsetX * parallaxFactor;
      const highlightBaseY = y + height * 0.28 + offsetY * parallaxFactor;
      const normalizedAlpha = Math.min(1.0, (lidScale - 0.25) / 0.5);

      return [
        {
          x: highlightBaseX,
          y: highlightBaseY,
          radiusX: Math.max(2, width * 0.14),
          radiusY: Math.max(2, height * 0.18),
          alpha: 0.85 * normalizedAlpha
        },
        {
          x: highlightBaseX + width * 0.22,
          y: highlightBaseY + height * 0.24,
          radiusX: Math.max(1.5, width * 0.06),
          radiusY: Math.max(1.5, height * 0.08),
          alpha: 0.45 * normalizedAlpha
        }
      ];
    }

    /**
     * Canvas 2D 实际渲染指令
     */
    render(ctx, geometry) {
      if (!ctx || !geometry) return;

      ctx.fillStyle = '#000000';
      ctx.fillRect(0, 0, this.canvasWidth, this.canvasHeight);

      this._drawSingleEye(ctx, geometry.left);
      this._drawSingleEye(ctx, geometry.right);
    }

    /**
     * 绘制单只眼睛主体与高光
     */
    _drawSingleEye(ctx, eye) {
      ctx.save();
      this._applyTilt(ctx, eye);
      this._drawEyeBody(ctx, eye);
      this._drawPupilGlow(ctx, eye);
      this._drawEyeHighlights(ctx, eye.highlights);
      ctx.restore();
    }

    _applyTilt(ctx, eye) {
      if (eye.tilt && typeof ctx.translate === 'function' && typeof ctx.rotate === 'function') {
        const cx = eye.x + eye.width / 2;
        const cy = eye.y + eye.height / 2;
        ctx.translate(cx, cy);
        ctx.rotate((eye.tilt * Math.PI) / 180);
        ctx.translate(-cx, -cy);
      }
    }

    /**
     * 绘制高通光机甲内发光透光核 (眼神聚焦与立体深度)
     */
    _drawPupilGlow(ctx, eye) {
      const p = eye.pupil;
      if (!p || p.alpha <= 0.05 || typeof ctx.createRadialGradient !== 'function' || typeof ctx.ellipse !== 'function') {
        return;
      }

      ctx.save();
      ctx.shadowColor = p.colorGlow;
      ctx.shadowBlur = 18;
      const grad = ctx.createRadialGradient(
        p.x, p.y, Math.max(1, p.radiusX * 0.15),
        p.x, p.y, Math.max(2, p.radiusX)
      );
      grad.addColorStop(0, `rgba(255, 255, 255, ${p.alpha * 0.85})`);
      grad.addColorStop(0.45, `rgba(103, 232, 249, ${p.alpha * 0.55})`);
      grad.addColorStop(1, 'rgba(0, 229, 255, 0.0)');

      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.ellipse(p.x, p.y, p.radiusX, p.radiusY, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    /**
     * 绘制发光眼球主体
     */
    _drawEyeBody(ctx, eye) {
      ctx.shadowColor = eye.glowColor;
      ctx.shadowBlur = this.glowBlur;

      const grad = ctx.createLinearGradient(eye.x, eye.y, eye.x, eye.y + eye.height);
      grad.addColorStop(0, eye.colorTop);
      grad.addColorStop(1, eye.colorBottom);
      ctx.fillStyle = grad;

      ctx.beginPath();
      this._drawEyeContour(ctx, eye);
      ctx.fill();
    }

    /**
     * 轮廓分流绘制: Cozmo 拟人眼眶 / Geek 方块 / 纯圆角
     */
    _drawEyeContour(ctx, eye) {
      if (eye.shape === 'rect') {
        this._drawRoundRectPath(ctx, eye.x, eye.y, eye.width, eye.height, Math.min(8, eye.radius));
      } else if (eye.shape === 'roundRect') {
        this._drawRoundRectPath(ctx, eye.x, eye.y, eye.width, eye.height, eye.radius);
      } else {
        this._drawCozmoEyePath(ctx, eye);
      }
    }

    /**
     * 绘制 Cozmo / RoboEyes 拟人眼眸闭合路径
     */
    _drawCozmoEyePath(ctx, eye) {
      const v = eye.vertices;
      if (!v || v.length < 8) {
        this._drawRoundRectPath(ctx, eye.x, eye.y, eye.width, eye.height, eye.radius);
        return;
      }

      const r = Math.min(eye.radius, eye.width * 0.28, eye.height * 0.45);
      const tl = v[0]; // topLeft
      const tm = v[1]; // topMid
      const tr = v[2]; // topRight
      const br = v[4]; // bottomRight
      const bm = v[5]; // bottomMid (月牙弧控制)
      const bl = v[6]; // bottomLeft

      // 从左上角圆角起点开始
      ctx.moveTo(tl.x + r, tl.y);
      // 上眼睑线: 通过 topMid 弯曲或斜切至右上角
      ctx.quadraticCurveTo(tm.x, tm.y, tr.x - r, tr.y);
      // 右上圆角
      ctx.quadraticCurveTo(tr.x, tr.y, tr.x, tr.y + r);
      // 右侧边下行
      ctx.lineTo(br.x, br.y - r);
      // 右下圆角
      ctx.quadraticCurveTo(br.x, br.y, br.x - r, br.y);
      // 下眼睑线: 通过 bottomMid 向上凹起形成月牙笑眼
      ctx.quadraticCurveTo(bm.x, bm.y, bl.x + r, bl.y);
      // 左下圆角
      ctx.quadraticCurveTo(bl.x, bl.y, bl.x, bl.y - r);
      // 左侧边上行
      ctx.lineTo(tl.x, tl.y + r);
      // 左上圆角闭合
      ctx.quadraticCurveTo(tl.x, tl.y, tl.x + r, tl.y);

      if (typeof ctx.closePath === 'function') {
        ctx.closePath();
      }
    }

    /**
     * 统一圆角矩形绘制
     */
    _drawRoundRectPath(ctx, x, y, w, h, r) {
      if (typeof ctx.roundRect === 'function') {
        ctx.roundRect(x, y, w, h, r);
      } else {
        this._fallbackRoundRect(ctx, x, y, w, h, r);
      }
    }

    /**
     * 绘制高光倒影
     */
    _drawEyeHighlights(ctx, highlights) {
      ctx.shadowColor = 'transparent';
      ctx.shadowBlur = 0;

      for (let i = 0; i < highlights.length; i++) {
        const hl = highlights[i];
        ctx.beginPath();
        ctx.fillStyle = `rgba(255, 255, 255, ${hl.alpha})`;
        ctx.ellipse(hl.x, hl.y, hl.radiusX, hl.radiusY, -Math.PI / 8, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    /**
     * 兼容老旧浏览器的圆角矩形绘制
     */
    _fallbackRoundRect(ctx, x, y, w, h, r) {
      ctx.moveTo(x + r, y);
      ctx.lineTo(x + w - r, y);
      ctx.quadraticCurveTo(x + w, y, x + w, y + r);
      ctx.lineTo(x + w, y + h - r);
      ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
      ctx.lineTo(x + r, y + h);
      ctx.quadraticCurveTo(x, y + h, x, y + h - r);
      ctx.lineTo(x, y + r);
      ctx.quadraticCurveTo(x, y, x + r, y);
    }
  }

  return EyeRenderer;
});
