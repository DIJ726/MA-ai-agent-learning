'''token_cost.py 单元测试：本地 token 粗估与 qwen-plus 费用折算（纯计算，不发请求）。'''
from __future__ import annotations

import pytest

from token_cost import calculate_cost, estimate_tokens


def test_estimate_tokens_empty():
    assert estimate_tokens('') == 0


def test_estimate_tokens_chinese():
    # 2 个汉字 * 1.5 = 3.0 -> 3
    assert estimate_tokens('你好') == 3


def test_estimate_tokens_english_words_characterization():
    # 固定 W1 实现的实际口径（characterization 测试，不改逻辑）：
    # other = len(text) - 汉字数 - len(findall([a-zA-Z0-9]+)) = 11 - 0 - 2 = 9，
    # 这里 findall 返回的是匹配次数而不是字符总数，英文被多算一遍；结果 2*1.3 + 9*0.5 = 7.1 -> 7。
    # 对中文为主的问题影响小；英文长文本会偏高，属已知口径问题（见 2026-12-21 笔记）。
    assert estimate_tokens('hello world') == 7


def test_estimate_tokens_monotonic():
    short = estimate_tokens('大模型')
    long = estimate_tokens('大模型大模型大模型大模型')
    assert long > short > 0


def test_calculate_cost_rates():
    cost = calculate_cost(1000, 1000)
    assert cost['input_cost'] == pytest.approx(0.0008)
    assert cost['output_cost'] == pytest.approx(0.002)
    assert cost['total_cost'] == pytest.approx(0.0028)
    assert cost['per_1k_input'] == 0.0008
    assert cost['per_1k_output'] == 0.002


def test_calculate_cost_zero_tokens():
    cost = calculate_cost(0, 0)
    assert cost['total_cost'] == 0
