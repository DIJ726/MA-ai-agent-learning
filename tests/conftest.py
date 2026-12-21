'''pytest 公共配置与共享夹具（第 8 周周一 2026-12-21 新增）。

src/ 是扁平模块目录（模块之间是 import rag_retriever 这类顶层绝对导入），
测试从仓库根目录跑 pytest，所以这里把 src/ 插到 sys.path 最前面。
'''
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / 'src'
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


@pytest.fixture(scope='session')
def core_docs():
    '''CORE_DOCS 两份 md 的原文（不扫目录，避免新增语料掀翻断言）。'''
    from rag_retriever import load_core_docs
    return load_core_docs()


@pytest.fixture(scope='session')
def core_index():
    '''CORE_DOCS 的离线哈希索引：整个测试会话只建一次，多个测试文件共用。'''
    from rag_retriever import build_index
    from rag_retriever import load_core_docs
    return build_index(load_core_docs())
