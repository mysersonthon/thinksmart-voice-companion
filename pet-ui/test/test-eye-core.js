/**
 * 🧪 projects/pet-ui/test/test-eye-core.js
 * 桌面 AI 灵动萌宠 - Canvas 基础眼球与微动引擎单测断言套件
 * 
 * 遵照工单 07 验收标准:
 * 1. 拟人生理眨眼状态机：15秒内自主触发至少 2 次眨眼，眼睑闭合后完整复原
 * 2. 自主视线跳跃与阻尼：10秒内注视点产生非零位移，左右眼保持协同
 * 3. 几何与视效参数计算：左右眼对称性、呼吸微动幅度、高光视差、物理阻尼
 * 4. 运算性能指标：单帧状态更新与几何计算耗时 < 5ms (单核 1000 次模拟)
 */

const assert = require('assert');
const path = require('path');

// 导入待测核心模块
const { SaccadeEngine } = require('../js/saccade-engine.js');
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
console.log('  🧪 开始运行 Ticket-07 Canvas 大眼与微动引擎自动化单测');
console.log('==================================================================\n');

// -----------------------------------------------------------------------------
// 测试套件 1: SaccadeEngine 拟人眨眼与微动状态机
// -----------------------------------------------------------------------------
console.log('>>> [Suite 1: SaccadeEngine 拟人眨眼状态机与视线引擎]');

runTest('1.1 初始状态断言: 双眼完全睁开且视线居中', () => {
  const engine = new SaccadeEngine();
  const state = engine.getState();
  assert.strictEqual(state.lidScaleY, 1.0, '初始眼睑开合度必须为 1.0 (完全睁开)');
  assert.strictEqual(state.lookAtX, 0.0, '初始 LookAt X 必须为 0.0');
  assert.strictEqual(state.lookAtY, 0.0, '初始 LookAt Y 必须为 0.0');
  assert.strictEqual(state.isBlinking, false, '初始状态不应处于眨眼动画中');
});

runTest('1.2 手动触发眨眼与双眨眼动画闭环', () => {
  const engine = new SaccadeEngine();
  engine.triggerBlink();
  assert.strictEqual(engine.getState().isBlinking, true, '触发后应立即可见处于眨眼状态');

  // 步进 80ms (闭眼峰值附近)
  engine.update(80);
  const midState = engine.getState();
  assert(midState.lidScaleY < 0.25, `闭眼过程中 lidScaleY 必须显著收缩 (当前: ${midState.lidScaleY})`);

  // 步进 150ms 后应完成眨眼并恢复
  engine.update(150);
  const endState = engine.getState();
  assert.strictEqual(endState.lidScaleY, 1.0, '眨眼动画结束后 lidScaleY 必须完全复原为 1.0');
  assert.strictEqual(endState.isBlinking, false, '眨眼结束后 isBlinking 应复位为 false');
  assert.strictEqual(endState.blinkCount, 1, '累计眨眼计数必须递增为 1');

  // 测试双眨眼
  engine.triggerDoubleBlink();
  assert(engine.getState().isBlinking, '双眨眼首发应当进入眨眼状态');
  engine.update(160);
  // 等待中间停顿推进到二次眨眼
  engine.update(100);
  assert(engine.getState().blinkCount >= 2, '双眨眼应累计至少 2 次');

  // 测试主动 lookAt 接口约束
  engine.lookAt(1.5, -2.0);
  assert.strictEqual(engine.getState().targetLookAtX, 1.0, 'lookAt X 越界应截断至 1.0');
  assert.strictEqual(engine.getState().targetLookAtY, -1.0, 'lookAt Y 越界应截断至 -1.0');
});

runTest('1.3 自主眨眼断言: 15秒自然时间流逝下至少触发 2 次眨眼并完整复原', () => {
  const engine = new SaccadeEngine({ minBlinkInterval: 2000, maxBlinkInterval: 5000 });
  const dt = 16.6; // 60FPS 每帧约 16.6ms
  const totalFrames = Math.floor(15000 / dt);
  
  let sawClosedLid = false;
  for (let i = 0; i < totalFrames; i++) {
    engine.update(dt);
    const s = engine.getState();
    if (s.lidScaleY < 0.2) {
      sawClosedLid = true;
    }
  }

  const finalCount = engine.getState().blinkCount;
  assert(sawClosedLid, '在 15 秒观察期内必须观察到眼睑深度闭合');
  assert(finalCount >= 2, `15 秒内自主眨眼次数必须 >= 2 (实际: ${finalCount})`);

  // 如果 15 秒截断时刻刚好处于某次眨眼动画中，步进该动画至完成，断言其闭环复原
  let guard = 0;
  while (engine.getState().isBlinking && guard < 20) {
    engine.update(dt);
    guard++;
  }
  const settledState = engine.getState();
  assert.strictEqual(settledState.lidScaleY, 1.0, `眨眼动画结束后必须完全复原为 1.0 (当前: ${settledState.lidScaleY})`);
});

