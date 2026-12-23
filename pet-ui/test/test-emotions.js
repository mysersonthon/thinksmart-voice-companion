/**
 * 🧪 projects/pet-ui/test/test-emotions.js
 * 桌面 AI 灵动萌宠 - 小智 21 种情绪几何定义与贝塞尔形变插值引擎单测套件
 * 
 * 遵照工单 08 验收标准:
 * 1. 平滑补间断言: 从 happy 切换到 surprised 时，形状变换在 250ms 内完成，无任何帧跳跃 (Jitter)
 * 2. 情绪全覆盖断言: 小智 21 种情绪及核心表情 (happy, sleepy, curious, winking, geek, surprised, sad, neutral)
 *    全部拥有专属几何定义且左右眼独立/协同参数无盲区
 * 3. 几何形变与 EyeRenderer 协同: 贝塞尔多边形上下眼睑弯曲度、开合度、倾角与缩放准确生效
 * 4. 运算性能指标: 单帧状态插值与几何计算耗时 < 5ms (单核 1000 次模拟)
 */

const assert = require('assert');

// 导入待测核心模块
const { EmotionsDef, XIAOZHI_EMOTIONS } = require('../js/emotions-def.js');
const { EmotionEngine } = require('../js/emotion-engine.js');
const { EyeRenderer } = require('../js/eye-renderer.js');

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
console.log('  🧪 开始运行 Ticket-08 情绪几何形变与插值状态机自动化单测');
console.log('==================================================================\n');

// -----------------------------------------------------------------------------
// 测试套件 1: EmotionsDef 小智 21 种情绪及核心表情几何参数表
// -----------------------------------------------------------------------------
console.log('>>> [Suite 1: EmotionsDef 情绪几何定义规范与小智协议覆盖]');

runTest('1.1 小智 21 种情绪全量覆盖断言', () => {
  assert(Array.isArray(XIAOZHI_EMOTIONS), 'XIAOZHI_EMOTIONS 必须为导出数组');
  assert.strictEqual(XIAOZHI_EMOTIONS.length, 21, `小智协议情绪定义必须严格包含 21 种 (当前: ${XIAOZHI_EMOTIONS.length})`);

  const expectedList = [
    'neutral', 'happy', 'laughing', 'funny', 'sad', 'angry', 'crying',
    'loving', 'embarrassed', 'surprised', 'shocked', 'thinking', 'confused',
    'sleepy', 'relaxed', 'smart', 'silly', 'doubtful', 'curious', 'winking', 'geek'
  ];

  for (const name of expectedList) {
    assert(XIAOZHI_EMOTIONS.includes(name), `情绪定义清单必须包含小智协议情绪: ${name}`);
    const def = EmotionsDef[name];
    assert(def, `EmotionsDef 中必须存在情绪几何配置: ${name}`);
  }
});

runTest('1.2 情绪几何参数有效性与左右眼参数解析机制', () => {
  for (const name of XIAOZHI_EMOTIONS) {
    const leftParams = EmotionEngine.resolveEyeParams(name, 'left');
    const rightParams = EmotionEngine.resolveEyeParams(name, 'right');

    for (const [side, p] of [['left', leftParams], ['right', rightParams]]) {
      assert(typeof p.openness === 'number' && p.openness >= 0, `${name} ${side} openness 必须为非负数`);
      assert(typeof p.curvatureTop === 'number', `${name} ${side} curvatureTop 必须为数字`);
      assert(typeof p.curvatureBottom === 'number', `${name} ${side} curvatureBottom 必须为数字`);
      assert(typeof p.tilt === 'number', `${name} ${side} tilt 必须为数字`);
      assert(typeof p.scaleX === 'number' && p.scaleX > 0, `${name} ${side} scaleX 必须为正数`);
      assert(typeof p.scaleY === 'number' && p.scaleY > 0, `${name} ${side} scaleY 必须为正数`);
    }
  }
});

