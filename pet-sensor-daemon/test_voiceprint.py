# -*- coding: utf-8 -*-
"""
工单 33: 爸爸与女儿麦克风双声纹识别与双模态角色自适应自动化单测套件
"""

import json
import math
import unittest
import numpy as np

from voiceprint import (
    VoiceprintState,
    VoiceprintClassifier,
    DAD_PROFILE,
    DAUGHTER_PROFILE,
    cosine_similarity,
)
from proximity_broadcaster import ProximityBroadcaster


def generate_tone(freq: float, duration: float = 0.2, sample_rate: int = 16000, harmonics: bool = True) -> np.ndarray:
    """生成测试用纯音或带泛音的语音模拟信号"""
    t = np.linspace(0, duration, int(sample_rate * duration), endpoint=False)
    # 基频
    signal = 0.6 * np.sin(2 * np.pi * freq * t)
    if harmonics:
        # 谐波泛音
        signal += 0.25 * np.sin(2 * np.pi * 2 * freq * t)
        signal += 0.15 * np.sin(2 * np.pi * 3 * freq * t)
    # 转换为 int16 PCM
    return (signal * 32767 * 0.7).astype(np.int16)


class TestVoiceprintState(unittest.TestCase):
    """VoiceprintState 数据模型契约测试"""

    def test_default_values(self):
        state = VoiceprintState()
        self.assertEqual(state.role, "unknown")
        self.assertEqual(state.f0, 0.0)
        self.assertEqual(state.confidence, 0.0)
        self.assertNotIn("严谨", state.prompt_inject)
        self.assertIsInstance(state.timestamp, float)

    def test_dad_state_serialization(self):
        state = VoiceprintState(
            role="dad",
            f0=125.5,
            confidence=0.92,
            energy=-24.5,
            prompt_inject="[说话人: 爸爸, 采用严谨利落、高情商极客助手口吻]",
        )
        d = state.to_dict()
        self.assertEqual(d["type"], "voiceprint")
        self.assertEqual(d["role"], "dad")
        self.assertEqual(d["f0"], 125.5)
        self.assertEqual(d["confidence"], 0.92)
        self.assertIn("爸爸", d["prompt_inject"])

        raw_json = state.to_json()
        loaded = json.loads(raw_json)
        self.assertEqual(loaded["role"], "dad")
        self.assertEqual(loaded["f0"], 125.5)

    def test_daughter_state_serialization(self):
        state = VoiceprintState(
            role="daughter",
            f0=330.0,
            confidence=0.95,
            energy=-18.2,
            prompt_inject="[说话人: 女儿, 采用温暖宠溺、充满童趣童心的大姐姐口吻]",
        )
        d = state.to_dict()
        self.assertEqual(d["role"], "daughter")
        self.assertIn("女儿", d["prompt_inject"])


