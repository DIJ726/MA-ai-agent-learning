'''min_agent.py 单元测试：ReAct 输出解析（动作轮 / 终止轮 / 参数异常降级）。'''
from __future__ import annotations

import json

from min_agent import ReActStep, parse_react_step

NL = chr(10)


def test_parse_action_round():
    text = NL.join([
        'Thought: 需要先算乘积，心算容易错，应该调用计算器。',
        'Action: calculator',
        'Action Input: ' + json.dumps({'expression': '128 * 46'}),
    ])
    step = parse_react_step(text)
    assert isinstance(step, ReActStep)
    assert step.action == 'calculator'
    assert step.action_input == {'expression': '128 * 46'}
    assert step.final_answer is None
    assert not step.is_final
    assert '心算容易错' in step.thought


def test_parse_final_answer_round():
    text = NL.join([
        'Thought: 结果 6638 已确认，可以回答。',
        'Final Answer: 128 × 46 + 750 = 6638。',
    ])
    step = parse_react_step(text)
    assert step.is_final
    assert '6638' in step.final_answer
    assert step.action is None


def test_parse_action_input_with_trailing_thought():
    text = NL.join([
        'Thought: 先算乘积。',
        'Action: calculator',
        'Action Input: ' + json.dumps({'expression': '128 * 46'}),
        '',
        'Thought: 拿到结果后继续下一步。',
    ])
    step = parse_react_step(text)
    assert step.action_input == {'expression': '128 * 46'}


def test_parse_bad_action_input_degrades_to_raw():
    text = NL.join([
        'Thought: 试试看。',
        'Action: calculator',
        'Action Input: expression=128*46',
    ])
    step = parse_react_step(text)
    assert step.action == 'calculator'
    assert '_raw' in step.action_input


def test_parse_garbage_does_not_raise():
    step = parse_react_step('完全不是 ReAct 格式的一段话')
    assert step.action is None and step.final_answer is None
    assert not step.is_final
    assert step.raw == '完全不是 ReAct 格式的一段话'


def test_parse_empty_text():
    step = parse_react_step('')
    assert step.action is None and step.thought is None and step.raw == ''
