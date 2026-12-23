# -*- coding: utf-8 -*-
"""
工单 33: 爸爸与女儿麦克风双声纹基频识别与家庭角色分类器 (Voiceprint Classifier)
基于自相关 (Autocorrelation) 算法与说话人特征 Profile 匹配，毫秒级自适应判别
遵循 Uncle Bob 低圈复杂度与单一职责原则
"""

import json
import math
import time
from typing import Any, Dict, List, Optional, Tuple, Union
import numpy as np

# 角色特征 Profile 定义
DAD_PROFILE: Dict[str, Any] = {
    "role": "dad",
    "name": "爸爸",
    "f0_range": (85.0, 155.0),
    "f0_target": 120.0,
    "confidence_threshold": 0.68,
    "prompt": "[说话人: 爸爸, 采用严谨利落、高情商极客助手口吻]",
}

DAUGHTER_PROFILE: Dict[str, Any] = {
    "role": "daughter",
    "name": "女儿",
    "f0_range": (250.0, 450.0),
    "f0_target": 320.0,
    "confidence_threshold": 0.68,
    "prompt": "[说话人: 女儿, 采用温暖宠溺、充满童趣童心的大姐姐口吻，多用鼓励与生动故事讲授百科]",
}


def cosine_similarity(v1: Union[List[float], np.ndarray], v2: Union[List[float], np.ndarray]) -> float:
    """计算两组特征向量的余弦相似度"""
    if len(v1) == 0 or len(v2) == 0 or len(v1) != len(v2):
        return 0.0
    a = np.asarray(v1, dtype=np.float64)
    b = np.asarray(v2, dtype=np.float64)
    norm_prod = float(np.linalg.norm(a) * np.linalg.norm(b))
    if norm_prod <= 0.0:
        return 0.0
    val = float(np.dot(a, b) / norm_prod)
    return max(-1.0, min(1.0, val))


class VoiceprintState:
    """声纹识别不可变状态模型"""

    def __init__(
        self,
        role: str = "unknown",
        f0: float = 0.0,
        confidence: float = 0.0,
        energy: float = -100.0,
        prompt_inject: str = "",
        timestamp: Optional[float] = None,
    ) -> None:
        self.role = str(role)
        self.f0 = round(float(f0), 1)
        self.confidence = round(float(confidence), 3)
        self.energy = round(float(energy), 1)
        self.prompt_inject = str(prompt_inject)
        self.timestamp = time.time() if timestamp is None else float(timestamp)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "voiceprint",
            "role": self.role,
            "f0": self.f0,
            "confidence": self.confidence,
            "energy": self.energy,
            "prompt_inject": self.prompt_inject,
            "timestamp": self.timestamp,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


def _preprocess_audio(audio: Optional[np.ndarray]) -> Optional[np.ndarray]:
    """单声道归一化与微弱底噪过滤"""
    if audio is None or len(audio) == 0:
        return None
    samples = audio.astype(np.float64)
    if samples.ndim > 1:
        samples = samples[:, 0]
    rms = float(np.sqrt(np.mean(samples ** 2)))
    if rms < 100.0:
        return None
    return samples - np.mean(samples)


def _compute_autocorr_array(samples: np.ndarray, sample_rate: int) -> Tuple[Optional[np.ndarray], int]:
    """计算滞后搜索区间的归一化自相关序列"""
    min_lag = int(sample_rate / 550.0)
    max_lag = int(sample_rate / 70.0)
    if len(samples) < max_lag * 2:
        return None, min_lag

    w_len = len(samples) - max_lag
    x0 = samples[:w_len]
    energy_0 = float(np.sum(x0 ** 2))
    if energy_0 <= 0.0:
        return None, min_lag

    corr = np.zeros(max_lag - min_lag + 1, dtype=np.float64)
    for i, lag in enumerate(range(min_lag, max_lag + 1)):
        x_lag = samples[lag : lag + w_len]
        energy_lag = float(np.sum(x_lag ** 2))
        if energy_lag > 0.0:
            corr[i] = float(np.sum(x0 * x_lag) / np.sqrt(energy_0 * energy_lag))
    return corr, min_lag


