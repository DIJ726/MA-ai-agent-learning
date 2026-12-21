'''tools.py 单元测试：计算器求值 / 非法表达式拦截 / 注册表 schema / 错误文本兜底。'''
from __future__ import annotations

import re

from tools import (TOOL_REGISTRY, Tool, execute_tool, get_current_time,
                   list_tool_schemas)


def test_calculator_basic():
    assert execute_tool('calculator', {'expression': '128 * 46 + 750'}) == '6638'


def test_calculator_precedence_and_power():
    assert execute_tool('calculator', {'expression': '(3 + 5) * 2 ** 3'}) == '64'


def test_calculator_float_result_trimmed():
    assert execute_tool('calculator', {'expression': '7 / 2'}) == '3.5'
    assert execute_tool('calculator', {'expression': '4 / 2'}) == '2'


def test_calculator_unary_minus():
    assert execute_tool('calculator', {'expression': '-3 + 10'}) == '7'


def test_calculator_rejects_function_call_and_names():
    for expr in ('abs(-1)', 'a + 1', 'x'):
        out = execute_tool('calculator', {'expression': expr})
        assert out.startswith('计算失败'), out


def test_calculator_division_by_zero_is_text_not_exception():
    out = execute_tool('calculator', {'expression': '1 / 0'})
    assert out.startswith('计算失败'), out


def test_calculator_missing_expression():
    assert execute_tool('calculator', {'expression': '   '}) == '计算失败：缺少 expression 参数。'
    assert execute_tool('calculator', {}) == '计算失败：缺少 expression 参数。'


def test_unknown_tool_returns_hint():
    out = execute_tool('not_a_tool', {})
    assert out.startswith('未知工具: not_a_tool')
    assert 'calculator' in out and 'get_current_time' in out


def test_registry_schema_shape():
    # 注：订单类工具（get_order / list_orders / create_order / recommend_products）会在
    # langgraph_rag_service.default_deps() 时注册进同一个 TOOL_REGISTRY，所以只断言包含关系与顺序稳定。
    assert {'calculator', 'get_current_time'} <= set(TOOL_REGISTRY)
    schemas = list_tool_schemas()
    names = [s['function']['name'] for s in schemas]
    assert names[:2] == ['calculator', 'get_current_time']
    assert [s['function']['name'] for s in schemas] == list(TOOL_REGISTRY)
    for schema in schemas:
        assert schema['type'] == 'function'
        assert isinstance(schema['function']['parameters'], dict)
    calc = TOOL_REGISTRY['calculator']
    assert isinstance(calc, Tool)
    assert calc.parameters['required'] == ['expression']
    assert TOOL_REGISTRY['get_current_time'].parameters == {}


def test_get_current_time_format():
    text = get_current_time({})
    assert re.match('^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} 周[一二三四五六日]$', text), text
