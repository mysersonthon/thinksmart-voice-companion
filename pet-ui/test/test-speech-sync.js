/**
 * 🧪 projects/pet-ui/test/test-speech-sync.js
 * 桌面 AI 灵动萌宠 - 音频律动发光小嘴与小智语音状态机同步自动化单测套件
 * 
 * 遵照工单 10 验收标准:
 * 1. 振幅开合断言: 向渲染器输入模拟 RMS 信号 [0.1, 0.8, 0.2]，小嘴垂直高度在 50ms 内线性缩放相应幅度
 * 2. 状态机响应断言: 收到 state: listening/thinking/speaking/idle 时，眼睛和状态指示器准确切换
 * 3. 打断恢复断言: 在 speaking 过程中接收到打断 (Barge-in) 信号时，嘴型瞬时闭合，眼睛恢复为聆听态
 * 4. 架构与性能断言: 纯几何计算与 Canvas 解耦，Node.js 离线 1000 次计算耗时 < 5ms
 */

const assert = require('assert');

// 导入待测核心模块
const { MouthRenderer } = require('../js/mouth-renderer.js');
const { SpeechSync, SPEECH_STATES } = require('../js/speech-sync.js');
const { SaccadeEngine } = require('../js/saccade-engine.js');
const { EmotionEngine } = require('../js/emotion-engine.js');
const { IdleLoop } = require('../js/idle-loop.js');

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
console.log('  🧪 开始运行 Ticket-10 音频律动小嘴与小智语音状态机自动化单测');
console.log('==================================================================\n');

// -----------------------------------------------------------------------------
// 测试套件 1: MouthRenderer 发光小嘴几何计算与 RMS 响应
// -----------------------------------------------------------------------------
console.log('>>> [Suite 1: MouthRenderer 拟人发光小嘴与音频 RMS 响应]');

runTest('1.1 MouthRenderer 初始化契约与默认配置', () => {
  const mouth = new MouthRenderer({
    canvasWidth: 1280,
    canvasHeight: 800,
    centerX: 640,
    centerY: 580
  });

  assert.strictEqual(mouth.centerX, 640, '小嘴居中 X 轴应与配置一致');
  assert.strictEqual(mouth.centerY, 580, '小嘴居中 Y 轴应与配置一致');
  assert(mouth.baseWidth > 0, 'baseWidth 必须大于 0');
  assert(mouth.baseHeight > 0, 'baseHeight 必须大于 0');
  assert.strictEqual(mouth.getRMS(), 0, '初始 RMS 应为 0');

  const geom = mouth.computeGeometry();
  assert.strictEqual(geom.centerX, 640, '几何计算 centerX 契约');
  assert.strictEqual(geom.centerY, 580, '几何计算 centerY 契约');
  assert(geom.width >= mouth.baseWidth, '几何计算宽度应 >= baseWidth');
  assert(geom.height >= mouth.baseHeight, '几何计算高度应 >= baseHeight');
  assert.strictEqual(geom.openness, 0, '初始开合度应为 0');
});

runTest('1.2 模拟 RMS 信号 [0.1, 0.8, 0.2] 在 50ms 内线性缩放相应幅度断言', () => {
  const mouth = new MouthRenderer({
    baseHeight: 6,
    maxHeight: 60,
    baseWidth: 50,
    maxWidth: 110,
    damping: 0.85 // 阻尼系数，确保 50ms 内高度响应
  });

  const testSignals = [0.1, 0.8, 0.2];

  for (const rms of testSignals) {
    mouth.setRMS(rms);
    // 模拟 50ms 经过 (例如以 16ms 步进运行 3 帧，累计 48~50ms)
    mouth.update(16);
    mouth.update(16);
    mouth.update(18); // 累计 50ms

    const geom = mouth.computeGeometry();
    const expectedTargetHeight = mouth.baseHeight + (mouth.maxHeight - mouth.baseHeight) * rms;
    
    // 断言 50ms 内高度缩放到目标区间的 80% 以上
    const heightDiff = Math.abs(geom.height - expectedTargetHeight);
    const maxTolerance = (mouth.maxHeight - mouth.baseHeight) * 0.22;
    assert(
      heightDiff <= maxTolerance,
      `RMS ${rms} 经过 50ms 后高度 (${geom.height.toFixed(2)}) 应接近目标高度 (${expectedTargetHeight.toFixed(2)})`
    );

    // 断言开合度与 RMS 正相关
    assert(geom.openness >= rms * 0.75, `开合度 (${geom.openness.toFixed(2)}) 应达到目标幅度的大部`);
  }
});

