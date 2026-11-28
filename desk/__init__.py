"""口岸首站服务台值班工具。

把窗口说明（guides）、旅客留言（requests）和值班交接簿（handoffs）
读入同一份值班视图：逐人识别实际要办的服务、能从留言确认的前置条件、
仍待本人确认的事实，以及各窗口需要接收的最小信息。

只使用 Python 3.11 标准库，资料按 UTF-8 逐行 JSON 读取。
"""

from .materials import MaterialError, load_materials
from .intake import build_briefing, render_briefing
from .handoff import review_handoffs, render_handoffs

__all__ = [
    "load_materials",
    "MaterialError",
    "build_briefing",
    "render_briefing",
    "review_handoffs",
    "render_handoffs",
]
