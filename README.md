# ThinkSmart View Voice Companion

<p align="center">
  <img src="docs/assets/thinksmart-astra-demo.gif" alt="ThinkSmart View Voice Companion" width="680" />
</p>

<p align="center">
  <b>联想 ThinkSmart View（8 寸横屏 `1280×800`）本地全功能 AI 语音终端与桌面协作中枢</b><br/>
  声纹识别 · 视觉拍照识图 · 空气传感器联动 · 网页 Gemini / 桌面 Antigravity 协同 · 离线唤醒与回声消除 · 无损音乐控制 · 蓝牙音箱混音 · 闹钟提醒 · 硬件传感器守护
</p>

---

## 全功能一览

### 1. 声纹识别与多角色陪伴
- 内置声纹特征注册/识别接口（`speaker_id.py`）与本地基频/相似度分类器（`pet-sensor-daemon/voiceprint.py`）。
- 支持多家庭成员/陪伴角色自动或手动切换，不同角色拥有独立对话偏好与界面主题风格，并暴露 `self.speaker.*` MCP 工具供语音直接调用。

### 2. 视觉拍照识图
- 支持原生 V4L2/RAW10 摄像头采集、180° 旋转校正与 JPEG 编码上传（`camera.py`）。
- 通过 `self.camera.take_photo` MCP 工具支持“看看这是什么 / 帮我读一下这个”等即时拍照视觉问答。

### 3. 家居空气传感器读取与主动播报
- 直连局域网空气质量传感器（`air.py` + `air-widget.{js,css}`），实时监测 **PM2.5 / PM10 / CO₂ / TVOC / 温湿度**。
- 界面右侧状态栏提供空气状态胶囊与详情面板，支持异常阈值主动语音播报与开关/主机配置。

### 4. 控制电脑网页、桌面与 Antigravity 编程协作（三模式）
顶栏内置轻量三模式切换器（也支持语音 `self.ui.switch_mode` 直接切换）：
- **日常语音模式**：全双工语音问答、智能家居联动、音乐与闹钟控制。
- **网页 Gemini 协同模式**（`web/v2/gemini/`）：内嵌网页端长文本/多模态问答与 Markdown 渲染视图。
- **反重力 / Antigravity 远程编程协作模式**（`pi-shell.js` + `long_dictation.py` + `antigravity_notify.py`）：
  - 对接本地/局域网 `pi-shell` 编程控制台，支持在平板上**长语音听写并一键直发编程任务**；
  - 实时接收桌面 Antigravity / 编程任务完成的**弹窗提醒与语音主动汇报**（`agy-notify.js`）。

### 5. 离线语音唤醒、全双工音频与回声消除
- **本地离线唤醒**：`sherpa-onnx` 中文唤醒词 + 可选拼音二次校验（`wake_verify.py`），降低电视/环境误唤醒。
- **全双工音频与回声消除**：PipeWire `16kHz` 录音 / `48kHz` 播放 + `WebRTC APM` / `Speex` 回声消除 + `libopus` 编解码；对话打断时同步上报已播放毫秒数，避免误吞字。

### 6. 无损音乐播放控制
- 配套服务端音乐流提供右侧磨砂玻璃迷你音乐控制条（`music-widget.{js,css}`），支持上一首 / 播放暂停 / 下一首 / 停止，播放状态与字幕/闲置提示互不重叠。

### 7. 蓝牙音箱混音
- 基于 BlueZ 的免密配对代理（`bt.py` + `bt_helper.py`），手机连上后音频通过 `pw-record` 混入客户端音频链路并同步进入回声消除——**放歌时照样可以随时唤醒打断**，对话期间自动压低背景音量。

### 8. 智能闹钟、倒计时与循环提醒
- 支持单次及每天 / 工作日 / 每周 / 每月循环，掉电保护原子落盘、断电短时补响、错过列表汇总（`alarms.py`）。
- 内置 5 套原创钢琴与木琴铃声（支持试听与独立闹钟音量），支持语音创建、查询、取消与贪睡。

### 9. 硬件传感器守护与设备级控制
- **`pet-sensor-daemon/`**：驱动 `BMA253` 加速度姿态、`VCNL4200` 接近/环境光传感器、背光控制、触摸唤醒与近距互动。
- **睡眠时段与屏显**：跨午夜睡眠时段（自动调暗屏幕、音量减半、抑制主动打扰）、1/3/5/10/30 分钟自动熄屏、音量键与物理麦克风开关监听。
- **设备级 MCP 工具集**（`mcp.py`）：统一向大模型暴露音量、亮度、睡眠时段、闹钟管理、角色切换、拍照识图与界面模式切换工具。

### 10. 桌面界面与星空聚字效果
- 采用 `1280×800` 横屏暗色星场界面（`web/v2/`）：**160 颗预分配 DOM 粒子池**（零 rAF / GPU 合成）在待机时柔和聚拢出 `Astra` 字样，配合拟人伴侣圆球展示待机 / 聆听 / 回复 / 睡眠等状态，在低功耗嵌入式平板上依然流畅省电。

![ThinkSmart View 核心状态展示](docs/assets/thinksmart-states.png)

<details>
<summary>展开查看：首页高清主图（1280×800）</summary>

![ThinkSmart Astra 星空聚字主视觉](docs/assets/thinksmart-astra-hero.png)

> 以上截图与动图均直接渲染自本仓库真实的 `thinksmart-client/web/v2/` 代码。

</details>

---

## 仓库结构

| 目录 / 文件 | 职责 |
| :--- | :--- |
| `thinksmart-client/thinksmart_client/` | 主客户端核心：状态机、唤醒、AEC、声纹、摄像头、空气传感器、闹钟、蓝牙、反重力提醒、MCP 工具与 Web/SSE 服务 |
| `thinksmart-client/web/v2/` | 8 寸横屏界面（日常对话 / 网页 Gemini / 反重力协作三模式、音乐胶囊、空气卡片、星空聚字与圆球） |
| `pet-sensor-daemon/` | 硬件传感器守护（`BMA253` / `VCNL4200` / 背光 / 声纹基频分类） |
| `pet-ui/` | 桌面萌宠交互界面实验模块 |
| `docs/assets/` | 真实页面导出的状态截图与动图 |

---

## 隐私与安全说明

- 本仓库为全新**脱敏公开展示快照**，不含任何个人历史提交记录、家庭内网地址、Wi-Fi 名称、账号密码或私有服务端拓扑。
- 涉及外部服务端地址或设备调试密码时，请通过本地配置或环境变量（如 `DEVICE_SSH_PASSWORD`）自行提供。

---

## 致谢与许可

- 客户端底座参考并演进自 [`xiaozhi-thinksmart-client`](https://github.com/justhalfbit/thinksmart-ubuntu-image) 与 [`xiaozhi-hub-server`](https://github.com/justhalfbit/xiaozhi-hub-server)；第三方组件与音频采样署名见 [`thinksmart-client/README.md`](thinksmart-client/README.md)。
- 许可协议：MIT，见 [`LICENSE`](LICENSE)。