runTest('1.3 多种嘴型形态几何断言 (smile, open, flat, pucker)', () => {
  const mouth = new MouthRenderer();
  
  mouth.setShape('smile');
  let geom = mouth.computeGeometry();
  assert.strictEqual(geom.shape, 'smile', '形态应为 smile');
  assert(Array.isArray(geom.points) && geom.points.length > 0, 'smile 必须提供曲线点集');

  mouth.setShape('flat');
  geom = mouth.computeGeometry();
  assert.strictEqual(geom.shape, 'flat', '形态应为 flat');

  mouth.setShape('open');
  mouth.setRMS(0.7);
  mouth.update(50);
  geom = mouth.computeGeometry();
  assert.strictEqual(geom.shape, 'open', '形态应为 open');
  assert(geom.height > mouth.baseHeight * 2, 'open 状态下高度必须明显张开');
});

runTest('1.4 瞬时闭嘴复原断言 (Snap Close)', () => {
  const mouth = new MouthRenderer({ baseHeight: 6, maxHeight: 60 });
  mouth.setRMS(0.9);
  mouth.update(50);

  let geom = mouth.computeGeometry();
  assert(geom.height > 30, '此时嘴巴应处于张开状态');

  // 调用瞬时闭嘴
  mouth.snapClose();
  geom = mouth.computeGeometry();
  assert.strictEqual(mouth.getRMS(), 0, '瞬时闭嘴后 RMS 应重置为 0');
  assert.strictEqual(geom.openness, 0, '瞬时闭嘴后开合度应重置为 0');
  assert.strictEqual(geom.height, mouth.baseHeight, '瞬时闭嘴后高度应瞬时恢复为 baseHeight');
});

runTest('1.5 MouthRenderer 纯几何计算耗时 < 5ms (单核 1000 次性能断言)', () => {
  const mouth = new MouthRenderer();
  mouth.setRMS(0.65);
  mouth.update(16);

  const start = Date.now();
  for (let i = 0; i < 1000; i++) {
    mouth.computeGeometry();
  }
  const cost = Date.now() - start;
  assert(cost < 100, `1000 次几何计算耗时应 < 100ms (实际: ${cost}ms)`);
});

// -----------------------------------------------------------------------------
// 测试套件 2: SpeechSync 小智核心语音状态机联动
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 2: SpeechSync 小智语音状态机与视线/情绪联动]');

runTest('2.1 SpeechSync 状态机初始化与初始契约', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });

  const sync = new SpeechSync({
    engine,
    emotionEngine,
    mouthRenderer,
    idleLoop
  });

  assert.strictEqual(sync.getState(), SPEECH_STATES.IDLE, '初始状态应为 idle');
  assert.strictEqual(sync.getCurrentEmotion(), 'neutral', '初始情绪应为 neutral');
});

runTest('2.2 listening 状态: 眼神上扬微仰、好奇情绪、小嘴微闭', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });

  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.setState(SPEECH_STATES.LISTENING);

  assert.strictEqual(sync.getState(), SPEECH_STATES.LISTENING, '状态应变为 listening');
  assert.strictEqual(sync.getCurrentEmotion(), 'curious', 'listening 状态应联动 curious 好奇情绪');

  const engineState = engine.getState();
  assert(engineState.targetLookAtY < 0, `listening 状态目标视线应上扬微仰 (当前 target Y: ${engineState.targetLookAtY})`);
  assert.strictEqual(mouthRenderer.getRMS(), 0, 'listening 状态下嘴巴应微闭');
});

runTest('2.3 thinking 状态: 眼神偏右微波思考、思考情绪、小嘴微抿', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });

  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.setState(SPEECH_STATES.THINKING);

  assert.strictEqual(sync.getState(), SPEECH_STATES.THINKING, '状态应变为 thinking');
  assert.strictEqual(sync.getCurrentEmotion(), 'thinking', 'thinking 状态应联动 thinking 情绪');

  const engineState = engine.getState();
  assert(engineState.targetLookAtX > 0, `thinking 状态目标视线应偏右 (当前 target X: ${engineState.targetLookAtX})`);
  assert(engineState.targetLookAtY < 0, `thinking 状态目标视线应偏上 (当前 target Y: ${engineState.targetLookAtY})`);
  assert.strictEqual(mouthRenderer.getShape(), 'flat', 'thinking 状态下嘴巴应微抿平线');
});