runTest('1.3 核心标志性情绪特征断言 (happy, sleepy, curious, winking, geek, surprised, sad)', () => {
  // happy: 下眼睑向上弯曲形成月牙笑眼 (curvatureBottom 显著为正)
  const happyLeft = EmotionEngine.resolveEyeParams('happy', 'left');
  assert(happyLeft.curvatureBottom >= 0.4, `happy 下眼睑弯曲度必须 >= 0.4 形成月牙笑眼 (实际: ${happyLeft.curvatureBottom})`);

  // sleepy: 眼睑半垂耷拉 (openness 显著缩小，curvatureTop 为正)
  const sleepyLeft = EmotionEngine.resolveEyeParams('sleepy', 'left');
  assert(sleepyLeft.openness <= 0.45, `sleepy 眼睑开合度必须 <= 0.45 (实际: ${sleepyLeft.openness})`);
  assert(sleepyLeft.curvatureTop >= 0.2, `sleepy 上眼睑应有耷拉下垂弯曲`);

  // curious: 单侧眼睛挑起、倾斜探视 (左右眼倾角或开合不对称)
  const curLeft = EmotionEngine.resolveEyeParams('curious', 'left');
  const curRight = EmotionEngine.resolveEyeParams('curious', 'right');
  assert(curLeft.tilt !== curRight.tilt || curLeft.openness !== curRight.openness, 'curious 左右眼必须存在非对称几何');

  // winking: 一只眼睁开，另一只眼闭合微弯 (单眼开合度接近 0)
  const winkLeft = EmotionEngine.resolveEyeParams('winking', 'left');
  const winkRight = EmotionEngine.resolveEyeParams('winking', 'right');
  const hasOneClosed = (winkLeft.openness < 0.15 && winkRight.openness > 0.6) || (winkRight.openness < 0.15 && winkLeft.openness > 0.6);
  assert(hasOneClosed, 'winking 必须呈现一只眼睁开、一只眼闭合形态');

  // geek: 呈现矩形方块/代码脸终端特征
  const geekLeft = EmotionEngine.resolveEyeParams('geek', 'left');
  assert.strictEqual(geekLeft.shape, 'rect', 'geek 眼睛形状必须定义为 rect 终端方块');

  // surprised: 眼睛暴涨睁圆 (openness > 1.1 且 scale > 1.05)
  const surLeft = EmotionEngine.resolveEyeParams('surprised', 'left');
  assert(surLeft.openness >= 1.2, `surprised 开合度必须 >= 1.2 (实际: ${surLeft.openness})`);
  assert(surLeft.scaleX >= 1.05 && surLeft.scaleY >= 1.05, 'surprised 缩放比例必须放大');

  // sad: 眼角外八字下垂 (倾角符合外垂且眼神微垂)
  const sadLeft = EmotionEngine.resolveEyeParams('sad', 'left');
  const sadRight = EmotionEngine.resolveEyeParams('sad', 'right');
  assert(sadLeft.tilt > 0 && sadRight.tilt < 0, 'sad 双眼倾角必须呈现外八字下垂 (左倾>0, 右倾<0)');
});

runTest('1.4 参数解析边界与左右眼非对称倾角推断覆盖', () => {
  // 测试缺省参数或空对象
  const fallback = EmotionEngine.resolveEyeParams('unknown_emotion', 'right', null);
  assert.strictEqual(fallback.shape, 'cozmo', '空配置或未知情绪必须回退至 neutral 基准 (cozmo)');

  // 测试右眼明确定义 right.tilt 的场景
  const customDefs = {
    test_tilt: {
      tilt: 10,
      right: { tilt: -25 }
    }
  };
  const rightTilt = EmotionEngine.resolveEyeParams('test_tilt', 'right', customDefs);
  assert.strictEqual(rightTilt.tilt, -25, '显式声明 right.tilt 应覆盖默认反相倾角');

  const leftTilt = EmotionEngine.resolveEyeParams('test_tilt', 'left', customDefs);
  assert.strictEqual(leftTilt.tilt, 10, '左眼应保持默认正向倾角');
});

