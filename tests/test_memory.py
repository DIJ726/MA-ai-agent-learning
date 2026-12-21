'''memory.py 单元测试：短期滑动窗口 / 长期事实召回与落盘 / AgentMemory 门面。'''
from __future__ import annotations

from memory import AgentMemory, LongTermMemory, ShortTermMemory


def test_short_term_keeps_recent_turns_only():
    mem = ShortTermMemory(max_turns=2)
    for i in range(1, 4):
        mem.add_user('问' + str(i))
        mem.add_assistant('答' + str(i))
    assert len(mem) == 6
    messages = mem.to_messages()
    assert len(messages) == 4
    assert messages[0] == {'role': 'user', 'content': '问2'}
    assert messages[-1] == {'role': 'assistant', 'content': '答3'}
    assert messages[0]['role'] == 'user'


def test_short_term_ignores_blank_content():
    mem = ShortTermMemory(max_turns=3)
    mem.add_user('   ')
    mem.add_assistant('')
    assert len(mem) == 0


def test_short_term_drops_leading_assistant_after_trim():
    # 窗口截断后若首条落在 assistant 上（如 user1 / assistant1 / user2 只留最近 2 条），应丢掉它
    mem = ShortTermMemory(max_turns=1)
    mem.add_user('问1')
    mem.add_assistant('答1')
    mem.add_user('问2')
    messages = mem.to_messages()
    assert messages == [{'role': 'user', 'content': '问2'}], messages


def test_long_term_save_search_forget():
    lt = LongTermMemory()
    assert lt.save('') == ''
    assert lt.save('   ') == ''
    entry_id = lt.save('用户偏好深色主题', tags=['偏好'])
    assert entry_id == 'mem-0001'
    hits = lt.search('深色主题')
    assert hits and hits[0][0] == entry_id
    assert hits[0][2] > 0
    assert '深色主题' in lt.recall_text('深色主题')
    assert lt.get(entry_id).content == '用户偏好深色主题'
    assert lt.forget(entry_id) is True
    assert lt.forget(entry_id) is False
    assert len(lt) == 0


def test_long_term_search_no_hit_returns_empty():
    lt = LongTermMemory()
    lt.save('用户偏好深色主题')
    assert lt.search('zzzz') == []
    assert lt.recall_text('zzzz') == ''


def test_long_term_persists_to_json(tmp_path):
    store = tmp_path / 'mem.json'
    lt = LongTermMemory(store_path=store)
    lt.save('订单默认按最近时间倒序', tags=['订单'])
    assert store.exists()
    reloaded = LongTermMemory(store_path=store)
    assert len(reloaded) == 1
    hits = reloaded.search('订单倒序')
    assert hits and hits[0][1].content == '订单默认按最近时间倒序'


def test_agent_memory_facade():
    agent_mem = AgentMemory(short_max_turns=2)
    agent_mem.remember_conversation('K87 多少钱', '329 元')
    agent_mem.remember_fact('用户是左撇子，偏好对称鼠标', tags=['偏好'])
    assert len(agent_mem.short) == 2
    assert '左撇子' in agent_mem.recall_relevant('用户偏好什么鼠标')
    agent_mem.clear()
    assert len(agent_mem.short) == 0 and len(agent_mem.long) == 0
