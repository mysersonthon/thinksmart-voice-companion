/**
 * 🧪 projects/pet-ui/test/test-idle-loop.js
 * 桌面 AI 灵动萌宠 - 自主闲置漫游、打盹状态机与 Zzz 粒子系统自动化单测套件
 * 
 * 遵照工单 09 验收标准:
 * 1. 自主行为触发断言: 在无外界干预下持续运行，在 30 秒内必随机产生至少一种闲置小动作 (张望/伸懒腰/叹气/打哈欠)
 * 2. 睡眠过渡断言: 模拟推进时间至 300 秒，状态机自动翻转为 sleeping 并生成至少 3 颗 “Zzz” 粒子
 * 3. 瞬间苏醒断言: 在 sleeping 状态下调用 wake()，50ms 内清除粒子并将眼睛开合度恢复至 100% (openness = 1.0)
 * 4. 运算性能与内存安全: 单帧计算耗时 < 5ms，粒子自动回收无泄漏
 */

const assert = require('assert');

// 导入待测核心模块
const { ParticleSystem } = require('../js/particles.js');
const { IdleLoop } = require('../js/idle-loop.js');
const { EmotionEngine } = require('../js/emotion-engine.js');
const { SaccadeEngine } = require('../js/saccade-engine.js');

let passedTests = 0;
let totalTests = 0;

function runTest(name, fn) {
  totalTests++;
  try {
    fn();
    console.log(`  ✅ [PASS] ${name}`);
    passedTests++;
  } catch (err) {
    console.error(`  ❌ [FAIL] ${name}: ${err.message}`);
    throw err;
  }
}

console.log('==================================================================');
console.log('  🧪 开始运行 Ticket-09 闲置行为树与 Zzz 粒子系统自动化单测');
console.log('==================================================================\n');

// -----------------------------------------------------------------------------
// 测试套件 1: ParticleSystem 字符粒子系统与生命周期管理
// -----------------------------------------------------------------------------
console.log('>>> [Suite 1: ParticleSystem 字符粒子系统与淡入淡出生命周期]');

runTest('1.1 ParticleSystem 初始化与参数配置契约', () => {
  const ps = new ParticleSystem({
    maxParticles: 15,
    spawnInterval: 800,
    origin: { x: 750, y: 300 }
  });

  assert.strictEqual(ps.maxParticles, 15, 'maxParticles 应与传入配置一致');
  assert.strictEqual(ps.spawnInterval, 800, 'spawnInterval 应与传入配置一致');
  assert.deepStrictEqual(ps.origin, { x: 750, y: 300 }, 'origin 应与传入配置一致');
  assert.strictEqual(ps.getParticles().length, 0, '初始粒子列表应为空');
});

runTest('1.2 粒子生成、向上漂浮与物理速度更新', () => {
  const ps = new ParticleSystem({
    origin: { x: 750, y: 300 }
  });

  ps.spawn({ text: 'Z', x: 750, y: 300, vy: -40, vx: 10 });
  const particles = ps.getParticles();
  assert.strictEqual(particles.length, 1, '应成功生成 1 颗粒子');

  const p = particles[0];
  assert.strictEqual(p.text, 'Z', '粒子字符应为 Z');
  assert.strictEqual(p.x, 750);
  assert.strictEqual(p.y, 300);

  // 步进 500ms
  ps.update(500);
  assert(p.y < 300, `向上漂浮时 y 必须递减 (当前 y: ${p.y})`);
  assert(p.x > 750, `向右漂移时 x 必须递增 (当前 x: ${p.x})`);
  assert(p.life > 0, '粒子存活时间必须随 update 累加');
});

runTest('1.3 粒子半透明淡入淡出曲线与生命周期销毁', () => {
  const ps = new ParticleSystem({
    maxParticles: 10,
    spawnInterval: 1000
  });

  const p = ps.spawn({ text: 'Zzz', maxLife: 2000 });
  assert.strictEqual(p.alpha, 0, '粒子诞生初期透明度应从 0 渐进');

  // 经过前 20% 寿命 (400ms)，alpha 应淡入接近 1.0
  ps.update(400);
  assert(p.alpha > 0.8, `淡入期结束时透明度应接近 1.0 (当前 alpha: ${p.alpha})`);

  // 经过寿命中间期 (1200ms 累计)
  ps.update(800);
  assert(p.alpha > 0.5, `中间存活期透明度应维持高可见度 (当前 alpha: ${p.alpha})`);

  // 推进至寿命极限 (累计 2100ms > maxLife 2000ms)，粒子应被自动垃圾回收销毁
  ps.update(900);
  assert.strictEqual(ps.getParticles().length, 0, '寿命耗尽后粒子必须被自动移除，杜绝内存泄漏');
});

