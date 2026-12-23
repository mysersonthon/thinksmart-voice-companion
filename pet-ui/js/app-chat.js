/**
 * 💬 projects/pet-ui/js/app-chat.js
 * 桌面 AI 灵动伴侣 - 智能对话流、流式 Markdown 与语法高亮代码工作台控制器
 * 
 * 核心特性 (工单 16):
 * 1. 实时用户语音转写气泡 (User Bubble) 与大模型流式回复卡片 (Bot Bubble)
 * 2. 纯客户端轻量极速 Markdown 解析器 (支持 #/##/###, 列表, 引用, 行内代码)
 * 3. 语法高亮代码卡片 (.code-card, .tok-kw, .tok-str, .tok-fn, .tok-num, .tok-comment)
 * 4. Barge-in 插话打断机制 (自动标记 [已打断] 并联动左侧萌宠复位)
 * 5. 100% 支持 Node.js 离线单测与浏览器端实时推流
 */

(function (root, factory) {
  const exported = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = exported;
    module.exports.AppChat = exported.AppChat;
    module.exports.renderMarkdown = exported.renderMarkdown;
    module.exports.highlightCode = exported.highlightCode;
    module.exports.renderInline = exported.renderInline;
  } else {
    root.AppChat = exported.AppChat;
    root.renderMarkdown = exported.renderMarkdown;
    root.highlightCode = exported.highlightCode;
    root.renderInline = exported.renderInline;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function esc(str) {
    if (typeof str !== 'string') return '';
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // 编程常用高频关键字集合 (Python, JS/TS, Bash, SQL, C/C++)
  const MD_KEYWORDS = new Set([
    'async', 'await', 'break', 'case', 'catch', 'class', 'const', 'continue', 'debugger',
    'default', 'delete', 'do', 'else', 'export', 'extends', 'finally', 'for', 'function',
    'if', 'import', 'in', 'instanceof', 'let', 'new', 'return', 'super', 'switch', 'this',
    'throw', 'try', 'typeof', 'var', 'void', 'while', 'with', 'yield',
    'def', 'from', 'elif', 'lambda', 'nonlocal', 'pass', 'raise', 'True', 'False', 'None',
    'echo', 'sudo', 'systemctl', 'chmod', 'chown', 'grep', 'cat', 'cd', 'ls', 'mkdir', 'rm',
    'select', 'where', 'insert', 'update', 'null', 'true', 'false', 'int', 'char', 'void'
  ]);

  /**
   * 语法高亮分词着色器
   */
  function highlightCode(code, lang) {
    if (!code) return '';
    const lines = code.split('\n');
    return lines.map(line => {
      const trimmed = line.trim();
      const indent = line.match(/^\s*/)[0];
      // 整行注释
      if (trimmed.startsWith('#') || trimmed.startsWith('//')) {
        return `${indent}<span class="tok-comment">${esc(trimmed)}</span>`;
      }

      let res = '';
      let i = 0;
      while (i < line.length) {
        // 行尾注释
        if ((line[i] === '/' && line[i + 1] === '/') || (line[i] === '#' && (i === 0 || /\s/.test(line[i - 1])))) {
          res += `<span class="tok-comment">${esc(line.slice(i))}</span>`;
          break;
        }

        // 字符串字面量
        if (line[i] === '"' || line[i] === "'" || line[i] === '`') {
          const quote = line[i];
          let j = i + 1;
          while (j < line.length && line[j] !== quote) {
            if (line[j] === '\\' && j + 1 < line.length) j += 2;
            else j++;
          }
          if (j < line.length) j++;
          res += `<span class="tok-str">${esc(line.slice(i, j))}</span>`;
          i = j;
          continue;
        }

        // 数字常量
        if (/\d/.test(line[i]) && (i === 0 || !/[a-zA-Z0-9_]/.test(line[i - 1]))) {
          let j = i;
          while (j < line.length && /[\d.]/.test(line[j])) j++;
          res += `<span class="tok-num">${esc(line.slice(i, j))}</span>`;
          i = j;
          continue;
        }

        // 标识符与关键字
        if (/[a-zA-Z_]/.test(line[i])) {
          let j = i;
          while (j < line.length && /[a-zA-Z0-9_]/.test(line[j])) j++;
          const word = line.slice(i, j);
          if (MD_KEYWORDS.has(word)) {
            res += `<span class="tok-kw">${esc(word)}</span>`;
          } else if (j < line.length && line[j] === '(') {
            res += `<span class="tok-fn">${esc(word)}</span>`;
          } else {
            res += esc(word);
          }
          i = j;
          continue;
        }

        res += esc(line[i]);
        i++;
      }
      return res;
    }).join('\n');
  }

  /**
   * 行内 Markdown 解析 (粗体, 斜体, 行内代码)
   */
  function renderInline(str) {
    if (!str) return '';
    let s = esc(str);
    s = s.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^\*])\*([^\*]+?)\*([^\*]|$)/g, '$1<em>$2</em>$3');
    s = s.replace(/`(.+?)`/g, '<code class="inline-code">$1</code>');
    return s;
  }

  /**
   * 普通段落与排版解析 (标题, 引用, 列表)
   */
  function renderMarkdownText(text) {
    if (!text) return '';
    const lines = text.split('\n');
    let html = '';
    let inUl = false;
    let inOl = false;

    const closeLists = () => {
      if (inUl) { html += '</ul>'; inUl = false; }
      if (inOl) { html += '</ol>'; inOl = false; }
    };

    for (let line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        closeLists();
        continue;
      }
      if (/^###\s+/.test(trimmed)) {
        closeLists();
        html += `<h3 class="md-h3">${renderInline(trimmed.slice(4))}</h3>`;
        continue;
      }
      if (/^##\s+/.test(trimmed)) {
        closeLists();
        html += `<h2 class="md-h2">${renderInline(trimmed.slice(3))}</h2>`;
        continue;
      }
      if (/^#\s+/.test(trimmed)) {
        closeLists();
        html += `<h1 class="md-h1">${renderInline(trimmed.slice(2))}</h1>`;
        continue;
      }
      if (/^>\s+/.test(trimmed)) {
        closeLists();
        html += `<blockquote class="md-quote">${renderInline(trimmed.slice(2))}</blockquote>`;
        continue;
      }
      if (/^[-*]\s+/.test(trimmed)) {
        if (inOl) { html += '</ol>'; inOl = false; }
        if (!inUl) { html += '<ul class="md-ul">'; inUl = true; }
        html += `<li>${renderInline(trimmed.slice(2))}</li>`;
        continue;
      }
      const olMatch = trimmed.match(/^(\d+)\.\s+(.*)/);
      if (olMatch) {
        if (inUl) { html += '</ul>'; inUl = false; }
        if (!inOl) { html += '<ol class="md-ol">'; inOl = true; }
        html += `<li>${renderInline(olMatch[2])}</li>`;
        continue;
      }
      closeLists();
      html += `<p class="md-p">${renderInline(line)}</p>`;
    }
    closeLists();
    return html;
  }

  /**
   * 顶层 Markdown 渲染函数 (包含代码卡片切分)
   */
  function renderMarkdown(raw) {
    if (!raw) return '';
    const parts = raw.split(/```/g);
    let out = '';
    for (let i = 0; i < parts.length; i++) {
      if (i % 2 === 1) {
        // 代码块部分
        const block = parts[i];
        const firstNl = block.indexOf('\n');
        let lang = 'code';
        let code = block;
        if (firstNl !== -1) {
          const potentialLang = block.slice(0, firstNl).trim().toLowerCase();
          if (potentialLang && /^[a-z0-9_+-]+$/.test(potentialLang)) {
            lang = potentialLang;
            code = block.slice(firstNl + 1);
          }
        }
        if (code.endsWith('\n')) code = code.slice(0, -1);
        out += `<div class="code-card">` +
          `<div class="code-card-header"><span class="code-card-lang">${esc(lang)}</span><span class="code-card-badge">Code</span></div>` +
          `<pre class="code-card-body"><code class="lang-${esc(lang)}">${highlightCode(code, lang)}</code></pre>` +
          `</div>`;
      } else {
        out += renderMarkdownText(parts[i]);
      }
    }
    return out;
  }

  /**
   * AppChat 消息工作台控制器
   */
  class AppChat {
    constructor(options = {}) {
      this.container = options.container || this._getDefaultContainer();
      this.idleView = options.idleView || this._getDefaultIdleView();
      this.messages = [];
      this.currentBotMessage = null;
    }

    _getDefaultContainer() {
      return (typeof document !== 'undefined') ? document.getElementById('chat-stream-container') : null;
    }

    _getDefaultIdleView() {
      return (typeof document !== 'undefined') ? document.getElementById('idle-welcome-view') : null;
    }

    _formatTime(d = new Date()) {
      const h = String(d.getHours()).padStart(2, '0');
      const m = String(d.getMinutes()).padStart(2, '0');
      return `${h}:${m}`;
    }

    _showChat() {
      if (this.idleView && typeof this.idleView.classList?.add === 'function') {
        this.idleView.classList.add('hidden');
      }
      if (this.container && typeof this.container.classList?.remove === 'function') {
        this.container.classList.remove('hidden');
      }
    }

    appendUserMessage(text, time = new Date()) {
      this._showChat();
      const msg = {
        id: 'msg_' + Date.now() + '_' + Math.random().toString(36).slice(2, 6),
        role: 'user',
        text,
        time: this._formatTime(time),
        interrupted: false
      };
      this.messages.push(msg);
      this._appendUserDom(msg);
      return msg;
    }

    _appendUserDom(msg) {
      if (!this.container || typeof this.container.appendChild !== 'function') return;
      const row = (typeof document !== 'undefined' && document.createElement)
        ? document.createElement('div')
        : { className: '', id: '', innerHTML: '' };
      row.className = 'msg-row user-row';
      row.id = msg.id;
      row.innerHTML = `<div class="user-bubble"><div class="user-text">${esc(msg.text)}</div><div class="msg-meta"><span class="msg-time">${msg.time}</span></div></div>`;
      this.container.appendChild(row);
      this._scrollToBottom();
    }

    startAssistantMessage(time = new Date()) {
      this._showChat();
      const msg = {
        id: 'msg_' + Date.now() + '_' + Math.random().toString(36).slice(2, 6),
        role: 'bot',
        text: '',
        time: this._formatTime(time),
        interrupted: false
      };
      this.messages.push(msg);
      this.currentBotMessage = msg;
      this._appendBotDom(msg);
      return msg;
    }

    _appendBotDom(msg) {
      if (!this.container || typeof this.container.appendChild !== 'function') return;
      const row = (typeof document !== 'undefined' && document.createElement)
        ? document.createElement('div')
        : { className: '', id: '', innerHTML: '' };
      row.className = 'msg-row bot-row';
      row.id = msg.id;
      row.innerHTML = `<div class="bot-bubble"><div class="bot-body"></div><div class="msg-meta"><span class="cut-slot"></span><span class="msg-time">${msg.time}</span></div></div>`;
      this.container.appendChild(row);
      this._scrollToBottom();
    }

    updateAssistantStream(deltaText) {
      if (!this.currentBotMessage) {
        this.startAssistantMessage();
      }
      this.currentBotMessage.text += deltaText;
      this._updateBotDom(this.currentBotMessage);
      return this.currentBotMessage;
    }

    _updateBotDom(msg) {
      if (!this.container) return;
      const body = (typeof this.container.querySelector === 'function')
        ? this.container.querySelector(`#${msg.id} .bot-body`)
        : null;
      if (body) {
        body.innerHTML = renderMarkdown(msg.text);
      }
      this._scrollToBottom();
    }

    markInterrupted() {
      if (!this.currentBotMessage) return;
      this.currentBotMessage.interrupted = true;
      this._renderCutBadge(this.currentBotMessage.id);
    }

    _renderCutBadge(msgId) {
      if (!this.container || typeof this.container.querySelector !== 'function') return;
      const slot = this.container.querySelector(`#${msgId} .cut-slot`);
      if (slot) {
        slot.innerHTML = `<span class="msg-cut-badge">已打断</span>`;
      }
    }

    finishAssistantMessage() {
      this.currentBotMessage = null;
    }

    _scrollToBottom() {
      if (this.container && this.container.scrollHeight !== undefined) {
        this.container.scrollTop = this.container.scrollHeight;
      }
    }

    sendMessage(prompt) {
      this.appendUserMessage(prompt);
      this._triggerPetSync();
    }

    _triggerPetSync() {
      if (typeof window !== 'undefined' && window.pet?.setSpeechState) {
        window.pet.setSpeechState('listening');
      }
    }
  }

  // 浏览器环境下全局自动挂载单例
  if (typeof window !== 'undefined') {
    window.addEventListener('DOMContentLoaded', () => {
      window.appChat = new AppChat();
    });
  }

  return {
    AppChat,
    renderMarkdown,
    highlightCode,
    renderInline
  };
});
