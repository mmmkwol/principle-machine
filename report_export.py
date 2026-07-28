"""Pure Markdown report builder shared by the desktop UI and tests."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import shutil


def build_judgment_audit_entry(*, kind: str, translation: str = "",
                               calculation: str = "", rendering: str = "",
                               supplement: str = "",
                               recorded_at: datetime | None = None) -> str:
    """Build one immutable interaction entry for later Markdown export."""
    recorded_at = recorded_at or datetime.now()
    lines = [
        f"### {kind} · {recorded_at.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        f"- 本轮补充条件：{supplement or '（无）'}",
    ]
    for title, content in (
        ("翻译层", translation),
        ("计算层", calculation),
        ("渲染层", rendering),
    ):
        lines.extend([
            "",
            f"#### {title}",
            "",
            "```text",
            content or "（无）",
            "```",
        ])
    return "\n".join(lines)


_LOCAL_BACKTICK_PATH = re.compile(
    r"`(?:[A-Za-z]:\\|/)[^`\r\n]+`"
)


def _sanitize_local_paths(text: str) -> str:
    """Remove machine-specific absolute paths from publishable evidence."""
    return _LOCAL_BACKTICK_PATH.sub("`本地临时文件（已打包）`", str(text))


def package_visualization_assets(report_path, *, plot_assets=None,
                                 animation_records=None,
                                 visualization_history=None,
                                 simulation_session=None) -> dict:
    """Package visual and structured simulation evidence beside the MD."""
    report_path = Path(report_path)
    plots = [
        item for item in (plot_assets or [])
        if isinstance(item, dict) and Path(item.get("path", "")).is_file()
    ]
    animations = [
        item for item in (animation_records or [])
        if isinstance(item, dict) and Path(item.get("path", "")).is_file()
    ]
    history = [
        _sanitize_local_paths(item)
        for item in (visualization_history or [])
    ]
    has_simulation_session = isinstance(simulation_session, dict)
    if not plots and not animations and not has_simulation_session:
        return {
            "markdown": "\n".join(history) if history else "（未生成可视化资产）",
            "asset_dir": None,
            "files": [],
        }

    asset_dir = report_path.parent / f"{report_path.stem}_assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    files = []
    lines = []
    if plots or animations:
        source = next(
            (item.get("source") for item in reversed(plots + animations)
             if item.get("source")),
            "未知",
        )
        total_time = next(
            (item.get("total_time") for item in reversed(plots + animations)
             if item.get("total_time") is not None),
            None,
        )
        lines.append(f"- 数据源：{source}")
        if total_time is not None:
            lines.append(f"- 时间轴总时长：{total_time} s")

    if plots:
        lines.append("- 时间轴图表：")
        for index, item in enumerate(plots, 1):
            safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(item.get("name") or f"plot_{index}"))
            destination = asset_dir / f"{index:02d}_{safe_name}.png"
            shutil.copy2(item["path"], destination)
            relative = f"{asset_dir.name}/{destination.name}"
            lines.append(f"  - [{item.get('name', safe_name)}]({relative})")
            files.append(str(destination))

    if animations:
        lines.append("- 3D 动画：")
        for index, item in enumerate(animations, 1):
            source_path = Path(item["path"])
            suffix = source_path.suffix.lower() if source_path.suffix else ".gif"
            destination = asset_dir / f"animation_{index:02d}{suffix}"
            shutil.copy2(source_path, destination)
            relative = f"{asset_dir.name}/{destination.name}"
            size = destination.stat().st_size
            generated_at = item.get("generated_at", "时间未知")
            lines.append(
                f"  - [动画 {index}]({relative})"
                f"（{size} bytes，生成于 {generated_at}）"
            )
            files.append(str(destination))

    if has_simulation_session:
        destination = asset_dir / "simulation_session.json"
        destination.write_text(
            json.dumps(simulation_session, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        relative = f"{asset_dir.name}/{destination.name}"
        active_branch = simulation_session.get("active_branch")
        branch_records = simulation_session.get("branch_records", {})
        active_record = (
            branch_records.get(active_branch, {})
            if isinstance(branch_records, dict) else {}
        )
        branch_graph = simulation_session.get("branch_graph", {})
        lines.extend([
            "- 结构化持续模拟记录：",
            f"  - [完整会话 JSON]({relative})",
            f"  - session_version: `{simulation_session.get('session_version', '未知')}`",
            f"  - session_hash: `{simulation_session.get('session_hash', '未知')}`",
            f"  - source_ir_hash: `{simulation_session.get('source_ir_hash', '未知')}`",
            f"  - active_branch: `{active_branch}`",
            f"  - branch_graph_valid: `{branch_graph.get('valid', False)}`",
            f"  - active_record_hash: `{active_record.get('record_hash', '未知')}`",
            f"  - trace_steps: `{len(active_record.get('trace', []))}`",
            f"  - events: `{len(active_record.get('events', []))}`",
        ])
        files.append(str(destination))

    if history:
        lines.extend(["", "### 可视化生成记录", "", *history])
    return {
        "markdown": "\n".join(lines),
        "asset_dir": str(asset_dir),
        "files": files,
    }


def build_markdown_record(*, question: str = "", supplement: str = "",
                          translation: str = "", calculation: str = "",
                          rendering: str = "", state: str = "",
                          computation_log: str = "", simulation: str = "",
                          simulation_history: list[str] | None = None,
                          judgment_history: list[str] | None = None,
                          visualization: str = "",
                          exported_at: datetime | None = None) -> str:
    exported_at = exported_at or datetime.now()
    history = "\n\n".join(simulation_history or []) or "（无）"
    prior_judgments = "\n\n".join(judgment_history or []) or "（无）"
    sections = [
        ("问题", question),
        ("补充条件", supplement),
        ("判定交互历史（当前结果之前）", prior_judgments),
        ("翻译层", translation),
        ("计算层", calculation),
        ("渲染层", rendering),
        ("状态层", state),
        ("计算日志", computation_log),
        ("持续模拟当前状态", simulation),
        ("持续模拟操作记录", history),
        ("时间轴与 3D 可视化证据", visualization),
    ]
    lines = [
        "# 原理机判定记录",
        "",
        f"> 导出时间：{exported_at.strftime('%Y-%m-%d %H:%M:%S')}",
    ]
    for title, content in sections:
        lines.extend(["", "---", "", f"## {title}", "", content or "（无）"])
    return "\n".join(lines) + "\n"