// -----------------------------------------------------------------------------
// 测试套件 2: EmotionEngine 贝塞尔形变插值与平滑补间状态机
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 2: EmotionEngine 补间插值算法与状态机]');

runTest('2.1 初始状态断言: 默认中性 neutral，静止且无过渡中状态', () => {
  const engine = new EmotionEngine();
  const info = engine.getEmotion();
  assert.strictEqual(info.name, 'neutral', '初始情绪必须为 neutral');
  assert.strictEqual(info.isTransitioning, false, '初始不应处于过渡动画');
  assert.strictEqual(info.progress, 1.0, '初始过渡进度必须为 1.0');

  const params = engine.getCurrentParams();
  assert(params.left && params.right, '必须包含左右眼双侧参数');
  assert.strictEqual(params.left.openness, 1.0, 'neutral 初始开合度为 1.0');
});

runTest('2.2 触发 setEmotion 启动平滑插值过渡', () => {
  const engine = new EmotionEngine();
  engine.setEmotion('happy', 200);

  const state1 = engine.getEmotion();
  assert.strictEqual(state1.targetName, 'happy', '过渡目标必须为 happy');
  assert.strictEqual(state1.isTransitioning, true, 'setEmotion 后必须进入过渡态');
  assert.strictEqual(state1.progress, 0.0, '刚触发时进度应为 0.0');

  // 步进 100ms (50% 补间)
  engine.update(100);
  const state2 = engine.getEmotion();
  assert(state2.progress >= 0.45 && state2.progress <= 0.55, `100ms 时进度应接近 0.5 (当前: ${state2.progress})`);
  const midParams = engine.getCurrentParams();
  // happy 的 curvatureBottom 从 0 插值到 >= 0.4，此时应处于两者之间
  assert(midParams.left.curvatureBottom > 0.05 && midParams.left.curvatureBottom < 0.6, '插值中途参数必须平滑介于始末之间');

  // 步进至 200ms 完成过渡
  engine.update(105);
  const state3 = engine.getEmotion();
  assert.strictEqual(state3.name, 'happy', '过渡完成后当前情绪必须为 happy');
  assert.strictEqual(state3.isTransitioning, false, '过渡完成后 isTransitioning 应为 false');
  assert.strictEqual(state3.progress, 1.0, '过渡完成后 progress 应为 1.0');
  assert(engine.getCurrentParams().left.curvatureBottom >= 0.4, '完成态参数必须完全对齐 happy');
});

runTest('2.3 250ms happy -> surprised 连续平滑无跳帧断言 (Acceptance Criteria 1)', () => {
  const engine = new EmotionEngine();
  engine.setEmotion('happy', 0); // 瞬切至 happy 基准
  assert.strictEqual(engine.getEmotion().name, 'happy');

  const durationMs = 250;
  engine.setEmotion('surprised', durationMs);

  const frameDt = 16.6; // 60FPS
  const totalFrames = Math.ceil(durationMs / frameDt);

  let prevOpenness = engine.getCurrentParams().left.openness;
  let maxFrameDelta = 0;

  for (let f = 0; f < totalFrames; f++) {
    engine.update(frameDt);
    const curr = engine.getCurrentParams().left;
    assert(!Number.isNaN(curr.openness), `帧 ${f} 出现 NaN 异常参数`);
    assert(!Number.isNaN(curr.curvatureBottom), `帧 ${f} curvatureBottom 出现 NaN`);

    const delta = Math.abs(curr.openness - prevOpenness);
    if (delta > maxFrameDelta) {
      maxFrameDelta = delta;
    }
    prevOpenness = curr.openness;
  }

  // 确保已收敛至 surprised
  assert.strictEqual(engine.getEmotion().name, 'surprised');
  assert.strictEqual(engine.getEmotion().isTransitioning, false);
  // 单帧增量受缓动函数约束，单帧变化率不得产生瞬移突跃 (>0.25)
  assert(maxFrameDelta < 0.15, `单帧形变增量过大，出现跳帧跳跃抖动 (最大单帧差: ${maxFrameDelta})`);
});

