/* 本地预览。没有网络请求，不读取日常模式对话。 */
const photo = `## 先试一张 15 秒的星空

用三脚架固定相机，切到 **手动曝光**。对准最亮的星，放大取景画面，慢慢调焦，直到星点最小。

![星空示意图](starfield-bg.webp)

### 起步参数

| 镜头（全画幅） | 光圈 | 快门 | ISO | 白平衡 | 检查画面 |
| :--- | :--- | ---: | ---: | ---: | :--- |
| 超广角 14 mm | f/2.8 | 20 秒 | 1600 | 4000 K | 看边角星点是否变形 |
| 广角 24 mm | f/2.8 | 15 秒 | 3200 | 4000 K | 放大检查星点是否拖线 |
| 标准 50 mm | f/1.8 | 6 秒 | 1600 | 4000 K | 用倒计时快门避免抖动 |

### 换了镜头，曝光时间怎么算？

可以先用 \`400 ÷ 等效焦距\` 估算秒数，再看试拍结果。

\`\`\`python
def exposure(focal_mm, crop=1):
    return round(400 / (focal_mm * crop), 1)

print(exposure(24))  # 16.7
\`\`\`

> 星星拖成短线时，先缩短快门，再调整 ISO。`;

const twinkle = `## 是大气在“抖动”

不同温度的空气不断流动，光穿过时，方向也在细微变化。远处的恒星看起来只有一个点，亮度忽明忽暗，就像在眨眼。

**可以试试这样观察**

1. 找一颗靠近地平线的亮星。
2. 再找一颗接近头顶的星，比较它们闪烁的幅度。

低处的星光穿过更厚的大气，通常闪得更厉害。`;

export function previewTopics() {
  return [
    ['普通相机怎么拍星空？给我一份参数表和计算曝光时间的代码。', photo],
    ['为什么星星会眨眼？', twinkle],
  ].map(([question, answer]) => ({
    messages: [{role: 'user', text: question}, {role: 'assistant', text: answer}],
  }));
}

export async function previewReply({messages}) {
  await new Promise(resolve => setTimeout(resolve, 650));
  const prompt = messages.at(-1).text;
  if (/眨眼|闪烁/.test(prompt)) return twinkle;
  if (/星空|拍照|曝光|表格|代码|图片|示例|markdown/i.test(prompt)) return photo;
  return '这里是本地预览，尚未连接网页版 Gemini。试试问“怎么拍星空？”，可以查看图片、参数表和代码示例。';
}