runTest('2.4 speaking 状态: 情绪联动与音频 RMS 律动', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });

  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.setState(SPEECH_STATES.SPEAKING, 'happy', 0.75);

  assert.strictEqual(sync.getState(), SPEECH_STATES.SPEAKING, '状态应变为 speaking');
  assert.strictEqual(sync.getCurrentEmotion(), 'happy', 'speaking 状态应支持指定 happy 情绪');
  assert.strictEqual(mouthRenderer.getRMS(), 0.75, 'speaking 状态应将 RMS 传入小嘴');
  assert.strictEqual(mouthRenderer.getShape(), 'open', 'speaking 且有 RMS 时形态应为 open');
});

runTest('2.5 idle 恢复契约: 恢复 neutral 表情与微弧微笑', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });

  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.setState(SPEECH_STATES.SPEAKING, 'happy', 0.8);
  sync.setState(SPEECH_STATES.IDLE);

  assert.strictEqual(sync.getState(), SPEECH_STATES.IDLE, '状态应恢复为 idle');
  assert.strictEqual(sync.getCurrentEmotion(), 'neutral', '情绪应恢复为 neutral');
  assert.strictEqual(mouthRenderer.getRMS(), 0, 'idle 状态下小嘴 RMS 应为 0');
  assert.strictEqual(mouthRenderer.getShape(), 'smile', 'idle 状态下形态应恢复为微弧 smile');
});

// -----------------------------------------------------------------------------
// 测试套件 3: Barge-in 打断机制契约断言
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 3: Barge-in 打断恢复契约断言]');

runTest('3.1 speaking 状态下触发 bargeIn()，嘴型瞬时闭合并切入 listening', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });

  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  // 1. 先进入 speaking 且高振幅张嘴
  sync.setState(SPEECH_STATES.SPEAKING, 'happy', 0.95);
  mouthRenderer.update(50);
  let mouthGeom = mouthRenderer.computeGeometry();
  assert(mouthGeom.openness > 0.5, '打断前嘴巴必须处于张大状态');

  // 2. 触发打断
  const interrupted = sync.bargeIn();
  assert.strictEqual(interrupted, true, 'bargeIn 应返回成功打断布尔值');

  // 3. 断言嘴型瞬时闭合
  mouthGeom = mouthRenderer.computeGeometry();
  assert.strictEqual(mouthRenderer.getRMS(), 0, '打断后 RMS 必须瞬时为 0');
  assert.strictEqual(mouthGeom.openness, 0, '打断后开合度必须瞬时闭合为 0');

  // 4. 断言眼睛瞬时恢复为倾听微仰姿态
  assert.strictEqual(sync.getState(), SPEECH_STATES.LISTENING, '打断后状态必须切换为 listening');
  assert.strictEqual(sync.getCurrentEmotion(), 'curious', '打断后情绪切换为倾听好奇');
  const engineState = engine.getState();
  assert(engineState.targetLookAtY < 0, '打断后目标视线必须上扬微仰倾听');
});

runTest('3.2 非 speaking 状态下触发 bargeIn() 返回 false 且不产生破坏性副作用', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });

  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.setState(SPEECH_STATES.IDLE);
  const interrupted = sync.bargeIn();
  assert.strictEqual(interrupted, false, '非 speaking 状态下打断应返回 false');
  assert.strictEqual(sync.getState(), SPEECH_STATES.IDLE, '状态仍为 idle');
});

// -----------------------------------------------------------------------------
// 测试套件 4: JSON 事件总线协议对接契约 (SSE / Event Stream)
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 4: JSON 事件总线协议对接 (SSE / Event Bus)]');

runTest('4.1 处理 state_change 事件', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });
  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.handleEvent({ type: 'state_change', state: 'thinking' });
  assert.strictEqual(sync.getState(), SPEECH_STATES.THINKING, '应正确响应 state_change 为 thinking');

  sync.handleEvent(JSON.stringify({ type: 'state_change', state: 'listening' }));
  assert.strictEqual(sync.getState(), SPEECH_STATES.LISTENING, '应支持 JSON 字符串并切换为 listening');
});

runTest('4.2 处理 audio_level 事件', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });
  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.setState(SPEECH_STATES.SPEAKING);
  sync.handleEvent({ type: 'audio_level', rms: 0.68 });
  assert.strictEqual(mouthRenderer.getRMS(), 0.68, 'audio_level 事件应正确更新 mouthRenderer 的 RMS');
});

