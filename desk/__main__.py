"""值班命令行。

用法（在项目根目录）：

    python3 -m desk              # 全部留言与回执
    python3 -m desk r1           # 单条留言
    python3 -m desk --handoffs   # 只看回执复核
"""

from __future__ import annotations

import argparse
import sys

from .handoff import render_handoffs, review_handoffs
from .intake import build_briefing, render_briefing
from .materials import MaterialError, load_materials


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m desk",
        description="口岸首站服务台值班工具：按人核对所需服务、前置条件与窗口转介。",
    )
    parser.add_argument("requests", nargs="*", help="留言编号；留空表示全部")
    parser.add_argument("--handoffs", action="store_true", help="只显示回执复核")
    parser.add_argument("--root", default=".", help="项目根目录，默认当前目录")
    args = parser.parse_args(argv)

    try:
        materials = load_materials(args.root)
    except (MaterialError, OSError) as exc:
        print(f"资料读取失败：{exc}", file=sys.stderr)
        return 2

    if not args.handoffs:
        targets = args.requests or list(materials.requests)
        chunks = []
        for request_id in targets:
            try:
                briefing = build_briefing(materials, request_id)
            except KeyError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            chunks.append(render_briefing(briefing))
        print("\n\n".join(chunks))

    if args.handoffs or not args.requests:
        if not args.handoffs:
            print("\n" + "=" * 72 + "\n")
        print(render_handoffs(review_handoffs(materials)))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
