from __future__ import annotations

from src.tools.code import code_interpreter
from src.tools.base import ToolError


def test_code_interpreter_blocks_imports_filesystem_and_network() -> None:
    assert isinstance(code_interpreter("import os"), ToolError)
    assert isinstance(code_interpreter("open('secret.txt').read()"), ToolError)
    assert isinstance(code_interpreter("import socket\nprint(socket.gethostname())"), ToolError)