class TestVoiceprintClassifier(unittest.TestCase):
    """自相关基频检测与角色分类器算法测试"""

    def setUp(self):
        self.classifier = VoiceprintClassifier()

    def test_cosine_similarity(self):
        v1 = [1.0, 2.0, 3.0]
        v2 = [1.0, 2.0, 3.0]
        self.assertAlmostEqual(cosine_similarity(v1, v2), 1.0, places=3)

        v3 = [1.0, 0.0, 0.0]
        v4 = [0.0, 1.0, 0.0]
        self.assertAlmostEqual(cosine_similarity(v3, v4), 0.0, places=3)

        # 空向量边界防御
        self.assertEqual(cosine_similarity([], []), 0.0)
        self.assertEqual(cosine_similarity([0.0, 0.0], [0.0, 0.0]), 0.0)

    def test_pitch_detection_dad_120hz(self):
        """爸爸 120Hz 沉稳男声低频信号检测"""
        audio = generate_tone(freq=120.0, duration=0.2, sample_rate=16000)
        f0, confidence = self.classifier.detect_pitch(audio, sample_rate=16000)
        self.assertTrue(110.0 <= f0 <= 130.0)
        self.assertTrue(confidence >= 0.75)

    def test_pitch_detection_daughter_320hz(self):
        """女儿 320Hz 清脆女童高频信号检测"""
        audio = generate_tone(freq=320.0, duration=0.2, sample_rate=16000)
        f0, confidence = self.classifier.detect_pitch(audio, sample_rate=16000)
        self.assertTrue(305.0 <= f0 <= 335.0)
        self.assertTrue(confidence >= 0.75)

    def test_pitch_detection_silence(self):
        """静音全零音频样本检测"""
        audio = np.zeros(3200, dtype=np.int16)
        f0, confidence = self.classifier.detect_pitch(audio, sample_rate=16000)
        self.assertEqual(f0, 0.0)
        self.assertEqual(confidence, 0.0)

    def test_pitch_detection_noise(self):
        """随机白噪声不可误检为爸爸或女儿"""
        np.random.seed(42)
        noise = (np.random.uniform(-0.1, 0.1, 3200) * 32767).astype(np.int16)
        f0, confidence = self.classifier.detect_pitch(noise, sample_rate=16000)
        self.assertTrue(confidence < 0.65 or (f0 not in DAD_PROFILE["f0_range"] and f0 not in DAUGHTER_PROFILE["f0_range"]))

    def test_classify_dad_voice(self):
        """测试完整分类器分类爸爸声音"""
        audio = generate_tone(freq=115.0, duration=0.25, sample_rate=16000)
        state = self.classifier.classify_audio(audio, sample_rate=16000)
        self.assertEqual(state.role, "dad")
        self.assertTrue(85.0 <= state.f0 <= 155.0)
        self.assertTrue(state.confidence >= 0.7)
        self.assertIn("爸爸", state.prompt_inject)

    def test_classify_daughter_voice(self):
        """测试完整分类器分类女儿声音"""
        audio = generate_tone(freq=310.0, duration=0.25, sample_rate=16000)
        state = self.classifier.classify_audio(audio, sample_rate=16000)
        self.assertEqual(state.role, "daughter")
        self.assertTrue(250.0 <= state.f0 <= 450.0)
        self.assertTrue(state.confidence >= 0.7)
        self.assertIn("女儿", state.prompt_inject)

    def test_f0_batch_classification_accuracy_gt_95_percent(self):
        """Ticket 44 AC 1: 批量测试爸爸低频 (85~155Hz) 与女儿高频 (250~450Hz) 初筛准确率 > 95%"""
        dad_freqs = [88.0, 95.0, 105.0, 115.0, 120.0, 125.0, 135.0, 145.0, 150.0]
        daughter_freqs = [255.0, 270.0, 290.0, 310.0, 330.0, 360.0, 390.0, 420.0, 440.0]

        total_samples = 0
        correct_samples = 0

        # 测试爸爸低频区间
        for freq in dad_freqs:
            total_samples += 1
            audio = generate_tone(freq=freq, duration=0.25, sample_rate=16000, harmonics=True)
            classifier = VoiceprintClassifier()
            state = classifier.classify_audio(audio, sample_rate=16000)
            if state.role == "dad" and 85.0 <= state.f0 <= 155.0:
                correct_samples += 1

        # 测试女儿高频区间
        for freq in daughter_freqs:
            total_samples += 1
            audio = generate_tone(freq=freq, duration=0.25, sample_rate=16000, harmonics=True)
            classifier = VoiceprintClassifier()
            state = classifier.classify_audio(audio, sample_rate=16000)
            if state.role == "daughter" and 250.0 <= state.f0 <= 450.0:
                correct_samples += 1

        accuracy = correct_samples / total_samples
        self.assertGreater(accuracy, 0.95, f"双声纹初筛分类准确率应 > 95%，实际为 {accuracy * 100:.1f}% ({correct_samples}/{total_samples})")

    def test_temporal_smoothing_and_hold(self):
        """测试平滑与状态保持特性"""
        classifier = VoiceprintClassifier(hold_duration=1.5)
        dad_audio = generate_tone(freq=125.0, duration=0.1, sample_rate=16000)
        silence = np.zeros(1600, dtype=np.int16)

        # 1. 喂入爸爸声音
        s1 = classifier.classify_audio(dad_audio, sample_rate=16000)
        self.assertEqual(s1.role, "dad")

        # 2. 紧接着短暂停顿静音，由于 hold 机制仍保留上一有效角色
        s2 = classifier.classify_audio(silence, sample_rate=16000)
        self.assertEqual(s2.role, "dad")
        self.assertTrue(s2.confidence >= 0.5)


class TestBroadcasterVoiceprintIntegration(unittest.TestCase):
    """ProximityBroadcaster 声纹广播与 REST API 集成测试"""

    def test_broadcaster_voiceprint_state_and_rest(self):
        broadcaster = ProximityBroadcaster(host="127.0.0.1", port=0)
        self.assertEqual(broadcaster.get_voiceprint_state()["role"], "unknown")

        # 1. 发布 VoiceprintState 实例
        dad_state = VoiceprintState(
            role="dad",
            f0=120.0,
            confidence=0.88,
            energy=-22.0,
            prompt_inject="[说话人: 爸爸, 采用严谨利落、高情商极客助手口吻]",
        )
        broadcaster.publish_voiceprint(dad_state)
        cur = broadcaster.get_voiceprint_state()
        self.assertEqual(cur["role"], "dad")
        self.assertEqual(cur["f0"], 120.0)
        self.assertIn("爸爸", cur["prompt_inject"])

        # 2. 发布 dict 字典载荷 (覆盖 publish_voiceprint 的 dict 分支)
        daughter_dict = {
            "role": "daughter",
            "f0": 325.0,
            "confidence": 0.94,
            "energy": -19.5,
            "prompt_inject": "[说话人: 女儿, 采用温暖宠溺口吻]",
        }
        broadcaster.publish_voiceprint(daughter_dict)
        cur = broadcaster.get_voiceprint_state()
        self.assertEqual(cur["role"], "daughter")
        self.assertEqual(cur["f0"], 325.0)


if __name__ == "__main__":
    unittest.main()
