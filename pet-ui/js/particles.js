/**
 * 💤 projects/pet-ui/js/particles.js
 * 桌面 AI 灵动萌宠 - 呼噜 "Zzz" 轻量 Canvas 字符微粒子系统
 * 
 * 核心特性:
 * 1. 纯 Canvas 字符渲染: 针对 "Z" / "z" / "Zzz" 浮动文本的高效轻量绘制
 * 2. 仿生轻柔漂浮动力学: 向上匀速漂浮伴随正弦横向轻微波浪摆动
 * 3. 顺滑生命周期: 前 20% 渐进淡入 (0 -> 1)，尾部 30% 平滑淡出 (1 -> 0)
 * 4. 严格内存上限与零泄漏: 超出 maxLife 或透明度归零自动回收
 * 5. 跨端无缝适配: UMD 规范，Node.js 离线单测与浏览器端 60FPS 零开销兼容
 */

(function (root, factory) {
  const exported = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.ParticleSystem = exported;
  } else {
    root.ParticleSystem = exported;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const DEFAULT_OPTIONS = {
    maxParticles: 12,
    spawnInterval: 1200,
    origin: { x: 780, y: 320 },
    defaultMaxLife: 4200,
    defaultSize: 26,
    defaultVx: 12,
    defaultVy: -42
  };

  const ZZZ_TEXTS = ['z', 'Z', 'Zz', 'Zzz'];

  function resolveValue(val, fallback) {
    return val !== undefined ? val : fallback;
  }

  function computeAlpha(life, maxLife) {
    if (maxLife <= 0) return 0;
    const progress = Math.min(1.0, Math.max(0.0, life / maxLife));
    if (progress < 0.2) {
      return progress / 0.2;
    }
    if (progress > 0.7) {
      return Math.max(0, (1.0 - progress) / 0.3);
    }
    return 1.0;
  }

  function buildParticleProps(options, origin, defaultMaxLife) {
    const vx = resolveValue(options.vx, DEFAULT_OPTIONS.defaultVx + (Math.random() * 6 - 3));
    const vy = resolveValue(options.vy, DEFAULT_OPTIONS.defaultVy + (Math.random() * 8 - 4));
    const size = resolveValue(options.size, DEFAULT_OPTIONS.defaultSize + (Math.random() * 6 - 3));
    return {
      x: resolveValue(options.x, origin.x),
      y: resolveValue(options.y, origin.y),
      vx,
      vy,
      size,
      alpha: resolveValue(options.alpha, 0),
      life: 0,
      maxLife: resolveValue(options.maxLife, defaultMaxLife)
    };
  }

  class ParticleSystem {
    constructor(options = {}) {
      this.maxParticles = options.maxParticles || DEFAULT_OPTIONS.maxParticles;
      this.spawnInterval = options.spawnInterval || DEFAULT_OPTIONS.spawnInterval;
      this.origin = options.origin ? { x: options.origin.x, y: options.origin.y } : { ...DEFAULT_OPTIONS.origin };
      this.defaultMaxLife = options.defaultMaxLife || DEFAULT_OPTIONS.defaultMaxLife;

      this.particles = [];
      this.active = false;
      this._spawnTimer = 0;
      this._textIndex = 0;
    }

    start() {
      this.active = true;
    }

    stop() {
      this.active = false;
      this._spawnTimer = 0;
    }

    clear() {
      this.particles.length = 0;
      this._spawnTimer = 0;
    }

    getParticles() {
      return this.particles;
    }

    spawn(options = {}) {
      if (this.particles.length >= this.maxParticles) {
        this.particles.shift();
      }

      const text = options.text || ZZZ_TEXTS[this._textIndex % ZZZ_TEXTS.length];
      this._textIndex++;

      const p = Object.assign({ text }, buildParticleProps(options, this.origin, this.defaultMaxLife));
      this.particles.push(p);
      return p;
    }

    update(dt) {
      const deltaSec = dt / 1000;
      this._handleSpawning(dt);
      this._updateParticles(dt, deltaSec);
    }

    _handleSpawning(dt) {
      if (!this.active) return;
      this._spawnTimer += dt;
      while (this._spawnTimer >= this.spawnInterval) {
        this._spawnTimer -= this.spawnInterval;
        if (this.particles.length < this.maxParticles) {
          this.spawn();
        }
      }
    }

    _updateParticles(dt, deltaSec) {
      const survivors = [];
      for (let i = 0; i < this.particles.length; i++) {
        const p = this.particles[i];
        p.life += dt;
        if (p.life >= p.maxLife) {
          continue;
        }

        p.x += p.vx * deltaSec + Math.sin(p.life * 0.003) * 0.4;
        p.y += p.vy * deltaSec;
        p.alpha = computeAlpha(p.life, p.maxLife);

        if (p.alpha > 0.0005 || p.life < p.maxLife * 0.2) {
          survivors.push(p);
        }
      }
      this.particles = survivors;
    }

    render(ctx) {
      if (!ctx || this.particles.length === 0) return;
      ctx.save();
      for (let i = 0; i < this.particles.length; i++) {
        const p = this.particles[i];
        const alphaClamped = Math.max(0, Math.min(1, p.alpha));
        ctx.font = `600 ${Math.round(p.size)}px "Segoe UI", -apple-system, sans-serif`;
        ctx.fillStyle = `rgba(103, 232, 249, ${alphaClamped.toFixed(3)})`;
        ctx.fillText(p.text, p.x, p.y);
      }
      ctx.restore();
    }
  }

  return ParticleSystem;
});
