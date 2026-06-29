#!/usr/bin/env python3
"""A股箱体突破选股系统 命令行入口。

对人与其他 Agent 提供统一入口。约定（见 agent_contract.md）：
- stdout 只输出一段 JSON（机器可读结果）。
- 所有日志、进度、提示走 stderr，避免污染 JSON。
- 通过退出码区分成功 / 数据不可用 / 参数错误 / 部分失败 / 内部错误。

update / screen / report 均已落地：update 增量更新数据并质检，screen 按策略分步选股
并落盘运行结果，report 把某次运行结果渲染成汇总页与个股详情图。
"""
import argparse
import json
import logging
import sys
from datetime import datetime, timezone

# ---- 退出码（与 agent_contract.md 保持一致）----
EXIT_OK = 0              # 成功
EXIT_USAGE = 2          # 参数/用法错误（argparse 默认）
EXIT_NOT_IMPLEMENTED = 10  # 该命令尚未实现（当前阶段未完成）
EXIT_DATA_UNAVAILABLE = 20  # 数据源不可用 / 无可用数据
EXIT_INVALID_INPUT = 30    # 输入参数非法（如日期格式错误）
EXIT_PARTIAL = 40          # 部分成功（部分股票/步骤失败）
EXIT_INTERNAL = 50         # 未预期的内部错误

logger = logging.getLogger("ashare")


def setup_logging(verbose: bool) -> None:
    """日志统一输出到 stderr，保证 stdout 干净。"""
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def emit(payload: dict, exit_code: int) -> int:
    """把结果作为单段 JSON 写到 stdout，返回退出码。"""
    payload.setdefault("generated_at", datetime.now(timezone.utc).isoformat())
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    sys.stdout.flush()
    return exit_code


def _not_implemented(command: str, phase: str) -> int:
    logger.warning("命令 %s 尚未实现，计划在阶段 %s 落地", command, phase)
    return emit(
        {
            "status": "not_implemented",
            "command": command,
            "planned_phase": phase,
            "message": f"命令 '{command}' 将在阶段 {phase} 实现",
        },
        EXIT_NOT_IMPLEMENTED,
    )


def cmd_update(args: argparse.Namespace) -> int:
    """更新数据并产出质量报告（D6 落地：日线增量 + 概念当日榜 + 质检报告 + 快照）。"""
    from config_loader import load_settings
    from data.providers.base import ProviderError
    from data.updater import run_update

    settings = load_settings()
    # --source 仅作本次临时覆盖；不传则用 config 的 data.source（配置驱动，不自动换源）
    if getattr(args, "source", None):
        settings.setdefault("data", {})["source"] = args.source

    try:
        result = run_update(settings)
    except ProviderError as exc:
        logger.error("数据源不可用：%s", exc)
        return emit(
            {"status": "error", "error": {"code": "data_unavailable", "message": str(exc)}},
            EXIT_DATA_UNAVAILABLE,
        )

    status = result.get("status")
    exit_code = EXIT_PARTIAL if status == "partial" else EXIT_OK
    return emit(result, exit_code)


def cmd_screen(args: argparse.Namespace) -> int:
    """运行策略选股，输出标准 JSON（S1 落地）。"""
    from config_loader import load_settings
    from data.providers.base import ProviderError
    from screener.pipeline import run_screen

    settings = load_settings()
    try:
        result = run_screen(
            settings,
            strategy_name=args.strategy,
            signal_date=args.date,
        )
    except ValueError as exc:
        logger.error("screen 参数非法：%s", exc)
        return emit(
            {"status": "error", "error": {"code": "invalid_input", "message": str(exc)}},
            EXIT_INVALID_INPUT,
        )
    except ProviderError as exc:
        logger.error("概念数据源不可用：%s", exc)
        return emit(
            {"status": "error", "error": {"code": "data_unavailable", "message": str(exc)}},
            EXIT_DATA_UNAVAILABLE,
        )
    return emit(result, EXIT_OK)


def cmd_report(args: argparse.Namespace) -> int:
    """根据某次运行生成 HTML 报告（R1 落地）。"""
    from config_loader import load_settings
    from data.store import ParquetStore
    from report.html_report import write_report

    settings = load_settings()
    store = ParquetStore(paths=settings.get("paths"))

    run_id = args.run_id
    if run_id in (None, "", "latest"):
        run_id = store.latest_run_id()
        if not run_id:
            logger.error("没有可用的 run 结果")
            return emit(
                {"status": "error", "error": {"code": "invalid_input", "message": "没有可用的 run 结果，请先执行 screen"}},
                EXIT_INVALID_INPUT,
            )

    try:
        run = store.read_run_result(run_id)
    except (FileNotFoundError, ValueError) as exc:
        logger.error("run 结果不存在：%s", exc)
        return emit(
            {"status": "error", "error": {"code": "invalid_input", "message": str(exc)}},
            EXIT_INVALID_INPUT,
        )

    strategy_cfg = (settings.get("strategy") or {}).get(run.get("strategy"), {})
    ma_windows = tuple(strategy_cfg.get("ma_windows", (5, 10, 20)))

    reports_rel = (settings.get("paths") or {}).get("reports", "reports/latest")
    out_dir = store.root / reports_rel

    result = write_report(run, out_dir, store=store, ma_windows=ma_windows)

    return emit(
        {
            "status": "ok",
            "command": "report",
            "run_id": run_id,
            "strategy": run.get("strategy"),
            "signal_date": run.get("signal_date"),
            "index": str(result["index"]),
            "detail_count": len(result["details"]),
            "details": {code: str(p) for code, p in result["details"].items()},
        },
        EXIT_OK,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="A股箱体突破选股系统：数据更新 / 策略选股 / 报告生成",
    )
    parser.add_argument("--verbose", action="store_true", help="输出调试日志到 stderr")
    sub = parser.add_subparsers(dest="command", metavar="{update,screen,report}")

    p_update = sub.add_parser("update", help="更新行情与概念数据并做质量检查")
    p_update.add_argument(
        "--source",
        default=None,
        help="可选：本次临时覆盖数据源；不传则用 config 的 data.source",
    )
    p_update.set_defaults(func=cmd_update)

    p_screen = sub.add_parser("screen", help="运行策略选股")
    p_screen.add_argument("--strategy", default="box_breakout", help="策略名（默认 box_breakout）")
    p_screen.add_argument("--date", help="选股日期 YYYY-MM-DD，默认最近交易日")
    p_screen.add_argument("--format", choices=["json"], default="json", help="输出格式")
    p_screen.set_defaults(func=cmd_screen)

    p_report = sub.add_parser("report", help="根据运行结果生成 HTML 报告")
    p_report.add_argument(
        "--run-id",
        default="latest",
        help="screen 运行产生的 run_id；缺省取最近一次运行",
    )
    p_report.set_defaults(func=cmd_report)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(getattr(args, "verbose", False))

    if not getattr(args, "command", None):
        parser.print_help(sys.stderr)
        return emit(
            {
                "status": "error",
                "error": {"code": "no_command", "message": "未指定子命令，可选 update/screen/report"},
            },
            EXIT_USAGE,
        )

    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001
        logger.exception("内部错误")
        return emit(
            {"status": "error", "error": {"code": "internal", "message": str(exc)}},
            EXIT_INTERNAL,
        )


if __name__ == "__main__":
    sys.exit(main())
