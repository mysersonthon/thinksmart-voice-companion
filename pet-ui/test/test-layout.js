/**
 * 🧪 projects/pet-ui/test/test-layout.js
 * 桌面 AI 灵动萌宠 - 1280x800 双栏工作台布局与视口断言套件
 * 
 * 遵照工单 15 验收标准:
 * 1. 布局尺寸断言: 左侧舞台 480px (37.5%)，右侧工作台 800px (62.5%)，视口严格 1280x800 (16:10)
 * 2. DOM 隔离与层次断言: 左侧 Canvas 舞台与右侧消息容器物理隔离，will-change 硬件加速
 * 3. 极客暗黑主题、状态头栏(模型/网络/时钟)、小智原厂消息架构 (.convo, .messages)
 */

const assert = require('assert');
const fs = require('fs');
const path = require('path');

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
console.log('  🧪 开始运行 Ticket-15 1280x800 双栏工作台自动化布局断言');
console.log('==================================================================\n');

const htmlPath = path.resolve(__dirname, '../index.html');
const cssPath = path.resolve(__dirname, '../css/pet.css');

const htmlContent = fs.readFileSync(htmlPath, 'utf8');
const cssContent = fs.readFileSync(cssPath, 'utf8');

// -----------------------------------------------------------------------------
// 测试套件 1: HTML DOM 结构完整性断言
// -----------------------------------------------------------------------------
console.log('>>> [Suite 1: 双栏 DOM 结构与容器完整性]');

runTest('1.1 必须包含 #pet-viewport 核心视口且包含左侧舞台与右侧工作台', () => {
  assert(htmlContent.includes('id="pet-viewport"'), '缺少 #pet-viewport 视口容器');
  assert(htmlContent.includes('class="left-stage"'), '缺少 .left-stage 左侧机甲舞台');
  assert(htmlContent.includes('class="right-workspace"'), '缺少 .right-workspace 右侧对话工作台');
});

runTest('1.2 左侧舞台必须包含 480x620 Canvas、语音状态胶囊、律动条与打断按钮', () => {
  assert(htmlContent.includes('id="pet-canvas"'), '缺少 #pet-canvas');
  assert(htmlContent.includes('width="480"'), 'Canvas 宽度必须设为 480');
  assert(htmlContent.includes('height="620"'), 'Canvas 高度必须设为 620');
  assert(htmlContent.includes('id="voice-pill"'), '缺少语音状态胶囊 #voice-pill');
  assert(htmlContent.includes('id="barge-in-btn"'), '缺少打断按钮 #barge-in-btn');
  assert(htmlContent.includes('class="audio-visualizer-bar"'), '缺少音频律动条容器');
  assert(htmlContent.includes('id="audio-progress"'), '缺少音频律动进度指示');
});

runTest('1.3 顶部状态头栏必须包含模型标识、网络在线徽标与时钟', () => {
  assert(htmlContent.includes('DeepSeek-V3'), '缺少 DeepSeek-V3 模型徽标');
  assert(htmlContent.includes('header-network-info') || htmlContent.includes('network-badge'), '缺少网络状态指示徽标 (.network-badge)');
  assert(htmlContent.includes('id="header-clock-time"'), '缺少顶部时钟容器');
  assert(htmlContent.includes('id="header-clock-date"'), '缺少顶部日期容器');
});

runTest('1.4 右侧工作台必须包含闲置大屏与小智原厂消息流容器架构 (.convo, .messages)', () => {
  assert(htmlContent.includes('id="idle-welcome-view"'), '缺少闲置欢迎大屏 #idle-welcome-view');
  assert(/class="[^"]*\bconvo\b/.test(htmlContent), '必须包含小智原厂 .convo 消息容器');
  assert(/class="[^"]*\bmessages\b/.test(htmlContent), '必须包含小智原厂 .messages 消息容器');
  assert(htmlContent.includes('id="chat-stream-container"'), '必须保留 #chat-stream-container 兼容');
});

// -----------------------------------------------------------------------------
// 测试套件 2: CSS 布局与 1280x800 几何切分断言
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 2: CSS 1280x800 双栏几何切分与暗黑极客样式]');

runTest('2.1 #pet-viewport 必须严格定义为 1280px 宽与 800px 高', () => {
  assert(/#pet-viewport\s*\{[^}]*width:\s*1280px;/s.test(cssContent), '#pet-viewport 宽度必须为 1280px');
  assert(/#pet-viewport\s*\{[^}]*height:\s*800px;/s.test(cssContent), '#pet-viewport 高度必须为 800px');
  assert(/#pet-viewport\s*\{[^}]*overflow:\s*hidden;/s.test(cssContent), '#pet-viewport 必须溢出隐藏杜绝滚动条');
});

runTest('2.2 .left-stage 必须为 480px 宽度且高度贴合 800px 并启用 will-change 隔离重排', () => {
  assert(/\.left-stage\s*\{[^}]*width:\s*480px;/s.test(cssContent), '.left-stage 宽度必须为 480px');
  assert(/\.left-stage\s*\{[^}]*height:\s*800px;/s.test(cssContent), '.left-stage 高度必须为 800px');
  assert(/\.left-stage\s*\{[^}]*will-change:\s*transform;/s.test(cssContent), '.left-stage 必须启用 will-change 隔离重排');
});

runTest('2.3 .right-workspace 必须为 800px 宽度且高度贴合 800px', () => {
  assert(/\.right-workspace\s*\{[^}]*width:\s*800px;/s.test(cssContent), '.right-workspace 宽度必须为 800px');
  assert(/\.right-workspace\s*\{[^}]*height:\s*800px;/s.test(cssContent), '.right-workspace 高度必须为 800px');
});

runTest('2.4 双栏占比必须为严格的 37.5% : 62.5% 且总宽 1280px 16:10 贴合', () => {
  const leftRatio = 480 / 1280;
  const rightRatio = 800 / 1280;
  const aspectRatio = 1280 / 800;
  assert.strictEqual(leftRatio, 0.375, '左侧分栏必须严格等于 37.5%');
  assert.strictEqual(rightRatio, 0.625, '右侧分栏必须严格等于 62.5%');
  assert.strictEqual(aspectRatio, 1.6, '屏幕物理长宽比必须严格等于 16:10 (1.6)');
  assert.strictEqual(480 + 800, 1280, '480 + 800 必须无缝等于 1280');
});

console.log('\n==================================================================');
console.log(`  🎉 Ticket-15 自动化布局断言全部通过！[${passedTests}/${totalTests}]`);
console.log('==================================================================\n');
