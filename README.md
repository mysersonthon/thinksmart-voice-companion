# ThinkSmart View Voice Companion & Starfield UI

<p align="center">
  <img src="docs/assets/thinksmart-astra-demo.gif" alt="ThinkSmart Astra Starfield Particle Text Demo" width="760" />
</p>

<p align="center">
  <b>联想 ThinkSmart View（8 寸横屏 `1280×800`）本地 AI 语音伴侣、桌宠界面与传感器守护套件</b><br/>
  星空粒子聚字 <code>Astra</code> · 拟人呼吸圆球 · 离线唤醒与回声消除 · 三模式切换 · 右侧磨砂迷你音乐条 · 传感器互动守护
</p>

---

## 真实界面展示

### 首页主视觉：星空粒子聚字 `Astra` 与伴侣圆球

![ThinkSmart Astra 星空聚字主视觉](docs/assets/thinksmart-astra-hero.png)

### 四大核心状态实拍（无头 Chromium `1280×800` 真实渲染）

![ThinkSmart View 核心状态展示](docs/assets/thinksmart-states.png)

> 以上动图与截图均直接渲染自本仓库真实的 `thinksmart-client/web/v2/` 前端代码（零设计稿、零 P 图）。

---

## 核心特性

- **星空粒子聚字 `Astra`（零 rAF / GPU 合成）**：基于 `160` 颗预分配 DOM 粒子池，按贝塞尔笔画轨迹完成「静态星空 → 3.2s 错峰聚合为 `Astra` → 静置发光 → 2.6s 缓缓散开」，在低功耗嵌入式平板 WebKitGTK 上也能丝滑运行。
- **拟人伴侣圆球（待机 / 聆听 / 说话 / 睡眠）**：支持陪伴角色切换、触控交互、底部字幕自动让位、夜间睡眠调暗与自动熄屏。
- **零重叠右侧磨砂迷你音乐控制条**：放歌时自动在右侧状态栏展现并淡出闲置快捷词，支持上一首 / 播放暂停 / 下一首 / 停止，切模式与断连自动清理状态。
- **三模式统一入口**：顶栏轻量切换器覆盖「日常语音对话 / 网页问答 / 远程编程协作」三个场景。
- **完整本地语音终端（`thinksmart-client/`）**：
  - 离线中文唤醒词（`sherpa-onnx`）+ 可选唤醒二次校验；
  - `WebRTC APM` 回声消除 + PipeWire `16kHz/48kHz` 全双工音频；
  - 可循环闹钟 / 倒计时 / 提醒（5 套钢琴与木琴铃声）、蓝牙音箱混音、设备级 MCP 工具。
- **硬件传感器守护（`pet-sensor-daemon/`）**：支持 `BMA253` 加速度计、`VCNL4200` 接近/环境光、背光控制、触摸唤醒与低功耗联动。

---

## 仓库结构

| 目录 | 说明 |
| :--- | :--- |
| `thinksmart-client/` | 8 寸屏主客户端（状态机、音频、唤醒、闹钟、蓝牙、MCP）与 **`web/v2/`** 星空聚字/圆球前端 |
| `pet-sensor-daemon/` | 硬件传感器与背光守护进程（`BMA253` / `VCNL4200` / 接近感应） |
| `pet-ui/` | 桌面萌宠交互界面实验模块 |
| `docs/assets/` | 由真实界面导出的 `Astra` 动画与状态截图 |

---

## 隐私与安全说明

- 本仓库为全新**脱敏公开展示快照**，不包含任何个人历史提交记录、家庭内网地址、Wi-Fi 名称、账号密码或服务端私有拓扑。
- 需要连接外部服务端或设备 SSH 调试时，请在本地配置或环境变量（如 `DEVICE_SSH_PASSWORD`）中自行填入。

---

## 致谢与许可

- 客户端底座参考并演进自 [`xiaozhi-thinksmart-client`](https://github.com/justhalfbit/thinksmart-ubuntu-image) 与 [`xiaozhi-hub-server`](https://github.com/justhalfbit/xiaozhi-hub-server)；第三方组件与音频采样署名详见 [`thinksmart-client/README.md`](thinksmart-client/README.md)。
- 许可协议：MIT，见 [`LICENSE`](LICENSE)。
