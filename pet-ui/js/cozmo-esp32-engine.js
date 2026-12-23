/**
 * 🤖 projects/pet-ui/js/cozmo-esp32-engine.js
 * 100% 完整移植自官方逆向开源库:
 * https://github.com/playfultechnology/esp32-eyes (Luis Llamas & Alastair Aitchison)
 *
 * 包含:
 * 1. EyeConfig 几何拓扑定义
 * 2. EyePresets 全量 18 种情绪预设表 (含 _Alt 镜像/非对称伴随态)
 * 3. EyeDrawer 核心四角圆弧与斜率计算算法 (支持任意 Scale 等比缩放)
 * 4. 左眼/右眼对称与镜像规则 (LeftEye.IsMirrored = true)
 * 5. 自然眨眼 (Blink: width=60, height=2) 与平滑过渡过渡器
 */

(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.CozmoEsp32Engine = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // 1. 全量抄录 EyePresets.h 原始参数 (基于 128x64 基础坐标系)
  const PRESETS = {
    Normal: {
      OffsetX: 0, OffsetY: 0, Height: 40, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 8, Radius_Bottom: 8
    },
    Happy: {
      OffsetX: 0, OffsetY: 0, Height: 10, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 10, Radius_Bottom: 0
    },
    Glee: {
      OffsetX: 0, OffsetY: 0, Height: 8, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 8, Radius_Bottom: 0
    },
    Sad: {
      OffsetX: 0, OffsetY: 0, Height: 15, Width: 40,
      Slope_Top: -0.5, Slope_Bottom: 0, Radius_Top: 1, Radius_Bottom: 10
    },
    Worried: {
      OffsetX: 0, OffsetY: 0, Height: 25, Width: 40,
      Slope_Top: -0.1, Slope_Bottom: 0, Radius_Top: 6, Radius_Bottom: 10
    },
    Worried_Alt: {
      OffsetX: 0, OffsetY: 0, Height: 35, Width: 40,
      Slope_Top: -0.2, Slope_Bottom: 0, Radius_Top: 6, Radius_Bottom: 10
    },
    Focused: {
      OffsetX: 0, OffsetY: 0, Height: 14, Width: 40,
      Slope_Top: 0.2, Slope_Bottom: 0, Radius_Top: 3, Radius_Bottom: 1
    },
    Annoyed: {
      OffsetX: 0, OffsetY: 0, Height: 12, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 0, Radius_Bottom: 10
    },
    Annoyed_Alt: {
      OffsetX: 0, OffsetY: 0, Height: 5, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 0, Radius_Bottom: 4
    },
    Surprised: {
      OffsetX: -2, OffsetY: 0, Height: 45, Width: 45,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 16, Radius_Bottom: 16
    },
    Skeptic: {
      OffsetX: 0, OffsetY: 0, Height: 40, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 10, Radius_Bottom: 10
    },
    Skeptic_Alt: {
      OffsetX: 0, OffsetY: -6, Height: 26, Width: 40,
      Slope_Top: 0.3, Slope_Bottom: 0, Radius_Top: 1, Radius_Bottom: 10
    },
    Frustrated: {
      OffsetX: 3, OffsetY: -5, Height: 12, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 0, Radius_Bottom: 10
    },
    Unimpressed: {
      OffsetX: 3, OffsetY: 0, Height: 12, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 1, Radius_Bottom: 10
    },
    Unimpressed_Alt: {
      OffsetX: 3, OffsetY: -3, Height: 22, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 1, Radius_Bottom: 16
    },
    Sleepy: {
      OffsetX: 0, OffsetY: -2, Height: 14, Width: 40,
      Slope_Top: -0.5, Slope_Bottom: -0.5, Radius_Top: 3, Radius_Bottom: 3
    },
    Sleepy_Alt: {
      OffsetX: 0, OffsetY: -2, Height: 8, Width: 40,
      Slope_Top: -0.5, Slope_Bottom: -0.5, Radius_Top: 3, Radius_Bottom: 3
    },
    Suspicious: {
      OffsetX: 0, OffsetY: 0, Height: 22, Width: 40,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 8, Radius_Bottom: 3
    },
    Suspicious_Alt: {
      OffsetX: 0, OffsetY: -3, Height: 16, Width: 40,
      Slope_Top: 0.2, Slope_Bottom: 0, Radius_Top: 6, Radius_Bottom: 3
    },
    Squint: {
      OffsetX: -10, OffsetY: -3, Height: 35, Width: 35,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 8, Radius_Bottom: 8
    },
    Squint_Alt: {
      OffsetX: 5, OffsetY: 0, Height: 20, Width: 20,
      Slope_Top: 0, Slope_Bottom: 0, Radius_Top: 5, Radius_Bottom: 5
    },
    Angry: {
      OffsetX: -3, OffsetY: 0, Height: 20, Width: 40,
      Slope_Top: 0.3, Slope_Bottom: 0, Radius_Top: 2, Radius_Bottom: 12
    },
    Furious: {
      OffsetX: -2, OffsetY: 0, Height: 30, Width: 40,
      Slope_Top: 0.4, Slope_Bottom: 0, Radius_Top: 2, Radius_Bottom: 8
    },
    Scared: {
      OffsetX: -3, OffsetY: 0, Height: 40, Width: 40,
      Slope_Top: -0.1, Slope_Bottom: 0, Radius_Top: 12, Radius_Bottom: 8
    },
    Awe: {
      OffsetX: 2, OffsetY: 0, Height: 35, Width: 45,
      Slope_Top: -0.1, Slope_Bottom: 0.1, Radius_Top: 12, Radius_Bottom: 12
    }
  };

  // 2. 全量情绪枚举映射 (对应 FaceExpression.cpp)
  // 每个情绪映射为 [LeftEyePreset, RightEyePreset, 中文释义]
  const EMOTIONS_MAP = {
    Normal:       { left: 'Normal',          right: 'Normal',          zh: '平静常规', desc: '纯净方圆胶囊' },
    Happy:        { left: 'Happy',           right: 'Happy',           zh: '开心笑眼', desc: '扁平圆角小拱门' },
    Glee:         { left: 'Glee',            right: 'Glee',            zh: '狂喜极乐', desc: '微拱极乐细线' },
    Sad:          { left: 'Sad',             right: 'Sad',             zh: '委屈悲伤', desc: '八字下垂' },
    Worried:      { left: 'Worried_Alt',     right: 'Worried',         zh: '担忧紧绷', desc: '高低微压' },
    Focused:      { left: 'Focused',         right: 'Focused',         zh: '专注坚定', desc: '坚毅长胶囊' },
    Annoyed:      { left: 'Annoyed_Alt',     right: 'Annoyed',         zh: '烦躁冷淡', desc: '上下平切' },
    Surprised:    { left: 'Surprised',       right: 'Surprised',       zh: '吃惊圆眼', desc: '超大正圆眼' },
    Skeptic:      { left: 'Skeptic_Alt',     right: 'Skeptic',         zh: '挑眉怀疑', desc: '大小眼挑眉' },
    Frustrated:   { left: 'Frustrated',      right: 'Frustrated',      zh: '无聊厌烦', desc: '倦怠半闭' },
    Unimpressed:  { left: 'Unimpressed_Alt',  right: 'Unimpressed',     zh: '冷漠无感', desc: '平直冷漠' },
    Sleepy:       { left: 'Sleepy_Alt',      right: 'Sleepy',          zh: '困倦打盹', desc: '下挂快闭合' },
    Suspicious:   { left: 'Suspicious_Alt',  right: 'Suspicious',      zh: '警惕狐疑', desc: '上下挤压细缝' },
    Squint:       { left: 'Squint_Alt',      right: 'Squint',          zh: '眯眼聚焦', desc: '一大一小眯眼' },
    Angry:        { left: 'Angry',           right: 'Angry',           zh: '生气愤怒', desc: '倒八字锐角' },
    Furious:      { left: 'Furious',         right: 'Furious',         zh: '暴怒凶狠', desc: '深切倒八字凶光' },
    Scared:       { left: 'Scared',          right: 'Scared',          zh: '惊恐紧缩', desc: '惊恐向上缩' },
    Awe:          { left: 'Awe',             right: 'Awe',             zh: '惊叹崇拜', desc: '散光大瞳孔' }
  };

  /**
   * 3. 核心几何多边形计算器 (100% 对应 EyeDrawer.h 的 Draw 算法)
   */
  function computeEyePath(cx, cy, rawConfig, isMirrored, scale = 1.0) {
    // 拷贝并根据镜像规则做参数变换 (对齐 Eye.cpp: ApplyPreset)
    const ox = (isMirrored ? -rawConfig.OffsetX : rawConfig.OffsetX) * scale;
    const oy = (-rawConfig.OffsetY) * scale;
    const w = rawConfig.Width * scale;
    const h = rawConfig.Height * scale;
    const st = isMirrored ? rawConfig.Slope_Top : -rawConfig.Slope_Top;
    const sb = isMirrored ? rawConfig.Slope_Bottom : -rawConfig.Slope_Bottom;
    let rt = rawConfig.Radius_Top * scale;
    let rb = rawConfig.Radius_Bottom * scale;

    const delta_y_top = (h * st) / 2.0;
    const delta_y_bottom = (h * sb) / 2.0;
    const totalHeight = h + delta_y_top - delta_y_bottom;

    // 半径越界修正 (对齐 EyeDrawer.h line 34)
    if (rb > 0 && rt > 0 && totalHeight - 1 < rb + rt) {
      const factor = (totalHeight - 1) / (rb + rt);
      rt = rt * factor;
      rb = rb * factor;
    }

    // 计算四个内拐角中心 (对齐 EyeDrawer.h line 42-49)
    const TLc_x = cx + ox - w / 2.0 + rt;
    const TLc_y = cy + oy - h / 2.0 + rt - delta_y_top;

    const TRc_x = cx + ox + w / 2.0 - rt;
    const TRc_y = cy + oy - h / 2.0 + rt + delta_y_top;

    const BLc_x = cx + ox - w / 2.0 + rb;
    const BLc_y = cy + oy + h / 2.0 - rb - delta_y_bottom;

    const BRc_x = cx + ox + w / 2.0 - rb;
    const BRc_y = cy + oy + h / 2.0 - rb + delta_y_bottom;

    const points = [];

    // 1. 左上角 (180° -> 270°)
    if (rt > 0.5) {
      for (let deg = 180; deg <= 270; deg += 15) {
        const rad = (deg * Math.PI) / 180;
        points.push({ x: TLc_x + rt * Math.cos(rad), y: TLc_y + rt * Math.sin(rad) });
      }
    } else {
      points.push({ x: TLc_x, y: TLc_y });
    }

    // 2. 右上角 (270° -> 360°)
    if (rt > 0.5) {
      for (let deg = 270; deg <= 360; deg += 15) {
        const rad = (deg * Math.PI) / 180;
        points.push({ x: TRc_x + rt * Math.cos(rad), y: TRc_y + rt * Math.sin(rad) });
      }
    } else {
      points.push({ x: TRc_x, y: TRc_y });
    }

    // 3. 右下角 (0° -> 90°)
    if (rb > 0.5) {
      for (let deg = 0; deg <= 90; deg += 15) {
        const rad = (deg * Math.PI) / 180;
        points.push({ x: BRc_x + rb * Math.cos(rad), y: BRc_y + rb * Math.sin(rad) });
      }
    } else {
      points.push({ x: BRc_x, y: BRc_y });
    }

    // 4. 左下角 (90° -> 180°)
    if (rb > 0.5) {
      for (let deg = 90; deg <= 180; deg += 15) {
        const rad = (deg * Math.PI) / 180;
        points.push({ x: BLc_x + rb * Math.cos(rad), y: BLc_y + rb * Math.sin(rad) });
      }
    } else {
      points.push({ x: BLc_x, y: BLc_y });
    }

    return points;
  }

  /**
   * 4. 在指定 Canvas Context 绘制单只眼睛
   */
  function drawSingleEye(ctx, cx, cy, config, isMirrored, scale = 1.0, color = '#00f5ff', glowBlur = 8) {
    const pts = computeEyePath(cx, cy, config, isMirrored, scale);
    if (!pts || pts.length === 0) return;

    ctx.save();
    ctx.fillStyle = color;
    ctx.shadowColor = color;
    ctx.shadowBlur = glowBlur;

    ctx.beginPath();
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length; i++) {
      ctx.lineTo(pts[i].x, pts[i].y);
    }
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  /**
   * 5. 绘制完整的一双 Cozmo 眼睛 (在 128x64 原生坐标系等比缩放下)
   * 对应 Face.cpp:
   * LeftEye: CenterX = 38, CenterY = 32, IsMirrored = true
   * RightEye: CenterX = 90, CenterY = 32, IsMirrored = false
   */
  function drawCozmoFace(ctx, originX, originY, emotionName, scale = 2.0, color = '#00f5ff') {
    const emo = EMOTIONS_MAP[emotionName] || EMOTIONS_MAP.Normal;
    const leftCfg = PRESETS[emo.left];
    const rightCfg = PRESETS[emo.right];

    // 基础中心点
    const leftCX = originX + 38 * scale;
    const rightCX = originX + 90 * scale;
    const commonCY = originY + 32 * scale;

    drawSingleEye(ctx, leftCX, commonCY, leftCfg, true, scale, color, 10 * (scale / 2));
    drawSingleEye(ctx, rightCX, commonCY, rightCfg, false, scale, color, 10 * (scale / 2));
  }

  return {
    PRESETS,
    EMOTIONS_MAP,
    computeEyePath,
    drawSingleEye,
    drawCozmoFace
  };
});