runTest('1.4 ParticleSystem.clear() 瞬时清空能力', () => {
  const ps = new ParticleSystem();
  ps.spawn({ text: 'Z' });
  ps.spawn({ text: 'Zz' });
  ps.spawn({ text: 'Zzz' });
  assert.strictEqual(ps.getParticles().length, 3, '清空前应有 3 颗粒子');

  ps.clear();
  assert.strictEqual(ps.getParticles().length, 0, 'clear() 执行后粒子数组必须瞬时清零');
});

runTest('1.5 Canvas 渲染容错与纯 Node.js mock 绘制兼容性', () => {
  const ps = new ParticleSystem();
  ps.spawn({ text: 'Z', x: 750, y: 300 });

  let filledText = null;
  let fontSet = null;
  const mockCtx = {
    save: () => {},
    restore: () => {},
    fillText: (text, x, y) => { filledText = { text, x, y }; },
    set font(f) { fontSet = f; },
    get font() { return fontSet; },
    fillStyle: '#000'
  };

  assert.doesNotThrow(() => {
    ps.render(mockCtx);
  }, '在具备 mock 2D 上下文的环境下调用 render 不应抛错');
  assert.strictEqual(filledText.text, 'Z', '应正确将粒子文本绘制到上下文中');
});

// -----------------------------------------------------------------------------
// 测试套件 2: IdleLoop 闲置行为树与时间步进状态机
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 2: IdleLoop 闲置行为树与阶段状态机]');

runTest('2.1 初始闲置状态与度量指标基线断言', () => {
  const idle = new IdleLoop();
  assert.strictEqual(idle.getIdleTime(), 0, '初始 idleTime 必须为 0');
  assert.strictEqual(idle.getState(), 'awake', '初始状态必须为 awake');
  assert.strictEqual(idle.getBoredomLevel(), 0, '初始 boredom_level 必须为 0');
  assert.strictEqual(idle.getFatigueLevel(), 0, '初始 fatigue_level 必须为 0');
});

runTest('2.2 验收断言 1: 0~60s 轻度闲置并在 30 秒内必产生至少一种闲置小动作', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const idle = new IdleLoop({
    engine,
    emotionEngine,
    // 将动作检测窗口配置在 [6s, 12s]，确保 30 秒内必触发
    minActionInterval: 6000,
    maxActionInterval: 12000
  });

  let actionsTriggered = [];
  idle.on('action', (actionName, details) => {
    actionsTriggered.push({ actionName, details, time: idle.getIdleTime() });
  });

  // 虚拟时间步进 30 秒 (每帧 100ms 迭代)
  const dt = 100;
  for (let t = 0; t < 30000; t += dt) {
    idle.update(dt);
  }

  assert.strictEqual(idle.getState(), 'awake', '30 秒时处于轻度闲置，状态仍为 awake');
  assert(idle.getIdleTime() >= 30000, 'idleTime 累计应达到 30 秒');
  assert(actionsTriggered.length >= 1, `在无外界干预下持续运行 30 秒，必随机产生至少一种小动作 (实际产生: ${actionsTriggered.length} 次)`);

  const validActionNames = ['look_around', 'stretch', 'sigh', 'yawn', 'peek'];
  for (const act of actionsTriggered) {
    assert(validActionNames.includes(act.actionName), `产生的小动作类型必须合法: ${act.actionName}`);
  }
});

runTest('2.3 60~180s 中度闲置状态与 boredom_level 升高断言', () => {
  const idle = new IdleLoop();
  // 步进至 90 秒
  idle.advanceTime(90000);

  assert.strictEqual(idle.getState(), 'bored', '90 秒时应处于中度闲置 bored 状态');
  assert(idle.getBoredomLevel() >= 0.5, `中度闲置下 boredom_level 必须 >= 0.5 (当前: ${idle.getBoredomLevel()})`);
  assert(idle.getFatigueLevel() < 0.6, '90 秒时 fatigue_level 不应过高');
});