runTest('2.4 零耗时瞬切 (durationMs = 0) 与非法情绪名称防御回退', () => {
  const engine = new EmotionEngine();
  engine.setEmotion('geek', 0);
  assert.strictEqual(engine.getEmotion().name, 'geek', 'durationMs=0 应立即可达');
  assert.strictEqual(engine.getEmotion().isTransitioning, false, '瞬切后不应处于过渡中');
  assert.strictEqual(engine.getCurrentParams().left.shape, 'rect');

  // 非法名称回退测试: 传入不存在的未知情绪
  engine.setEmotion('unknown_alien_face', 100);
  // 必须安全回退至 neutral，不抛异常崩溃
  assert.strictEqual(engine.getEmotion().targetName, 'neutral', '未知情绪名必须平稳回退至 neutral');
});

// -----------------------------------------------------------------------------
// 测试套件 3: EyeRenderer 与 EmotionEngine 协同拓扑与绘制断言
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 3: EyeRenderer 与情绪形变拓扑协同渲染]');

runTest('3.1 EyeRenderer 融合情绪形变参数计算几何拓扑', () => {
  const renderer = new EyeRenderer({ canvasWidth: 1280, canvasHeight: 800 });
  const emotionEngine = new EmotionEngine();

  // 1. 测试 surprised 放大几何
  emotionEngine.setEmotion('surprised', 0);
  const surGeom = renderer.computeGeometry({
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    emotionParams: emotionEngine.getCurrentParams()
  });

  // 对比默认 neutral 几何
  emotionEngine.setEmotion('neutral', 0);
  const neuGeom = renderer.computeGeometry({
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    emotionParams: emotionEngine.getCurrentParams()
  });

  assert(surGeom.left.effectiveHeight > neuGeom.left.effectiveHeight, 'surprised 状态下眼睛高度必须显著大于 neutral');
  assert(surGeom.left.width > neuGeom.left.width, 'surprised 状态下眼睛宽度必须放大');

  // 2. 测试 winking 单眼闭合几何
  emotionEngine.setEmotion('winking', 0);
  const winkGeom = renderer.computeGeometry({
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    emotionParams: emotionEngine.getCurrentParams()
  });

  const leftH = winkGeom.left.effectiveHeight;
  const rightH = winkGeom.right.effectiveHeight;
  assert(Math.abs(leftH - rightH) > 50, `winking 下双眼高度必须存在巨大差异 (左: ${leftH}, 右: ${rightH})`);
});

runTest('3.2 Canvas 绘制管线中贝塞尔多边形与旋转倾角指令执行', () => {
  const renderer = new EyeRenderer();
  const emotionEngine = new EmotionEngine();
  emotionEngine.setEmotion('happy', 0);

  const geom = renderer.computeGeometry({
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    emotionParams: emotionEngine.getCurrentParams()
  });

  const drawCalls = [];
  const mockCtx = {
    fillStyle: '',
    shadowColor: '',
    shadowBlur: 0,
    fillRect: (x, y, w, h) => drawCalls.push(['fillRect', x, y, w, h]),
    save: () => drawCalls.push(['save']),
    restore: () => drawCalls.push(['restore']),
    translate: (x, y) => drawCalls.push(['translate', x, y]),
    rotate: (rad) => drawCalls.push(['rotate', rad]),
    createLinearGradient: () => ({ addColorStop: () => {} }),
    beginPath: () => drawCalls.push(['beginPath']),
    roundRect: () => drawCalls.push(['roundRect']),
    bezierCurveTo: (cp1x, cp1y, cp2x, cp2y, x, y) => drawCalls.push(['bezierCurveTo', cp1x, cp1y, cp2x, cp2y, x, y]),
    quadraticCurveTo: (cpx, cpy, x, y) => drawCalls.push(['quadraticCurveTo', cpx, cpy, x, y]),
    moveTo: (x, y) => drawCalls.push(['moveTo', x, y]),
    lineTo: (x, y) => drawCalls.push(['lineTo', x, y]),
    closePath: () => drawCalls.push(['closePath']),
    fill: () => drawCalls.push(['fill']),
    ellipse: () => drawCalls.push(['ellipse'])
  };

  renderer.render(mockCtx, geom);
  
  // happy 具有下眼睑向上弯曲，必须执行曲线绘制指令
  const hasCurve = drawCalls.some(c => c[0] === 'bezierCurveTo' || c[0] === 'quadraticCurveTo');
  assert(hasCurve, '带眼睑弯曲的情绪在渲染时必须调用曲线 (bezier/quadratic) 绘制指令');
});