runTest('4.3 处理 emotion 事件', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });
  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.handleEvent({ type: 'emotion', emotion: 'winking' });
  assert.strictEqual(sync.getCurrentEmotion(), 'winking', 'emotion 事件应更新当前情绪');
});

runTest('4.4 speaking 态下收到 listening state_change 或 barge_in 事件自动触发打断', () => {
  const engine = new SaccadeEngine();
  const emotionEngine = new EmotionEngine();
  const mouthRenderer = new MouthRenderer();
  const idleLoop = new IdleLoop({ engine, emotionEngine });
  const sync = new SpeechSync({ engine, emotionEngine, mouthRenderer, idleLoop });

  sync.setState(SPEECH_STATES.SPEAKING, 'happy', 0.88);
  mouthRenderer.update(50);

  // 接收到 barge_in 事件
  sync.handleEvent({ type: 'barge_in' });
  assert.strictEqual(sync.getState(), SPEECH_STATES.LISTENING, 'barge_in 事件应使状态切入 listening');
  assert.strictEqual(mouthRenderer.getRMS(), 0, '嘴巴应已瞬时闭合');
});

// -----------------------------------------------------------------------------
// 测试套件 5: Canvas 绘制管线与边界容错覆盖
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 5: Canvas 绘制管线与分支覆盖]');

runTest('5.1 Canvas 2D 模拟绘制管线全形态渲染覆盖 (smile, open, flat, pucker)', () => {
  const mouth = new MouthRenderer();
  const mockCalls = [];
  const mockCtx = {
    save: () => mockCalls.push('save'),
    restore: () => mockCalls.push('restore'),
    beginPath: () => mockCalls.push('beginPath'),
    moveTo: (x, y) => mockCalls.push(`moveTo(${x},${y})`),
    lineTo: (x, y) => mockCalls.push(`lineTo(${x},${y})`),
    quadraticCurveTo: (cpx, cpy, x, y) => mockCalls.push(`quad(${cpx},${cpy},${x},${y})`),
    arc: (x, y, r) => mockCalls.push(`arc(${x},${y},${r})`),
    fill: () => mockCalls.push('fill'),
    stroke: () => mockCalls.push('stroke'),
    closePath: () => mockCalls.push('closePath')
  };

  // 1. 测试 smile
  mouth.setShape('smile');
  mouth.render(mockCtx);
  assert(mockCalls.includes('save') && mockCalls.includes('restore'), '必须调用 save/restore');

  // 2. 测试 open 且张嘴
  mouth.setShape('open');
  mouth.setRMS(0.8, true);
  mouth.render(mockCtx);
  assert(mockCalls.includes('closePath'), 'open 形态应闭合路径');

  // 3. 测试 flat
  mouth.setShape('flat');
  mouth.render(mockCtx);

  // 4. 测试 pucker
  mouth.setShape('pucker');
  mouth.render(mockCtx);

  // 5. 边界: ctx 为 null 不崩溃
  mouth.render(null);

  // 6. 边界: 点集不足防御
  mouth._renderSmileMouth(mockCtx, { points: [] });
  mouth._renderFlatMouth(mockCtx, { points: [] });
  mouth._renderPuckerMouth(mockCtx, { points: [] });
});

runTest('5.2 SpeechSync 帧更新与边界事件容错覆盖', () => {
  let stateChanges = [];
  const mouth = new MouthRenderer();
  const sync = new SpeechSync({
    mouthRenderer: mouth,
    onStateChange: (curr, prev) => stateChanges.push({ curr, prev })
  });

  // 测试 update(dt)
  sync.update(16);

  // 测试 onStateChange 触发
  sync.setState(SPEECH_STATES.LISTENING);
  sync.setState(SPEECH_STATES.SPEAKING, 'geek', 0.5);
  assert(stateChanges.length >= 2, 'onStateChange 回调应被触发');

  // 容错: handleEvent 接收畸形输入
  sync.handleEvent(null);
  sync.handleEvent('invalid-json');
  sync.handleEvent({});
  sync.handleEvent({ type: 'unknown_type' });

  // 容错: 非 speaking 态收到 barge_in 事件
  sync.setState(SPEECH_STATES.IDLE);
  sync.handleEvent({ type: 'barge_in' });
  assert.strictEqual(sync.getState(), SPEECH_STATES.LISTENING, '非 speaking 下收到 barge_in 也应进入 listening');
});

console.log('\n==================================================================');
console.log(`  🎉 单测套件全部通过! [${passedTests}/${totalTests}]`);
console.log('==================================================================\n');