runTest('2.4 180~300s 困倦预备期与 fatigue_level 升高断言', () => {
  const idle = new IdleLoop();
  // 步进至 240 秒
  idle.advanceTime(240000);

  assert.strictEqual(idle.getState(), 'drowsy', '240 秒时应处于困倦预备期 drowsy 状态');
  assert(idle.getFatigueLevel() >= 0.6, `困倦期 fatigue_level 必须 >= 0.6 (当前: ${idle.getFatigueLevel()})`);
});

runTest('2.5 验收断言 2: 推进时间至 300 秒，状态自动翻转为 sleeping 并生成至少 3 颗 Zzz 粒子', () => {
  const ps = new ParticleSystem({ spawnInterval: 1200 });
  const emotionEngine = new EmotionEngine();
  const idle = new IdleLoop({
    particleSystem: ps,
    emotionEngine,
    sleepThreshold: 300000
  });

  // 推进时间直接到达 300 秒 (5分钟)
  idle.advanceTime(300000);
  assert.strictEqual(idle.getState(), 'sleeping', '300 秒时状态机必须自动翻转为 sleeping');
  assert.strictEqual(idle.getFatigueLevel(), 1.0, '深度睡眠态 fatigue_level 应达到 1.0');

  // 进入 sleeping 之后继续在睡眠中呼吸漂浮 4 秒，使粒子系统有充足节拍发射
  for (let i = 0; i < 40; i++) {
    idle.update(100);
  }

  const particles = ps.getParticles();
  assert(particles.length >= 3, `在 sleeping 深度睡眠态下，必须生成至少 3 颗 “Zzz” 浮动粒子 (当前生成: ${particles.length} 颗)`);

  for (const p of particles) {
    assert(['Z', 'z', 'Zz', 'Zzz'].some(txt => p.text.includes(txt)), `粒子文本必须包含 Zzz 拟声词 (实际: ${p.text})`);
  }
});

runTest('2.6 验收断言 3: 在 sleeping 状态下调用 wake()，50ms 内清除粒子并将眼睛开合度恢复至 100%', () => {
  const ps = new ParticleSystem({ spawnInterval: 1000 });
  const emotionEngine = new EmotionEngine();
  const idle = new IdleLoop({
    particleSystem: ps,
    emotionEngine,
    sleepThreshold: 300000
  });

  // 推进至睡眠状态并产生粒子
  idle.advanceTime(300000);
  idle.update(3000);
  assert.strictEqual(idle.getState(), 'sleeping');
  assert(ps.getParticles().length >= 3, '唤醒前必须已存在睡眠粒子');

  // 触发瞬间苏醒
  idle.wake();

  // 立即检查粒子清理
  assert.strictEqual(ps.getParticles().length, 0, '调用 wake() 后所有 Zzz 粒子必须被立即清除');
  assert.strictEqual(idle.getState(), 'awake', 'wake() 后状态机必须立即恢复为 awake');
  assert.strictEqual(idle.getIdleTime(), 0, 'wake() 后 idleTime 必须清零');
  assert.strictEqual(idle.getBoredomLevel(), 0, 'wake() 后 boredom_level 必须清零');
  assert.strictEqual(idle.getFatigueLevel(), 0, 'wake() 后 fatigue_level 必须清零');

  // 步进 50ms 模拟极速过渡，断言眼睛开合度恢复至 100% (openness = 1.0)
  idle.update(50);
  emotionEngine.update(50);

  const eyeParams = idle.getEffectiveEyeParams();
  assert(eyeParams.openness >= 0.99, `50ms 内眼睛开合度必须完全恢复至 100% (当前: ${eyeParams.openness})`);
});