def _pick_first_prominent_peak(corr: np.ndarray) -> Tuple[int, float]:
    """选取自相关序列中大于阈值的第一个局部显著峰 (消除八度/倍频跳跃)"""
    peaks: List[Tuple[int, float]] = []
    for i in range(1, len(corr) - 1):
        if corr[i] > corr[i - 1] and corr[i] > corr[i + 1]:
            peaks.append((i, float(corr[i])))

    if not peaks:
        best_i = int(np.argmax(corr))
        return best_i, float(corr[best_i])

    global_max = max(p[1] for p in peaks)
    threshold = max(0.40, global_max * 0.80)
    for idx, val in peaks:
        if val >= threshold:
            return idx, val
    fallback = int(np.argmax(corr))
    return fallback, float(corr[fallback])


def _refine_lag(corr: np.ndarray, best_idx: int) -> float:
    """利用抛物线三点插值精细化滞后点"""
    fine_lag = float(best_idx)
    if 0 < best_idx < len(corr) - 1:
        alpha, beta, gamma = corr[best_idx - 1], corr[best_idx], corr[best_idx + 1]
        denom = 2.0 * (2.0 * beta - alpha - gamma)
        if abs(denom) > 1e-6:
            fine_lag += float(alpha - gamma) / denom
    return fine_lag


class VoiceprintClassifier:
    """端侧轻量麦克风基频与声纹分类器"""

    def __init__(self, hold_duration: float = 2.0) -> None:
        self.hold_duration = float(hold_duration)
        self._last_state: VoiceprintState = VoiceprintState()
        self._last_active_time: float = 0.0

    def detect_pitch(self, audio: Optional[np.ndarray], sample_rate: int = 16000) -> Tuple[float, float]:
        """从音频样本中提取基频与置信度"""
        samples = _preprocess_audio(audio)
        if samples is None:
            return 0.0, 0.0

        corr, min_lag = _compute_autocorr_array(samples, sample_rate)
        if corr is None:
            return 0.0, 0.0

        best_idx, max_corr = _pick_first_prominent_peak(corr)
        fine_lag = min_lag + _refine_lag(corr, best_idx)
        if fine_lag <= 0.0:
            return 0.0, 0.0

        f0 = sample_rate / fine_lag
        confidence = max(0.0, min(1.0, max_corr))
        return round(float(f0), 1), round(confidence, 3)

    def _match_profile(self, f0: float, conf: float, energy: float, now: float) -> Optional[VoiceprintState]:
        """匹配爸爸或女儿特征 Profile"""
        if DAD_PROFILE["f0_range"][0] <= f0 <= DAD_PROFILE["f0_range"][1] and conf >= DAD_PROFILE["confidence_threshold"]:
            return VoiceprintState("dad", f0, conf, energy, DAD_PROFILE["prompt"], now)
        if DAUGHTER_PROFILE["f0_range"][0] <= f0 <= DAUGHTER_PROFILE["f0_range"][1] and conf >= DAUGHTER_PROFILE["confidence_threshold"]:
            return VoiceprintState("daughter", f0, conf, energy, DAUGHTER_PROFILE["prompt"], now)
        return None

    def classify_audio(self, audio: Optional[np.ndarray], sample_rate: int = 16000) -> VoiceprintState:
        """输入音频帧，分类说话人身份并返回 VoiceprintState"""
        f0, conf = self.detect_pitch(audio, sample_rate=sample_rate)
        now = time.time()
        energy = -100.0
        if audio is not None and len(audio) > 0:
            rms = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
            energy = 20.0 * math.log10(rms / 32768.0) if rms > 0 else -100.0

        matched = self._match_profile(f0, conf, energy, now)
        if matched is not None:
            self._last_state = matched
            self._last_active_time = now
            return matched

        if self._last_state.role in ("dad", "daughter") and (now - self._last_active_time) <= self.hold_duration:
            decayed = max(0.5, self._last_state.confidence * 0.95)
            return VoiceprintState(self._last_state.role, self._last_state.f0, decayed, energy, self._last_state.prompt_inject, now)

        return VoiceprintState("unknown", f0, conf, energy, "", now)