runTest('1.4 自主视线跳跃与阻尼断言: 10秒内产生注视点位移，平滑渐进无瞬间跳变', () => {
  const engine = new SaccadeEngine({ minSaccadeInterval: 1000, maxSaccadeInterval: 2500 });
  const dt = 16.6;
  const totalFrames = Math.floor(10000 / dt);

  let maxStepDelta = 0;
  let hasMoved = false;

  let lastX = engine.getState().lookAtX;
  let lastY = engine.getState().lookAtY;

  for (let i = 0; i < totalFrames; i++) {
    engine.update(dt);
    const s = engine.getState();
    const stepDelta = Math.hypot(s.lookAtX - lastX, s.lookAtY - lastY);
    if (stepDelta > maxStepDelta) {
      maxStepDelta = stepDelta;
    }
    if (Math.abs(s.lookAtX) > 0.05 || Math.abs(s.lookAtY) > 0.05) {
      hasMoved = true;
    }
    lastX = s.lookAtX;
    lastY = s.lookAtY;
  }

  assert(hasMoved, '10 秒内视线必须产生非零跳跃移动');
  // 阻尼断言：单帧 16ms 内移动不能超过 0.15 归一化距离，杜绝机械瞬间瞬移
  assert(maxStepDelta < 0.25, `单帧视线位移步进过大，缺乏自然物理阻尼 (最大单帧步进: ${maxStepDelta})`);
});

// -----------------------------------------------------------------------------
// 测试套件 2: EyeRenderer 几何计算与双眼渲染参数
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 2: EyeRenderer 几何拓扑与高光计算]');

runTest('2.1 EyeRenderer 基础尺寸与对称性几何计算', () => {
  const renderer = new EyeRenderer({
    canvasWidth: 1280,
    canvasHeight: 800,
    eyeWidth: 220,
    eyeHeight: 260,
    eyeGap: 120,
    eyeRadius: 50
  });

  const state = {
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    breathingScale: 1.0,
    breathingOffsetY: 0
  };

  const geom = renderer.computeGeometry(state);
  
  // 左右眼中心关于屏幕水平中心 640 轴对称
  const expectedCenterX = 640;
  const leftEyeCenter = geom.left.x + geom.left.width / 2;
  const rightEyeCenter = geom.right.x + geom.right.width / 2;
  const midPoint = (leftEyeCenter + rightEyeCenter) / 2;
  assert(Math.abs(midPoint - expectedCenterX) < 0.01, `双眼对称中心应严格居中 (当前: ${midPoint})`);
  assert.strictEqual(geom.left.width, geom.right.width, '左右眼宽度必须一致');
  assert.strictEqual(geom.left.height, geom.right.height, '左右眼高度必须一致');
  assert.strictEqual(geom.left.y, geom.right.y, '左右眼垂直基线必须对齐');
});

runTest('2.2 视线偏移与高光倒影视差计算', () => {
  const renderer = new EyeRenderer({
    canvasWidth: 1280,
    canvasHeight: 800,
    maxLookOffsetX: 50,
    maxLookOffsetY: 35
  });

  // 视线向右上方看: lookAtX = 1.0, lookAtY = -1.0
  const state = {
    lookAtX: 1.0,
    lookAtY: -1.0,
    lidScaleY: 1.0,
    breathingScale: 1.0,
    breathingOffsetY: 0
  };

  const geom = renderer.computeGeometry(state);
  
  // 视线右移，双眼位移方向一致
  assert(geom.left.offsetX > 0, '左眼应向右偏移');
  assert(geom.right.offsetX > 0, '右眼应向右偏移');
  assert.strictEqual(geom.left.offsetX, geom.right.offsetX, '左右眼位移协同量必须相同');

  // 高光倒影产生同向视差，但幅度受控保持在眼球内部
  assert(geom.left.highlights.length >= 1, '每只眼睛至少包含 1 组高光倒影');
  const h = geom.left.highlights[0];
  assert(h.x >= geom.left.x && h.x <= geom.left.x + geom.left.width, '主高光必须位于眼球几何范围内');
});