runTest('2.7 外部交互事件重置与防误休眠机制', () => {
  const idle = new IdleLoop();
  idle.advanceTime(120000);
  assert.strictEqual(idle.getState(), 'bored');

  // 模拟用户触摸或语音输入重置
  idle.notifyActivity();
  assert.strictEqual(idle.getIdleTime(), 0, '外部活动通知后 idleTime 应清零');
  assert.strictEqual(idle.getState(), 'awake', '外部活动通知后状态必须复原为 awake');

  // 测试睡眠中通过 notifyActivity 自动唤醒
  idle.advanceTime(300000);
  assert.strictEqual(idle.getState(), 'sleeping');
  idle.notifyActivity();
  assert.strictEqual(idle.getState(), 'awake', '睡眠中收到活动通知应自动唤醒');
  assert.strictEqual(idle.getIdleTime(), 0);
});

runTest('2.8 动作形变融合、状态机事件分发与 off() 监听解除覆盖', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const idle = new IdleLoop({ engine, emotionEngine });

  let eventCallCount = 0;
  const handler = () => { eventCallCount++; };

  idle.on('customTest', handler);
  idle.emit('customTest');
  assert.strictEqual(eventCallCount, 1, '监听器应收到事件');

  idle.off('customTest', handler);
  idle.emit('customTest');
  assert.strictEqual(eventCallCount, 1, 'off 之后监听器不应再次触发');

  // 手动触发 stretch 动作并检验 getEffectiveEyeParams
  idle._startAction('stretch');
  const stretchParams = idle.getEffectiveEyeParams('left');
  assert(stretchParams.scaleY > 1.0, `stretch 动作生效时 scaleY 应拉长 (实际: ${stretchParams.scaleY})`);

  // 手动触发 sigh 动作并检验 getEffectiveEyeParams
  idle._startAction('sigh');
  const sighParams = idle.getEffectiveEyeParams('left');
  assert(sighParams.offsetY > 0, `sigh 动作生效时 offsetY 应下沉 (实际: ${sighParams.offsetY})`);

  // 手动触发 yawn 动作并模拟时间推进
  idle._startAction('yawn');
  const yawnParams1 = idle.getEffectiveEyeParams('left');
  assert(yawnParams1.openness < 0.5, `yawn 初始眯眼阶段 openness 应较小 (实际: ${yawnParams1.openness})`);

  // 步进到打哈欠大张眼阶段
  idle.update(1000);
  const yawnParams2 = idle.getEffectiveEyeParams('left');
  assert(yawnParams2.openness > 1.0, `yawn 张嘴大开阶段 openness 应 > 1.0 (实际: ${yawnParams2.openness})`);

  // 步进到打哈欠结束复原
  idle.update(1600);
  const yawnParams3 = idle.getEffectiveEyeParams('left');
  assert.strictEqual(yawnParams3.openness, 1.0, 'yawn 结束后开合度应完全复原');
});

// -----------------------------------------------------------------------------
// 测试套件 3: 运行性能与内存安全
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 3: 运算性能与内存安全性指标]');

runTest('3.1 单帧计算耗时指标 (< 5ms)', () => {
  const ps = new ParticleSystem();
  const idle = new IdleLoop({ particleSystem: ps });

  // 推进到睡眠生成状态
  idle.advanceTime(300000);

  const start = performance.now();
  const frames = 1000;
  for (let i = 0; i < frames; i++) {
    idle.update(16);
  }
  const elapsed = performance.now() - start;
  const avgFrameTime = elapsed / frames;

  console.log(`     -> 1000 帧更新总耗时: ${elapsed.toFixed(2)}ms, 平均单帧: ${avgFrameTime.toFixed(4)}ms`);
  assert(avgFrameTime < 5.0, `单帧状态更新耗时必须 < 5ms (实际: ${avgFrameTime.toFixed(4)}ms)`);
});

runTest('3.2 长时间闲置高频生成下粒子数稳定在 maxParticles 上限内，无内存泄漏', () => {
  const ps = new ParticleSystem({ maxParticles: 8, spawnInterval: 200 });
  const idle = new IdleLoop({ particleSystem: ps });
  idle.advanceTime(300000);

  // 模拟运行 600 秒 (10分钟) 睡眠时间
  for (let i = 0; i < 6000; i++) {
    idle.update(100);
  }

  const pCount = ps.getParticles().length;
  assert(pCount <= 8, `粒子数不应超过 maxParticles 限制 (当前: ${pCount}, 上限: 8)`);
});

console.log('\n==================================================================');
console.log(`  🎉 单测全部执行完毕: 通过 ${passedTests} / 总计 ${totalTests}`);
console.log('==================================================================\n');