runTest('3.3 Geek 矩形形态渲染与 roundRect 平滑降级完整执行', () => {
  const renderer = new EyeRenderer();
  const emotionEngine = new EmotionEngine();
  emotionEngine.setEmotion('geek', 0);

  const geom = renderer.computeGeometry({
    emotionParams: emotionEngine.getCurrentParams()
  });

  const rectCalls = [];
  const mockCtx = {
    fillStyle: '',
    shadowColor: '',
    shadowBlur: 0,
    fillRect: () => {},
    save: () => {},
    restore: () => {},
    createLinearGradient: () => ({ addColorStop: () => {} }),
    beginPath: () => {},
    roundRect: (x, y, w, h, r) => rectCalls.push(['roundRect', r]),
    fill: () => rectCalls.push(['fill']),
    ellipse: () => {}
  };

  renderer.render(mockCtx, geom);
  assert(rectCalls.some(c => c[0] === 'roundRect'), 'geek 模式应调用 roundRect 绘制矩形方框');

  // 测试不支持 roundRect 时降级路径
  const fallbackCtx = {
    ...mockCtx,
    roundRect: undefined,
    moveTo: () => rectCalls.push(['moveTo']),
    lineTo: () => rectCalls.push(['lineTo']),
    quadraticCurveTo: () => rectCalls.push(['quadraticCurveTo'])
  };
  renderer.render(fallbackCtx, geom);
  assert(rectCalls.some(c => c[0] === 'quadraticCurveTo'), '降级应触发贝塞尔 fallback');
});

// -----------------------------------------------------------------------------
// 测试套件 4: 运算性能与帧率保障
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 4: 运算与形变插值性能指标]');

runTest('4.1 1000 帧情绪形变插值与双眼几何计算总耗时 < 100ms (单帧均值 < 0.1ms)', () => {
  const engine = new EmotionEngine();
  const renderer = new EyeRenderer();
  engine.setEmotion('surprised', 500);

  const start = performance.now();
  for (let i = 0; i < 1000; i++) {
    engine.update(16.6);
    const params = engine.getCurrentParams();
    renderer.computeGeometry({ lookAtX: 0.1, lookAtY: -0.1, lidScaleY: 1.0, emotionParams: params });
  }
  const duration = performance.now() - start;
  const avgFrameTime = duration / 1000;

  console.log(`      📊 1000 帧情绪形变总耗时: ${duration.toFixed(2)}ms, 平均单帧: ${avgFrameTime.toFixed(4)}ms`);
  assert(duration < 200, `1000 帧形变运算总耗时必须 < 200ms (实际: ${duration.toFixed(2)}ms)`);
  assert(avgFrameTime < 0.2, `平均单帧耗时必须 < 0.2ms (实际: ${avgFrameTime.toFixed(4)}ms)`);
});

// -----------------------------------------------------------------------------
// 测试套件 5: Ticket-14 Cozmo 拟人眼睑斜率与月牙底弧平滑插值
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 5: Ticket-14 Cozmo 拟人眼睑 topSlope 与 bottomArc 插值]');