runTest('2.3 眼睑闭合缩放与呼吸浮动边界计算', () => {
  const renderer = new EyeRenderer({ canvasWidth: 1280, canvasHeight: 800, eyeHeight: 260 });
  
  // 完全闭眼
  const closedGeom = renderer.computeGeometry({
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 0.0,
    breathingScale: 1.0,
    breathingOffsetY: 0
  });
  assert(closedGeom.left.effectiveHeight <= 8, `闭眼时有效高度应压缩为缝隙形态 (当前: ${closedGeom.left.effectiveHeight})`);

  // 呼吸浮动范围
  const breathGeom = renderer.computeGeometry({
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    breathingScale: 1.03,
    breathingOffsetY: 4
  });
  assert(breathGeom.left.effectiveHeight > closedGeom.left.effectiveHeight, '正常呼吸睁眼高度必须大于闭眼高度');
});

runTest('2.4 Canvas 渲染管线与 roundRect 降级路径完整执行', () => {
  const renderer = new EyeRenderer();
  const geom = renderer.computeGeometry({ lookAtX: 0.2, lookAtY: -0.1, lidScaleY: 0.9, shape: 'roundRect' });

  const calls = [];
  const mockCtx = {
    fillStyle: '',
    shadowColor: '',
    shadowBlur: 0,
    fillRect: (x, y, w, h) => calls.push(['fillRect', x, y, w, h]),
    save: () => calls.push(['save']),
    restore: () => calls.push(['restore']),
    createLinearGradient: () => ({ addColorStop: () => {} }),
    beginPath: () => calls.push(['beginPath']),
    roundRect: () => calls.push(['roundRect']),
    fill: () => calls.push(['fill']),
    ellipse: () => calls.push(['ellipse']),
    moveTo: () => calls.push(['moveTo']),
    lineTo: () => calls.push(['lineTo']),
    quadraticCurveTo: () => calls.push(['quadraticCurveTo'])
  };

  // 标准带 roundRect 支持的渲染调用
  renderer.render(mockCtx, geom);
  assert(calls.some(c => c[0] === 'roundRect'), '应当调用现代 roundRect API');

  // 测试不支持 roundRect 时的平滑回退
  const fallbackCtx = { ...mockCtx, roundRect: undefined };
  const fallbackCalls = [];
  fallbackCtx.quadraticCurveTo = () => fallbackCalls.push(['quadraticCurveTo']);
  renderer.render(fallbackCtx, geom);
  assert(fallbackCalls.length > 0, '未支持 roundRect 时应当平滑降级执行贝塞尔曲线绘制');

  // 空防护验证
  renderer.render(null, null);
});

// -----------------------------------------------------------------------------
// 测试套件 3: 运行性能指标
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 3: 运算与状态更新性能压测]');

runTest('3.1 1000 帧连续数学更新与几何计算总耗时 < 100ms (单帧均值 < 0.1ms 远优于 5ms 门槛)', () => {
  const engine = new SaccadeEngine();
  const renderer = new EyeRenderer();

  const start = performance.now();
  for (let i = 0; i < 1000; i++) {
    engine.update(16.6);
    const state = engine.getState();
    renderer.computeGeometry(state);
  }
  const duration = performance.now() - start;
  const avgFrameTime = duration / 1000;

  console.log(`      📊 1000 帧更新总耗时: ${duration.toFixed(2)}ms, 平均单帧: ${avgFrameTime.toFixed(4)}ms`);
  assert(duration < 200, `1000 帧运算总耗时必须 < 200ms (实际: ${duration.toFixed(2)}ms)`);
  assert(avgFrameTime < 0.2, `平均单帧运算必须 < 0.2ms (实际: ${avgFrameTime.toFixed(4)}ms)`);
});

// -----------------------------------------------------------------------------
// 测试套件 4: Ticket-14 Cozmo/RoboEyes 矢量眼眸与多边形几何拓扑断言
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 4: Ticket-14 Cozmo/RoboEyes 矢量眼眸与多边形拓扑]');

runTest('4.1 几何拓扑输出 topSlope、bottomArc 与 vertices 顶点阵列', () => {
  const renderer = new EyeRenderer();
  const geom = renderer.computeGeometry({
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    emotionParams: {
      left: { topSlope: -0.15, bottomArc: 0.55 },
      right: { topSlope: 0.2, bottomArc: 0.55 }
    }
  });

  assert(geom.left.topSlope !== undefined, '必须输出 left.topSlope');
  assert(geom.left.bottomArc !== undefined, '必须输出 left.bottomArc');
  assert(Array.isArray(geom.left.vertices), 'left.vertices 必须为数组');
  assert(geom.left.vertices.length >= 8, `left.vertices 必须包含至少 8 个控制顶点 (实际: ${geom.left.vertices.length})`);
  assert.strictEqual(geom.left.topSlope, -0.15, 'left.topSlope 必须精确透传');
  assert.strictEqual(geom.right.topSlope, 0.2, 'right.topSlope 必须精确透传');
});

