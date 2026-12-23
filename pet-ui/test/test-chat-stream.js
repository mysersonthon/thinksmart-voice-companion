/**
 * 🧪 projects/pet-ui/test/test-chat-stream.js
 * 桌面 AI 灵动萌宠 - 语音转写、流式 Markdown 与语法高亮代码端到端自动化断言
 * 
 * 遵照工单 16 验收标准:
 * 1. Markdown 解析断言: 准确生成包含 .code-card 与 .tok-kw 语法高亮类
 * 2. 打断机制断言: 模拟触发 barge_in 事件，消息对象正确附带 interrupted = true
 * 3. 覆盖 10 种典型 Markdown 与极客代码段落解析
 */

const assert = require('assert');
const { AppChat, renderMarkdown, highlightCode, renderInline } = require('../js/app-chat.js');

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
console.log('  🧪 开始运行 Ticket-16 流式 Markdown 与语法高亮代码单测套件');
console.log('==================================================================\n');

// -----------------------------------------------------------------------------
// 测试套件 1: Markdown 与多语言语法高亮分词
// -----------------------------------------------------------------------------
console.log('>>> [Suite 1: Markdown 语法与代码高亮分词]');

runTest('1.1 Python 代码块解析为 .code-card 与 .tok-kw 语法高亮类', () => {
  const pySnippet = "```python\ndef quick_sort(arr):\n    # 快速排序\n    if len(arr) <= 1:\n        return arr\n```";
  const html = renderMarkdown(pySnippet);

  assert(html.includes('class="code-card"'), '必须生成 .code-card 容器');
  assert(html.includes('class="code-card-lang">python</span>'), '必须标记语言为 python');
  assert(html.includes('<span class="tok-kw">def</span>'), 'def 必须被标记为关键字 .tok-kw');
  assert(html.includes('<span class="tok-kw">if</span>'), 'if 必须被标记为关键字 .tok-kw');
  assert(html.includes('<span class="tok-kw">return</span>'), 'return 必须被标记为关键字 .tok-kw');
  assert(html.includes('<span class="tok-comment"># 快速排序</span>'), '注释必须被标记为 .tok-comment');
});

runTest('1.2 Bash 脚本与系统指令关键字识别', () => {
  const bashSnippet = "```bash\n# 检查服务状态\nsystemctl status thinksmart-client\necho \"Service is OK\"\n```";
  const html = renderMarkdown(bashSnippet);

  assert(html.includes('<span class="tok-kw">systemctl</span>'), 'systemctl 必须被识别为关键字');
  assert(html.includes('<span class="tok-kw">echo</span>'), 'echo 必须被识别为关键字');
  assert(html.includes('<span class="tok-str">&quot;Service is OK&quot;</span>'), '字符串必须被识别为 .tok-str');
});

runTest('1.3 JavaScript/TypeScript 语法高亮与函数调用识别', () => {
  const jsSnippet = "```js\nasync function fetchData() {\n    const res = await fetch('/api');\n    console.log(res);\n}\n```";
  const html = renderMarkdown(jsSnippet);

  assert(html.includes('<span class="tok-kw">async</span>'), 'async 必须为关键字');
  assert(html.includes('<span class="tok-kw">function</span>'), 'function 必须为关键字');
  assert(html.includes('<span class="tok-kw">await</span>'), 'await 必须为关键字');
  assert(html.includes('<span class="tok-fn">fetchData</span>'), 'fetchData 后面跟括号应识别为函数 .tok-fn');
});

// -----------------------------------------------------------------------------
// 测试套件 2: 10 种典型 Markdown 格式全量覆盖断言
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 2: 10 种典型 Markdown 排版格式验证]');

