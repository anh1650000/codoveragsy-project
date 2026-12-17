"""Vẽ biểu đồ benchmark, ablation, grid search và stress test bằng Matplotlib."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def plot_ablation_comparison(
    ablation_summary: dict[str, Any],
    out_path: Path,
) -> Path | None:
    """Biểu đồ cột nhóm so sánh 3 cấu hình (a), (b), (c) kèm khoảng tin cậy Wilson 95%."""
    configs = [
        ("a_no_verifier", "(a) Không Verifier"),
        ("b_verifier_no_retry", "(b) Verifier, không Retry"),
        ("c_verifier_retry", "(c) Verifier + Retry"),
    ]
    available_splits = [
        split for split in ("dev", "test", "test_seen", "test_unseen")
        if split in ablation_summary.get("splits", {})
    ]
    if not available_splits:
        return None

    # Chọn tối đa 2 split chính (dev, test) hoặc split có sẵn để hiển thị rõ ràng
    plot_splits = [s for s in ("dev", "test") if s in available_splits] or available_splits[:2]
    n_panels = len(plot_splits)

    fig, axes = plt.subplots(1, n_panels, figsize=(7 * n_panels, 5), sharey=True)
    if n_panels == 1:
        axes = [axes]

    metric_specs = [
        ("precision", "Field Precision"),
        ("coverage", "Field Coverage"),
        ("overall", "Overall Match"),
        ("audit_exact", "Audit Exact Match"),
    ]
    colors = ["#94a3b8", "#3b82f6", "#10b981"]

    for ax, split_name in zip(axes, plot_splits):
        split_data = ablation_summary["splits"][split_name]
        x = np.arange(len(metric_specs))
        width = 0.25

        for idx, (cfg_key, cfg_label) in enumerate(configs):
            cfg_res = split_data.get(cfg_key)
            if not cfg_res:
                continue
            fm = cfg_res["field_metrics"]
            dm = cfg_res["doc_metrics"]
            entries = [
                fm["precision"],
                fm["coverage"],
                dm["overall_accuracy"],
                dm["audit_exact_match"],
            ]
            rates = [e["rate"] * 100.0 for e in entries]
            yerr_low = [max(0.0, (e["rate"] - e["ci_low"]) * 100.0) for e in entries]
            yerr_high = [max(0.0, (e["ci_high"] - e["rate"]) * 100.0) for e in entries]

            offset = (idx - 1) * width
            bars = ax.bar(
                x + offset,
                rates,
                width,
                label=cfg_label,
                color=colors[idx],
                yerr=[yerr_low, yerr_high],
                capsize=3,
                alpha=0.9,
            )
            for bar, val in zip(bars, rates):
                ax.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    min(103.0, val + 2.0),
                    f"{val:.0f}%",
                    ha="center",
                    va="bottom",
                    fontsize=8,
                )

        ax.set_title(f"Tập {split_name.upper()} (n={split_data.get('n_docs', 0)} hồ sơ)", fontsize=11, fontweight="bold")
        ax.set_xticks(x)
        ax.set_xticklabels([m[1] for m in metric_specs], rotation=12, ha="right")
        ax.set_ylim(0, 115)
        ax.set_ylabel("Tỷ lệ (%) kèm 95% Wilson CI")
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        ax.legend(loc="lower right", fontsize=8)

    fig.suptitle("So sánh Ablation 3 cấu hình hệ thống", fontsize=13, fontweight="bold")
    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_field_outcome_breakdown(
    ablation_summary: dict[str, Any],
    out_path: Path,
    config_key: str = "c_verifier_retry",
) -> Path | None:
    """Biểu đồ phân bổ kết quả từng field (ĐÚNG / SAI-TIN / BỊ CHẶN / BỎ SÓT)."""
    splits = ablation_summary.get("splits", {})
    target_splits = [s for s in ("dev", "test") if s in splits and config_key in splits[s]]
    if not target_splits:
        return None

    fig, axes = plt.subplots(1, len(target_splits), figsize=(7 * len(target_splits), 5), sharey=True)
    if len(target_splits) == 1:
        axes = [axes]

    cats = [
        ("DUNG", "ĐÚNG", "#10b981"),
        ("SAI_TIN", "SAI-TIN", "#ef4444"),
        ("BI_CHAN", "BỊ CHẶN", "#f59e0b"),
        ("BO_SOT", "BỎ SÓT", "#64748b"),
    ]

    for ax, split_name in zip(axes, target_splits):
        per_field = splits[split_name][config_key]["field_metrics"]["per_field"]
        field_names = list(per_field.keys())
        x = np.arange(len(field_names))
        bottom = np.zeros(len(field_names))

        for cat_key, cat_label, color in cats:
            vals = np.array([per_field[f]["counts"][cat_key] for f in field_names], dtype=float)
            ax.bar(x, vals, bottom=bottom, label=cat_label, color=color, alpha=0.9)
            bottom += vals

        ax.set_title(f"{split_name.upper()} — {config_key}", fontsize=11, fontweight="bold")
        ax.set_xticks(x)
        ax.set_xticklabels(field_names, rotation=28, ha="right", fontsize=8)
        ax.set_ylabel("Số lượng trường có GT")
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        ax.legend(loc="upper right", fontsize=8)

    fig.suptitle("Phân bổ kết quả trích xuất theo từng trường", fontsize=13, fontweight="bold")
    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_grid_search_heatmap(
    grid_rows: list[dict[str, Any]],
    out_path: Path,
    metric_key: str = "overall_accuracy",
) -> Path | None:
    """Vẽ heatmap CITATION_THRESHOLD x NAME_MATCH_THRESHOLD (lấy cấu hình margin/retry tốt nhất mỗi ô)."""
    verifier_rows = [r for r in grid_rows if r.get("enable_verifier")]
    if not verifier_rows:
        return None

    cit_vals = sorted({float(r["citation_threshold"]) for r in verifier_rows})
    name_vals = sorted({float(r["name_match_threshold"]) for r in verifier_rows})
    if not cit_vals or not name_vals:
        return None

    matrix = np.full((len(cit_vals), len(name_vals)), np.nan)
    for i, ct in enumerate(cit_vals):
        for j, nt in enumerate(name_vals):
            cell_rows = [
                r for r in verifier_rows
                if float(r["citation_threshold"]) == ct and float(r["name_match_threshold"]) == nt
            ]
            if cell_rows:
                best_val = max(float(r[metric_key]) for r in cell_rows)
                matrix[i, j] = best_val * 100.0

    fig, ax = plt.subplots(figsize=(7.5, 5.2))
    im = ax.imshow(matrix, cmap="YlGnBu", aspect="auto", vmin=0, vmax=100)
    cbar = fig.colorbar(im, ax=ax)
    cbar.set_label("Độ chính xác (%)")

    ax.set_xticks(np.arange(len(name_vals)))
    ax.set_xticklabels([f"{v:g}" for v in name_vals])
    ax.set_yticks(np.arange(len(cit_vals)))
    ax.set_yticklabels([f"{v:g}" for v in cit_vals])
    ax.set_xlabel("NAME_MATCH_THRESHOLD")
    ax.set_ylabel("CITATION_THRESHOLD")
    ax.set_title("Vét cạn ngưỡng: Overall Match (%) tốt nhất tại mỗi cặp ngưỡng", fontweight="bold")

    for i in range(len(cit_vals)):
        for j in range(len(name_vals)):
            val = matrix[i, j]
            if not np.isnan(val):
                text_color = "white" if val >= 60 else "black"
                ax.text(j, i, f"{val:.1f}%", ha="center", va="center", color=text_color, fontsize=9, fontweight="bold")

    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_stress_test_curves(
    stress_report: dict[str, Any],
    out_path: Path,
) -> Path | None:
    """Vẽ đường cong Recall theo mức nhiễu ký tự & theo loại hỏng cho Stress Test Verifier."""
    by_t = stress_report.get("by_threshold", {})
    if not by_t:
        return None
    thresholds = sorted(int(k) for k in by_t.keys())

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))

    # Panel 1: Đường cong theo mức nhiễu ký tự + nhóm đối chứng
    noise_keys = ["char_noise_2", "char_noise_5", "char_noise_10", "char_noise_20"]
    noise_labels = ["2%", "5%", "10%", "20%"]
    x_noise = np.arange(len(noise_keys))
    for t in thresholds:
        t_data = by_t[str(t)]
        recalls = [t_data["by_corruption_type"][k]["rate"] * 100.0 for k in noise_keys]
        fp_rate = t_data["control_false_positive_rate"]["rate"] * 100.0
        ax1.plot(x_noise, recalls, marker="o", label=f"Ngưỡng {t} (FP={fp_rate:.1f}%)")

    ax1.set_xticks(x_noise)
    ax1.set_xticklabels(noise_labels)
    ax1.set_xlabel("Mức nhiễu ký tự trên quote")
    ax1.set_ylabel("Tỷ lệ phát hiện (Recall %)")
    ax1.set_ylim(-5, 108)
    ax1.set_title("Độ nhạy phát hiện theo mức nhiễu & ngưỡng", fontweight="bold")
    ax1.grid(True, linestyle="--", alpha=0.4)
    ax1.legend(loc="lower right", fontsize=8)

    # Panel 2: Recall tại ngưỡng mặc định 85 theo từng loại hỏng
    ref_t = "85" if "85" in by_t else str(thresholds[0])
    ref_data = by_t[ref_t]["by_corruption_type"]
    types_to_plot = [
        ("fabricated_quote", "Quote bịa"),
        ("wrong_value_other_doc", "Value sai (tài liệu khác)"),
        ("wrong_value_1digit", "Value sai 1 số/ngày"),
        ("truncated_quote", "Quote bị cắt cụt"),
        ("char_noise_10", "Nhiễu 10%"),
        ("char_noise_20", "Nhiễu 20%"),
        ("control", "Đối chứng (FP)"),
    ]
    labels = [lbl for _, lbl in types_to_plot]
    vals = [ref_data[k]["rate"] * 100.0 for k, _ in types_to_plot]
    bar_colors = ["#2563eb"] * 6 + ["#ef4444"]
    y_pos = np.arange(len(labels))
    bars = ax2.barh(y_pos, vals, color=bar_colors, alpha=0.88)
    for bar, val in zip(bars, vals):
        ax2.text(min(102.0, val + 1.5), bar.get_y() + bar.get_height() / 2.0, f"{val:.1f}%", va="center", fontsize=8)

    ax2.set_yticks(y_pos)
    ax2.set_yticklabels(labels)
    ax2.invert_yaxis()
    ax2.set_xlim(0, 115)
    ax2.set_xlabel("Tỷ lệ (%)")
    ax2.set_title(f"Stress Test theo loại làm hỏng (Ngưỡng={ref_t})", fontweight="bold")
    ax2.grid(axis="x", linestyle="--", alpha=0.4)

    fig.suptitle("Stress Test CitationVerifier (làm hỏng có kiểm soát)", fontsize=13, fontweight="bold")
    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_latency_breakdown(
    ablation_summary: dict[str, Any],
    out_path: Path,
) -> Path | None:
    """Vẽ biểu đồ độ trễ trung vị và p90 giữa các cấu hình ablation."""
    splits = ablation_summary.get("splits", {})
    target_split = "test" if "test" in splits else ("dev" if "dev" in splits else None)
    if not target_split:
        return None
    split_data = splits[target_split]
    configs = [
        ("a_no_verifier", "(a) Không Verifier"),
        ("b_verifier_no_retry", "(b) Verifier"),
        ("c_verifier_retry", "(c) Verifier + Retry"),
    ]
    present = [(k, lbl) for k, lbl in configs if k in split_data]
    if not present:
        return None

    x = np.arange(len(present))
    medians = [split_data[k]["doc_metrics"]["timing_seconds"]["total"]["median"] or 0.0 for k, _ in present]
    p90s = [split_data[k]["doc_metrics"]["timing_seconds"]["total"]["p90"] or 0.0 for k, _ in present]

    fig, ax = plt.subplots(figsize=(7, 4.5))
    width = 0.35
    b1 = ax.bar(x - width / 2, medians, width, label="Median (s)", color="#0ea5e9")
    b2 = ax.bar(x + width / 2, p90s, width, label="P90 (s)", color="#6366f1")
    for bar, val in list(zip(b1, medians)) + list(zip(b2, p90s)):
        ax.text(bar.get_x() + bar.get_width() / 2.0, val + 0.5, f"{val:.1f}s", ha="center", va="bottom", fontsize=8)

    ax.set_xticks(x)
    ax.set_xticklabels([lbl for _, lbl in present])
    ax.set_ylabel("Thời gian xử lý mỗi hợp đồng (giây)")
    ax.set_title(f"Độ trễ xử lý tổng trên tập {target_split.upper()} (Median vs P90)", fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend()

    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def generate_all_charts(
    run_dir: Path,
    *,
    ablation_summary: dict[str, Any] | None = None,
    grid_rows: list[dict[str, Any]] | None = None,
    stress_report: dict[str, Any] | None = None,
) -> list[Path]:
    """Sinh toàn bộ biểu đồ PNG vào <run_dir>/charts/ dựa trên dữ liệu có sẵn."""
    charts_dir = _ensure_dir(run_dir / "charts")
    created: list[Path] = []

    if ablation_summary:
        p = plot_ablation_comparison(ablation_summary, charts_dir / "01_ablation_comparison.png")
        if p:
            created.append(p)
        p = plot_field_outcome_breakdown(ablation_summary, charts_dir / "02_field_accuracy_breakdown.png")
        if p:
            created.append(p)
        p = plot_latency_breakdown(ablation_summary, charts_dir / "05_latency_breakdown.png")
        if p:
            created.append(p)

    if grid_rows:
        p = plot_grid_search_heatmap(grid_rows, charts_dir / "03_grid_search_heatmap.png")
        if p:
            created.append(p)

    if stress_report:
        p = plot_stress_test_curves(stress_report, charts_dir / "04_stress_noise_curve.png")
        if p:
            created.append(p)

    return created