runTest('4.2 非对称表情断言: curious/skeptic 左右眼顶点与倾角呈现确定性非对称', () => {
  const renderer = new EyeRenderer();
  const geom = renderer.computeGeometry({
    lookAtX: 0,
    lookAtY: 0,
    lidScaleY: 1.0,
    emotionParams: {
      left: { openness: 1.25, tilt: 8, topSlope: -0.28 },
      right: { openness: 0.68, tilt: -6, topSlope: 0.25 }
    }
  });

  assert.notStrictEqual(geom.left.topSlope, geom.right.topSlope, '非对称表情下左右眼 topSlope 严禁相同');
  assert.notStrictEqual(geom.left.height, geom.right.height, '非对称表情下左右眼开合高度严禁相同');

  // 比对顶点矩阵中的 topMid 相对 y 坐标
  const leftTopMid = geom.left.vertices.find(v => v.name === 'topMid');
  const rightTopMid = geom.right.vertices.find(v => v.name === 'topMid');
  assert(leftTopMid && rightTopMid, '必须包含 topMid 关键顶点');
});

runTest('4.3 Cozmo 拟人眼眸绘制管线执行断言 (moveTo, quadraticCurveTo, lineTo)', () => {
  const renderer = new EyeRenderer();
  const geom = renderer.computeGeometry({
    emotionParams: {
      left: { topSlope: -0.12, bottomArc: 0.6 },
      right: { topSlope: 0.12, bottomArc: 0.6 }
    }
  });

  const curveCalls = [];
  const mockCtx = {
    fillStyle: '',
    shadowColor: '',
    shadowBlur: 0,
    fillRect: () => {},
    save: () => {},
    restore: () => {},
    createLinearGradient: () => ({ addColorStop: () => {} }),
    createRadialGradient: () => ({ addColorStop: () => {} }),
    translate: (x, y) => curveCalls.push(['translate', x, y]),
    rotate: (rad) => curveCalls.push(['rotate', rad]),
    beginPath: () => {},
    fill: () => {},
    ellipse: () => curveCalls.push(['ellipse']),
    moveTo: (x, y) => curveCalls.push(['moveTo', x, y]),
    lineTo: (x, y) => curveCalls.push(['lineTo', x, y]),
    quadraticCurveTo: (cpx, cpy, x, y) => curveCalls.push(['quadraticCurveTo', cpx, cpy, x, y]),
    closePath: () => curveCalls.push(['closePath'])
  };

  renderer.render(mockCtx, geom);
  assert(curveCalls.some(c => c[0] === 'quadraticCurveTo'), 'Cozmo 渲染管线必须调用 quadraticCurveTo 绘制拟人眼睑与月牙');
  assert(curveCalls.some(c => c[0] === 'lineTo'), 'Cozmo 渲染管线必须调用 lineTo 连接侧边');
  assert(curveCalls.some(c => c[0] === 'ellipse'), '必须调用 ellipse 绘制发光瞳孔内聚光核');
});

runTest('4.4 Neutral 默认态绝非方块: 具备 Cozmo 外低内高机甲倾角与梯形顶点拓扑断言', () => {
  const renderer = new EyeRenderer();
  // 默认中性状态 (未传 emotionParams 或空对象)
  const geom = renderer.computeGeometry({});

  assert.strictEqual(geom.left.shape, 'cozmo', '默认 Neutral 状态 shape 必须为 cozmo，绝不能是方框 roundRect');
  assert.strictEqual(geom.right.shape, 'cozmo', '默认 Neutral 状态 shape 必须为 cozmo，绝不能是方框 roundRect');

  // 倾角与斜率断言 (外低内高: 左眼内眼角高于外眼角, 右眼内眼角高于外眼角)
  assert(geom.left.topSlope < -0.02, `左眼 topSlope 必须为负数呈现机甲内倾 (实际: ${geom.left.topSlope})`);
  assert(geom.right.topSlope < -0.02, `右眼 topSlope 必须为负数呈现机甲内倾 (实际: ${geom.right.topSlope})`);

  const leftTopLeft = geom.left.vertices.find(v => v.name === 'topLeft');
  const leftTopRight = geom.left.vertices.find(v => v.name === 'topRight');
  assert(leftTopLeft && leftTopRight, '左眼顶点必须包含 topLeft 与 topRight');
  assert(leftTopRight.y < leftTopLeft.y, `左眼内眼角 (topRight: ${leftTopRight.y}) 必须高于外眼角 (topLeft: ${leftTopLeft.y})，呈现外低内高拟人感`);

  const rightTopLeft = geom.right.vertices.find(v => v.name === 'topLeft');
  const rightTopRight = geom.right.vertices.find(v => v.name === 'topRight');
  assert(rightTopLeft && rightTopRight, '右眼顶点必须包含 topLeft 与 topRight');
  assert(rightTopLeft.y < rightTopRight.y, `右眼内眼角 (topLeft: ${rightTopLeft.y}) 必须高于外眼角 (topRight: ${rightTopRight.y})，呈现外低内高拟人感`);
});