const testCases = [
  { name: '1. 一级标题 #', input: '# 核心标题', expect: '<h1 class="md-h1">核心标题</h1>' },
  { name: '2. 二级标题 ##', input: '## 子级章节', expect: '<h2 class="md-h2">子级章节</h2>' },
  { name: '3. 三级标题 ###', input: '### 极客配置', expect: '<h3 class="md-h3">极客配置</h3>' },
  { name: '4. 粗体文本 **bold**', input: '这是**核心关键**指标', expect: '<strong>核心关键</strong>' },
  { name: '5. 斜体文本 *italic*', input: '请注意*微小延迟*', expect: '<em>微小延迟</em>' },
  { name: '6. 行内代码 `code`', input: '运行 `pwsh scripts/gates.ps1` 校验', expect: '<code class="inline-code">pwsh scripts/gates.ps1</code>' },
  { name: '7. 引用块 >', input: '> 架构第一原则: 杜绝假数据', expect: '<blockquote class="md-quote">架构第一原则: 杜绝假数据</blockquote>' },
  { name: '8. 无序列表 -', input: '- 条目一\n- 条目二', expect: '<ul class="md-ul"><li>条目一</li><li>条目二</li></ul>' },
  { name: '9. 有序列表 1.', input: '1. 第一步编译\n2. 第二步验证', expect: '<ol class="md-ol"><li>第一步编译</li><li>第二步验证</li></ol>' },
  { name: '10. 混合段落与代码', input: '请看如下配置:\n```json\n{"status": 200}\n```', expect: 'code-card' }
];

for (const tc of testCases) {
  runTest(`2.${tc.name}`, () => {
    const res = renderMarkdown(tc.input);
    assert(res.includes(tc.expect), `测试用例 [${tc.name}] 失败: 期望包含 ${tc.expect}`);
  });
}

// -----------------------------------------------------------------------------
// 测试套件 3: AppChat 消息控制器与流式打断机制
// -----------------------------------------------------------------------------
console.log('\n>>> [Suite 3: AppChat 消息状态机与打断机制]');

runTest('3.1 appendUserMessage 追加提问并生成唯一 ID 与时间戳', () => {
  const chat = new AppChat();
  const msg = chat.appendUserMessage('帮我写一个快速排序算法');
  assert.strictEqual(msg.role, 'user');
  assert.strictEqual(msg.text, '帮我写一个快速排序算法');
  assert(msg.id.startsWith('msg_'), '必须生成带 msg_ 前缀的唯一 ID');
  assert(chat.messages.length === 1);
});

runTest('3.2 startAssistantMessage 与 updateAssistantStream 连续逐字追加', () => {
  const chat = new AppChat();
  chat.startAssistantMessage();
  chat.updateAssistantStream('好的，');
  chat.updateAssistantStream('这是 Python ');
  chat.updateAssistantStream('```python\nprint("hello")\n```');

  const botMsg = chat.messages[chat.messages.length - 1];
  assert.strictEqual(botMsg.role, 'bot');
  assert(botMsg.text.includes('print("hello")'), '必须完整接收累加流式文本');
  assert.strictEqual(botMsg.interrupted, false, '未打断前 interrupted 必须为 false');
});

runTest('3.3 markInterrupted 打断机制断言 (Acceptance Criteria 2)', () => {
  const chat = new AppChat();
  chat.startAssistantMessage();
  chat.updateAssistantStream('正在生成大量冗长代码...');
  
  // 模拟触发打断
  chat.markInterrupted();

  const botMsg = chat.messages[chat.messages.length - 1];
  assert.strictEqual(botMsg.interrupted, true, '触发 markInterrupted 后 interrupted 必须标为 true');
  chat.finishAssistantMessage();
});

runTest('3.4 DOM 容器注入与渲染管道全量覆盖', () => {
  const appended = [];
  const mockContainer = {
    classList: { remove: () => {} },
    appendChild: (el) => appended.push(el),
    querySelector: () => ({ innerHTML: '' }),
    scrollHeight: 1000,
    scrollTop: 0
  };
  const mockIdleView = {
    classList: { add: () => {} }
  };

  const chat = new AppChat({ container: mockContainer, idleView: mockIdleView });
  chat.appendUserMessage('测试提问');
  chat.startAssistantMessage();
  chat.updateAssistantStream('测试回答');
  chat.markInterrupted();
  chat.sendMessage('点击快捷词');

  assert(appended.length >= 2, 'mock 容器必须收到 appendChild 调用');
});

console.log('\n==================================================================');
console.log(`  🎉 Ticket-16 自动化流式与 Markdown 断言全部通过！[${passedTests}/${totalTests}]`);
console.log('==================================================================\n');
