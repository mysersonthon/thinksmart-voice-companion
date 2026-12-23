/**
 * 🎭 projects/pet-ui/js/emotions-def.js
 * 桌面 AI 灵动萌宠 - 小智协议 21 种情绪几何形变参数定义表
 * 
 * 核心设计:
 * 1. 严格对应小智 21 种情绪协议枚举 (XIAOZHI_EMOTIONS)
 * 2. 覆盖核心大表情: happy, sleepy, curious, winking, geek, surprised, sad, neutral 等
 * 3. 定义上下眼睑弯曲度 (curvatureTop / curvatureBottom)、开合度 (openness)、
 *    眼角倾角 (tilt)、缩放 (scaleX / scaleY)、视线偏置 (offsetX / offsetY) 及特殊形态 (shape)
 * 4. 规范 UMD 导出，兼顾 Node.js 单测与浏览器全局挂载
 */

(function (root, factory) {
  const exported = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.EmotionsDef = exported.EmotionsDef;
    module.exports.XIAOZHI_EMOTIONS = exported.XIAOZHI_EMOTIONS;
  } else {
    root.EmotionsDef = exported.EmotionsDef;
    root.XIAOZHI_EMOTIONS = exported.XIAOZHI_EMOTIONS;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // 小智 21 种标准情绪标签清单
  const XIAOZHI_EMOTIONS = Object.freeze([
    'neutral',      // 中性 / 平静
    'happy',        // 开心 / 月牙笑眼
    'laughing',     // 大笑 / 眯眼狂喜
    'funny',        // 搞笑 / 戏谑歪眼
    'sad',          // 难过 / 八字下垂
    'angry',        // 愤怒 / 倒八字锐角
    'crying',       // 哭泣 / 泪光下垂
    'loving',       // 爱心 / 温柔桃花
    'embarrassed',  // 尴尬 / 汗颜斜视
    'surprised',    // 惊讶 / 大圆眼暴涨
    'shocked',      // 震惊 / 极度睁圆震颤
    'thinking',     // 思考 / 单侧探视右上挑
    'confused',     // 困惑 / 大小眼倾斜
    'sleepy',       // 困倦 / 打盹半闭耷拉
    'relaxed',      // 放松 / 舒缓扁平弧度
    'smart',        // 机智 / 得意挑眉
    'silly',        // 傻笑 / 憨憨呆萌
    'doubtful',     // 怀疑 / 眯眼审视
    'curious',      // 好奇 / 单侧眼挑起探视
    'winking',      // 眨眼 / 单眼闭合调皮
    'geek'          // 极客 / 终端方块代码脸
  ]);

  // 全量情绪几何拓扑参数表 (Cozmo / RoboEyes 倾角眼睑与月牙底弧)
  const EmotionsDef = {
    // 1. 中性 / 平静 (Cozmo 自然态: 消除方框眼镜，呈现瓦力/Cozmo 外低内高机甲内倾角与梯形底盘)
    neutral: {
      openness: 1.0,
      curvatureTop: -0.04,
      curvatureBottom: 0.05,
      topSlope: -0.08,
      bottomArc: 0.05,
      tilt: 0.0,
      scaleX: 1.0,
      scaleY: 1.0,
      offsetX: 0,
      offsetY: 0,
      shape: 'cozmo',
      glowColor: 'rgba(0, 229, 255, 0.55)',
      colorTop: '#00e5ff',
      colorBottom: '#0077b6',
      left: { tilt: 3.0, topSlope: -0.08 },
      right: { tilt: -3.0, topSlope: -0.08 }
    },

    // 2. 开心 (下眼睑向上弯曲形成月牙笑眼, 瞳孔略微放大)
    happy: {
      openness: 0.88,
      curvatureTop: -0.08,
      curvatureBottom: 0.68,
      topSlope: -0.1,
      bottomArc: 0.72,
      tilt: 0.0,
      scaleX: 1.06,
      scaleY: 0.96,
      offsetX: 0,
      offsetY: -5,
      shape: 'cozmo',
      glowColor: 'rgba(0, 229, 255, 0.65)',
      colorTop: '#38bdf8',
      colorBottom: '#0284c7'
    },

    // 3. 大笑 (高度压缩眯眼, 极高月牙弧度)
    laughing: {
      openness: 0.42,
      curvatureTop: 0.1,
      curvatureBottom: 0.85,
      topSlope: 0.0,
      bottomArc: 0.88,
      tilt: 0.0,
      scaleX: 1.12,
      scaleY: 0.82,
      offsetX: 0,
      offsetY: -8,
      shape: 'bezier'
    },

    // 4. 搞笑 / 戏谑 (左右眼不对称倾斜晃动)
    funny: {
      openness: 0.95,
      curvatureTop: -0.1,
      curvatureBottom: 0.35,
      topSlope: -0.1,
      bottomArc: 0.35,
      scaleX: 1.0,
      scaleY: 1.0,
      shape: 'bezier',
      left: { tilt: 9, topSlope: -0.2, offsetY: -6 },
      right: { tilt: -9, topSlope: 0.2, offsetY: 6 }
    },

    // 5. 难过 (眼睑外八字下垂, 眼神低垂无精打采)
    sad: {
      openness: 0.75,
      curvatureTop: 0.28,
      curvatureBottom: -0.15,
      tilt: 8,
      scaleX: 0.95,
      scaleY: 0.9,
      offsetX: 0,
      offsetY: 15,
      shape: 'bezier',
      left: { tilt: 8 },
      right: { tilt: -8 }
    },

    // 6. 愤怒 (倒八字锐角, 红色警示外发光)
    angry: {
      openness: 0.9,
      curvatureTop: 0.38,
      curvatureBottom: -0.12,
      tilt: -14,
      scaleX: 1.02,
      scaleY: 0.9,
      offsetX: 0,
      offsetY: -4,
      shape: 'bezier',
      glowColor: 'rgba(239, 68, 68, 0.55)',
      colorTop: '#f87171',
      colorBottom: '#b91c1c',
      left: { tilt: -14 },
      right: { tilt: 14 }
    },

    // 7. 哭泣 (眼睑外八字下垂, 伴随深蓝水光)
    crying: {
      openness: 0.65,
      curvatureTop: 0.22,
      curvatureBottom: 0.15,
      tilt: 10,
      scaleX: 0.95,
      scaleY: 0.85,
      offsetX: 0,
      offsetY: 12,
      shape: 'bezier',
      glowColor: 'rgba(56, 189, 248, 0.6)',
      colorTop: '#bae6fd',
      colorBottom: '#0284c7',
      left: { tilt: 10 },
      right: { tilt: -10 }
    },

    // 8. 爱心 / 温柔 (粉红柔和渐变, 向上弯曲微甜)
    loving: {
      openness: 0.98,
      curvatureTop: -0.15,
      curvatureBottom: 0.45,
      tilt: 0.0,
      scaleX: 1.08,
      scaleY: 1.05,
      offsetX: 0,
      offsetY: -3,
      shape: 'bezier',
      glowColor: 'rgba(244, 114, 182, 0.55)',
      colorTop: '#f472b6',
      colorBottom: '#db2777'
    },

    // 9. 尴尬 (略微眯眼, 眼神朝右下偏移)
    embarrassed: {
      openness: 0.72,
      curvatureTop: 0.16,
      curvatureBottom: 0.28,
      scaleX: 0.95,
      scaleY: 0.9,
      offsetX: 12,
      offsetY: 10,
      shape: 'bezier',
      left: { tilt: 6 },
      right: { tilt: -6 }
    },

    // 10. 惊讶 (眼眶暴涨睁圆, 开合与尺寸大幅放大)
    surprised: {
      openness: 1.35,
      curvatureTop: -0.25,
      curvatureBottom: -0.25,
      tilt: 0.0,
      scaleX: 1.15,
      scaleY: 1.25,
      offsetX: 0,
      offsetY: 0,
      shape: 'bezier',
      glowColor: 'rgba(250, 204, 21, 0.55)',
      colorTop: '#fef08a',
      colorBottom: '#eab308'
    },

    // 11. 震惊 (暴睁至极限, 伴随警示金红光)
    shocked: {
      openness: 1.45,
      curvatureTop: -0.32,
      curvatureBottom: -0.32,
      tilt: 0.0,
      scaleX: 1.2,
      scaleY: 1.32,
      offsetX: 0,
      offsetY: 0,
      shape: 'bezier',
      glowColor: 'rgba(239, 68, 68, 0.65)',
      colorTop: '#fecaca',
      colorBottom: '#ef4444'
    },

    // 12. 思考 (眼神上挑探看, 双眼上眼睑明显下切压低，眼神深邃)
    thinking: {
      openness: 0.86,
      curvatureTop: 0.16,
      curvatureBottom: 0.02,
      topSlope: -0.16,
      bottomArc: 0.04,
      scaleX: 0.98,
      scaleY: 0.98,
      offsetX: 16,
      offsetY: -18,
      shape: 'cozmo',
      left: { scaleY: 1.04, tilt: 5, topSlope: -0.18 },
      right: { scaleY: 0.84, tilt: -7, topSlope: -0.14 }
    },

    // 13. 困惑 (一大一小两眼倾角截然不同)
    confused: {
      openness: 0.95,
      curvatureTop: 0.0,
      curvatureBottom: 0.0,
      scaleX: 1.0,
      scaleY: 1.0,
      shape: 'bezier',
      left: { openness: 1.22, scaleY: 1.16, tilt: 8, offsetY: -6 },
      right: { openness: 0.66, scaleY: 0.82, tilt: -12, offsetY: 6 }
    },

    // 14. 困倦 / 打盹 (眼睑半垂耷拉, 低垂机甲双缝待机)
    sleepy: {
      openness: 0.32,
      curvatureTop: 0.38,
      curvatureBottom: 0.0,
      topSlope: -0.06,
      bottomArc: 0.02,
      tilt: 4,
      scaleX: 0.95,
      scaleY: 0.78,
      offsetX: 0,
      offsetY: 16,
      shape: 'cozmo',
      left: { tilt: 4 },
      right: { tilt: -4 }
    },

    // 15. 放松 (扁平温和舒展)
    relaxed: {
      openness: 0.66,
      curvatureTop: 0.14,
      curvatureBottom: 0.22,
      tilt: 0.0,
      scaleX: 1.02,
      scaleY: 0.86,
      offsetX: 0,
      offsetY: 4,
      shape: 'bezier'
    },

    // 16. 机智 / 得意 (单边挑眉上扬)
    smart: {
      openness: 0.96,
      curvatureTop: 0.0,
      curvatureBottom: 0.22,
      scaleX: 1.0,
      scaleY: 1.0,
      shape: 'bezier',
      left: { tilt: -9, offsetY: -10, openness: 1.08 },
      right: { tilt: 6, offsetY: 0, openness: 0.88 }
    },

    // 17. 傻笑 / 呆萌 (憨厚大圆微扁)
    silly: {
      openness: 1.04,
      curvatureTop: -0.1,
      curvatureBottom: 0.32,
      scaleX: 1.06,
      scaleY: 0.96,
      shape: 'bezier',
      left: { offsetX: -10, offsetY: 4 },
      right: { offsetX: 10, offsetY: 4 }
    },

    // 18. 怀疑 (双眼横向审视微闭, 挑眉非对称)
    doubtful: {
      openness: 0.58,
      curvatureTop: 0.22,
      curvatureBottom: 0.12,
      topSlope: -0.15,
      bottomArc: 0.12,
      scaleX: 0.96,
      scaleY: 0.8,
      offsetX: -14,
      offsetY: 0,
      shape: 'bezier',
      left: { tilt: -5, topSlope: -0.22 },
      right: { tilt: 5, topSlope: 0.18 }
    },

    // 19. 好奇 (单侧眼睛挑起、倾斜探视)
    curious: {
      openness: 1.1,
      curvatureTop: -0.1,
      curvatureBottom: 0.0,
      topSlope: -0.15,
      bottomArc: 0.05,
      scaleX: 1.0,
      scaleY: 1.0,
      offsetX: 12,
      offsetY: -8,
      shape: 'bezier',
      left: { openness: 1.25, tilt: 10, topSlope: -0.28, scaleY: 1.16, offsetY: -14 },
      right: { openness: 0.86, tilt: -6, topSlope: 0.22, scaleY: 0.88, offsetY: 0 }
    },

    // 20. 调皮眨眼 (一只眼正常睁大，另一只眼弯曲闭合并跳跃)
    winking: {
      openness: 1.0,
      curvatureTop: 0.0,
      curvatureBottom: 0.0,
      topSlope: -0.06,
      bottomArc: 0.04,
      tilt: 0.0,
      scaleX: 1.0,
      scaleY: 1.0,
      shape: 'bezier',
      left: { openness: 1.06, curvatureBottom: 0.12, bottomArc: 0.15 },
      right: { openness: 0.06, curvatureTop: 0.24, curvatureBottom: 0.24, topSlope: 0.3, bottomArc: 0.3, scaleY: 0.3 }
    },

    // 21. 极客 / 代码脸 (变换为极客风格的数字终端方框矩阵)
    geek: {
      openness: 1.0,
      curvatureTop: 0.0,
      curvatureBottom: 0.0,
      topSlope: 0.0,
      bottomArc: 0.0,
      tilt: 0.0,
      scaleX: 0.96,
      scaleY: 0.96,
      offsetX: 0,
      offsetY: 0,
      shape: 'rect',
      glowColor: 'rgba(34, 197, 94, 0.65)',
      colorTop: '#4ade80',
      colorBottom: '#15803d'
    }
  };

  // Cozmo 特色非对称挑眉 (skeptic 别名与专有定义)
  EmotionsDef.skeptic = {
    openness: 0.95,
    curvatureTop: 0.05,
    curvatureBottom: 0.08,
    topSlope: -0.1,
    bottomArc: 0.1,
    scaleX: 1.0,
    scaleY: 1.0,
    shape: 'cozmo',
    left: { openness: 1.25, tilt: 9, topSlope: -0.28, scaleY: 1.14, offsetY: -12 },
    right: { openness: 0.65, tilt: -7, topSlope: 0.22, scaleY: 0.80, offsetY: 6 }
  };

  // Cozmo 专注状态 (focused 专有定义)
  EmotionsDef.focused = {
    openness: 0.82,
    curvatureTop: 0.18,
    curvatureBottom: 0.02,
    topSlope: -0.16,
    bottomArc: 0.04,
    tilt: 0.0,
    scaleX: 1.0,
    scaleY: 0.95,
    offsetX: 0,
    offsetY: -8,
    shape: 'cozmo',
    left: { tilt: 4, topSlope: -0.18 },
    right: { tilt: -4, topSlope: -0.18 }
  };

  return {
    EmotionsDef,
    XIAOZHI_EMOTIONS
  };
});