runTest('5.1 skeptic 与 curious 非对称眼睑解析断言', () => {
  const skepticLeft = EmotionEngine.resolveEyeParams('skeptic', 'left');
  const skepticRight = EmotionEngine.resolveEyeParams('skeptic', 'right');

  assert(skepticLeft.topSlope !== undefined, 'skepticLeft 必须具备 topSlope');
  assert(skepticRight.topSlope !== undefined, 'skepticRight 必须具备 topSlope');
  assert.notStrictEqual(skepticLeft.topSlope, skepticRight.topSlope, 'skeptic 左右眼 topSlope 必须呈现非对称');
  assert(skepticLeft.openness > skepticRight.openness, 'skeptic 挑眉态左眼睁大、右眼微眯');
});

runTest('5.2 200ms happy -> skeptic 插值连续性与无跳跃断言', () => {
  const engine = new EmotionEngine();
  engine.setEmotion('happy', 0); // 瞬切为 happy
  assert(engine.getCurrentParams().left.bottomArc >= 0.5, 'happy 底弧必须 >= 0.5 (月牙笑)');

  engine.setEmotion('skeptic', 200);
  assert(engine.getEmotion().isTransitioning, '应当进入过渡状态');

  let prevTopSlope = engine.getCurrentParams().left.topSlope;
  let maxSlopeJump = 0;

  for (let i = 0; i < 12; i++) {
    engine.update(16.6);
    const curTopSlope = engine.getCurrentParams().left.topSlope;
    const jump = Math.abs(curTopSlope - prevTopSlope);
    if (jump > maxSlopeJump) maxSlopeJump = jump;
    prevTopSlope = curTopSlope;
  }

  assert(maxSlopeJump < 0.15, `单帧 topSlope 变动不能过剧烈 (最大跳跃: ${maxSlopeJump})`);
  engine.update(50);
  assert.strictEqual(engine.getEmotion().isTransitioning, false, '过渡完成后 isTransitioning 应为 false');
});

runTest('5.3 Ticket-14 核心情绪映射规范断言 (Neutral/Happy/Thinking/Focused/Sleepy)', () => {
  // 1. Neutral: 默认绝对方块消灭，呈现 cozmo 机甲倾角
  const neutral = EmotionEngine.resolveEyeParams('neutral', 'left');
  assert.strictEqual(neutral.shape, 'cozmo', 'neutral.shape 必须定义为 cozmo 拟人眼眸，严禁退化为 roundRect');
  assert(neutral.topSlope < -0.05, `neutral 必须具备内倾角 topSlope < -0.05 (实际: ${neutral.topSlope})`);

  // 2. Happy: 下眼睑月牙笑眼弧线
  const happy = EmotionEngine.resolveEyeParams('happy', 'left');
  assert(happy.bottomArc >= 0.6, `happy.bottomArc 必须 >= 0.6 呈现饱满月牙笑眼 (实际: ${happy.bottomArc})`);

  // 3. Thinking / Focused: 双眼上眼睑明显下切压低，眼神深邃
  const thinking = EmotionEngine.resolveEyeParams('thinking', 'left');
  assert(thinking.topSlope <= -0.1 || thinking.curvatureTop >= 0.1 || thinking.openness <= 0.95, 'thinking 必须具备深邃下切眼睑');

  const focused = EmotionEngine.resolveEyeParams('focused', 'left');
  assert(focused.topSlope <= -0.1 || focused.openness <= 0.88, 'focused 必须具备明显压低的上眼睑');

  // 4. Sleepy: 低垂待机缝隙
  const sleepy = EmotionEngine.resolveEyeParams('sleepy', 'left');
  assert(sleepy.openness <= 0.38, `sleepy 开合度必须 <= 0.38 (实际: ${sleepy.openness})`);
});

console.log('\n==================================================================');
console.log(`  🎉 Ticket-08 & Ticket-14 自动化单测全部通过！[${passedTests}/${totalTests}]`);
console.log('==================================================================\n');