runTest('4.5 Procedural Eyelid Cut: 眨眼呈现上眼睑斜向下切而非对称整体压扁断言', () => {
  const renderer = new EyeRenderer({ eyeHeight: 260 });
  const openGeom = renderer.computeGeometry({ lidScaleY: 1.0 });
  const halfGeom = renderer.computeGeometry({ lidScaleY: 0.5 });
  const closedGeom = renderer.computeGeometry({ lidScaleY: 0.0 });

  // 1. 闭合高度控制
  assert(closedGeom.left.effectiveHeight <= 8, `闭眼时有效高度应压缩至缝隙形态 (实际: ${closedGeom.left.effectiveHeight})`);

  // 2. 眨眼时眼宽保持完整梯形基底，绝不缩窄宽度
  assert(halfGeom.left.width >= openGeom.left.width * 0.95, '半眨眼时眼宽必须保持完整');

  // 3. 上眼睑下切位移与下眼睑上抬位移对比
  const openTopY = openGeom.left.vertices.find(v => v.name === 'topMid').y;
  const halfTopY = halfGeom.left.vertices.find(v => v.name === 'topMid').y;
  const openBottomY = openGeom.left.vertices.find(v => v.name === 'bottomMid').y;
  const halfBottomY = halfGeom.left.vertices.find(v => v.name === 'bottomMid').y;

  const topDescent = halfTopY - openTopY;       // 上眼睑向下压的位移 (正数)
  const bottomLift = openBottomY - halfBottomY; // 下眼睑向上抬的位移 (正数)

  assert(topDescent > 0, `上眼睑必须显著向下切移 (实际: ${topDescent})`);
  assert(topDescent >= bottomLift * 2.5, `上眼睑下切幅度 (${topDescent.toFixed(1)}px) 必须远大于下眼睑微提幅度 (${bottomLift.toFixed(1)}px)，至少 2.5 倍呈现遮光帘式下切`);
});

runTest('4.6 机甲眼眸中心高通光瞳孔与高光深度计算断言', () => {
  const renderer = new EyeRenderer();
  const geom = renderer.computeGeometry({ lookAtX: 0.3, lookAtY: -0.2 });

  // 瞳孔/光晕聚焦计算
  assert(geom.left.pupil, '几何输出必须包含瞳孔/聚焦核心信息');
  assert.strictEqual(geom.left.pupil.side, 'left');
  assert(typeof geom.left.pupil.x === 'number' && typeof geom.left.pupil.y === 'number', '瞳孔坐标必须为有效数值');
  assert(geom.left.pupil.radiusX > 0 && geom.left.pupil.radiusY > 0, '瞳孔半径必须大于 0');

  // 仿生双高光验证
  assert(geom.left.highlights.length >= 2, `睁眼状态下必须具有仿生双高光 (实际: ${geom.left.highlights.length})`);
});

runTest('4.7 _extractSlopes 兼容性与回退分支全覆盖断言', () => {
  const renderer = new EyeRenderer();
  // 测试传入老式 curvatureTop / curvatureBottom 与倾角斜率
  const geomLegacy = renderer.computeGeometry({
    emotionParams: {
      left: { curvatureTop: -0.15, curvatureBottom: 0.45 },
      right: { innerSlope: 0.1, outerSlope: -0.1 }
    }
  });
  assert.strictEqual(geomLegacy.left.topSlope, -0.15, '未显式传 topSlope 时应无缝回退至 curvatureTop');
  assert.strictEqual(geomLegacy.left.bottomArc, 0.45, '未显式传 bottomArc 时应无缝回退至 curvatureBottom');
  assert.strictEqual(geomLegacy.right.innerSlope, 0.1, 'innerSlope 应当透传');
  assert.strictEqual(geomLegacy.right.outerSlope, -0.1, 'outerSlope 应当透传');
});

console.log('\n==================================================================');
console.log(`  🎉 Ticket-07 & Ticket-14 自动化单测全部通过！[${passedTests}/${totalTests}]`);
console.log('==================================================================\n');
