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
    real_ablation: dict[str, Any] | None = None,
) -> Path | None:
    """Vẽ biểu đồ độ trễ trung vị và p90 giữa các cấu hình ablation (kèm tập thật nếu có)."""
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

    real_configs = (real_ablation or {}).get("configs", {})
    has_real = bool(real_configs and any(k in real_configs for k, _ in present))
    n_panels = 2 if has_real else 1
    fig, axes = plt.subplots(1, n_panels, figsize=(7 * n_panels, 4.6))
    if n_panels == 1:
        axes = [axes]

    def _draw_latency_panel(ax: Any, med_vals: list[float], p90_vals: list[float], labels: list[str], title: str) -> None:
        x = np.arange(len(labels))
        width = 0.35
        b1 = ax.bar(x - width / 2, med_vals, width, label="Median (s)", color="#0ea5e9")
        b2 = ax.bar(x + width / 2, p90_vals, width, label="P90 (s)", color="#6366f1")
        max_h = max([*med_vals, *p90_vals, 1.0])
        for bar, val in list(zip(b1, med_vals)) + list(zip(b2, p90_vals)):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                val + max_h * 0.02,
                f"{val:.1f}s",
                ha="center",
                va="bottom",
                fontsize=8,
            )
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
        ax.set_ylim(0, max_h * 1.18)
        ax.set_ylabel("Thời gian xử lý mỗi hợp đồng (giây)")
        ax.set_title(title, fontweight="bold")
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        ax.legend()

    medians = [split_data[k]["doc_metrics"]["timing_seconds"]["total"]["median"] or 0.0 for k, _ in present]
    p90s = [split_data[k]["doc_metrics"]["timing_seconds"]["total"]["p90"] or 0.0 for k, _ in present]
    _draw_latency_panel(
        axes[0],
        medians,
        p90s,
        [lbl for _, lbl in present],
        f"Độ trễ trên tập {target_split.upper()} (Median vs P90)",
    )

    if has_real:
        r_present = [(k, lbl) for k, lbl in present if k in real_configs]
        r_med = [float(real_configs[k].get("median_seconds") or 0.0) for k, _ in r_present]
        r_p90 = [float(real_configs[k].get("p90_seconds") or 0.0) for k, _ in r_present]
        n_valid = real_ablation.get("n_valid_contracts", 0)
        _draw_latency_panel(
            axes[1],
            r_med,
            r_p90,
            [lbl for _, lbl in r_present],
            f"Độ trễ trên tập REAL ({n_valid} HĐ thật, bỏ PDF scan)",
        )

    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_real_contracts_ablation(
    real_ablation: dict[str, Any],
    out_path: Path,
) -> Path | None:
    """So sánh 3 cấu hình (a), (b), (c) trên tập hợp đồng thật (bỏ PDF scan)."""
    configs_data = real_ablation.get("configs", {})
    per_file = real_ablation.get("per_file", {})
    cfg_order = [
        ("a_no_verifier", "(a) Không Verifier"),
        ("b_verifier_no_retry", "(b) Verifier"),
        ("c_verifier_retry", "(c) Verifier + Retry"),
    ]
    present = [(k, lbl) for k, lbl in cfg_order if k in configs_data]
    if not present:
        return None

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 5.5), gridspec_kw={"width_ratios": [1.0, 1.45]})

    # Panel trái: phân bố trạng thái field tích lũy trên toàn bộ tập thật
    status_meta = [
        ("VERIFIED", "VERIFIED", "#16a34a"),
        ("VALUE_NOT_IN_QUOTE", "VALUE_NOT_IN_QUOTE", "#f59e0b"),
        ("QUOTE_NOT_FOUND", "QUOTE_NOT_FOUND", "#ef4444"),
        ("NOT_PRESENT", "NOT_PRESENT", "#94a3b8"),
        ("FAILED_DOC_FIELD", "FAILED (>4096 tok)", "#475569"),
    ]
    x_cfg = np.arange(len(present))
    bottoms = np.zeros(len(present))
    for status_key, s_label, color in status_meta:
        vals = np.array(
            [configs_data[k].get("status_counts", {}).get(status_key, 0) for k, _ in present],
            dtype=float,
        )
        bars = ax1.bar(x_cfg, vals, width=0.52, bottom=bottoms, label=s_label, color=color)
        for idx, v in enumerate(vals):
            if v >= 2:
                ax1.text(
                    x_cfg[idx],
                    bottoms[idx] + v / 2.0,
                    f"{int(v)}",
                    ha="center",
                    va="center",
                    color="white",
                    fontsize=8,
                    fontweight="bold",
                )
        bottoms += vals

    ax1.set_xticks(x_cfg)
    ax1.set_xticklabels([lbl for _, lbl in present])
    ax1.set_ylabel("Tổng số cặp (file, field)")
    n_valid = real_ablation.get("n_valid_contracts", 0)
    n_skipped = len(real_ablation.get("skipped_scanned_files", []))
    ax1.set_title(
        f"Phân bố trạng thái field ({n_valid} HĐ thật, loại {n_skipped} PDF scan)",
        fontweight="bold",
    )
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.legend(loc="upper right", fontsize=8)

    # Panel phải: số field VERIFIED theo từng hợp đồng cho 3 cấu hình
    ref_list = per_file.get(present[-1][0], [])
    file_names = [r["file"] for r in ref_list]
    if file_names:
        file_labels = [Path(f).stem.replace("contract_", "HĐ ") for f in file_names]
        x_files = np.arange(len(file_names))
        bar_w = 0.25
        cfg_colors = {
            "a_no_verifier": "#94a3b8",
            "b_verifier_no_retry": "#3b82f6",
            "c_verifier_retry": "#16a34a",
        }
        for offset_idx, (cfg_key, cfg_lbl) in enumerate(present):
            f_map = {r["file"]: r for r in per_file.get(cfg_key, [])}
            counts = []
            errors = []
            for fname in file_names:
                item = f_map.get(fname, {})
                err = item.get("error")
                errors.append(bool(err))
                if err:
                    counts.append(0)
                else:
                    counts.append(sum(1 for f in item.get("fields", []) if f.get("status") == "VERIFIED"))
            pos = x_files + (offset_idx - (len(present) - 1) / 2.0) * bar_w
            bars = ax2.bar(pos, counts, width=bar_w, label=cfg_lbl, color=cfg_colors[cfg_key])
            for b, cnt, is_err in zip(bars, counts, errors):
                if is_err and offset_idx == 1:
                    ax2.text(
                        b.get_x() + b.get_width() / 2.0,
                        0.25,
                        "CTX FAIL",
                        ha="center",
                        va="bottom",
                        fontsize=7,
                        color="#b91c1c",
                        rotation=90,
                        fontweight="bold",
                    )
                elif not is_err and cnt > 0:
                    ax2.text(
                        b.get_x() + b.get_width() / 2.0,
                        cnt + 0.12,
                        str(cnt),
                        ha="center",
                        va="bottom",
                        fontsize=7,
                    )

        ax2.set_xticks(x_files)
        ax2.set_xticklabels(file_labels, rotation=25, ha="right", fontsize=8)
        ax2.set_ylim(0, 8.2)
        ax2.set_yticks(range(0, 8))
        ax2.set_ylabel("Số field VERIFIED / 7")
        ax2.set_title("Chi tiết từng hợp đồng: (a) vs (b) vs (c)", fontweight="bold")
        ax2.grid(axis="y", linestyle="--", alpha=0.35)
        ax2.legend(loc="upper right", fontsize=8)

    fig.suptitle(
        "Ablation trên dữ liệu hợp đồng thật (so sánh tắt Verifier / Verifier / Verifier + Retry)",
        fontsize=12,
        fontweight="bold",
    )
    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_real_contracts_field_heatmap(
    real_ablation: dict[str, Any],
    out_path: Path,
) -> Path | None:
    """Heatmap trạng thái từng field x từng hợp đồng thật ở cấu hình (c) Verifier + Retry."""
    from matplotlib.patches import Patch

    per_file = real_ablation.get("per_file", {})
    rows = per_file.get("c_verifier_retry") or next(iter(per_file.values()), [])
    if not rows:
        return None

    field_keys = [
        ("party_a_name", "Bên A"),
        ("party_b_name", "Bên B"),
        ("party_b_tax_code", "MST"),
        ("party_b_legal_representative", "Đại diện"),
        ("contract_value", "Giá trị"),
        ("effective_date", "Ngày HL"),
        ("payment_terms", "Thanh toán"),
    ]
    # Mã hóa màu rời rạc: 0=VERIFIED, 1=VALUE_NOT_IN_QUOTE, 2=QUOTE_NOT_FOUND, 3=NOT_PRESENT, 4=DOC_FAILED
    status_code_map = {
        "VERIFIED": 0,
        "VALUE_NOT_IN_QUOTE": 1,
        "QUOTE_NOT_FOUND": 2,
        "NOT_PRESENT": 3,
    }
    palette = ["#bbf7d0", "#fed7aa", "#fecaca", "#e2e8f0", "#fca5a5"]
    text_colors = ["#14532d", "#7c2d12", "#7f1d1d", "#334155", "#7f1d1d"]
    from matplotlib.colors import ListedColormap

    cmap = ListedColormap(palette)
    mat = np.zeros((len(rows), len(field_keys)), dtype=int)
    cell_texts: list[list[str]] = []
    y_labels: list[str] = []

    for r_idx, row in enumerate(rows):
        err = row.get("error")
        overall = "FAIL" if err else (row.get("actual_overall_result") or "-")
        y_labels.append(f"{row['file']} [{overall}, r={row.get('retry_count', 0)}]")
        f_map = {f["name"]: f for f in row.get("fields", [])}
        row_texts: list[str] = []
        for c_idx, (fk, _) in enumerate(field_keys):
            if err:
                mat[r_idx, c_idx] = 4
                row_texts.append("CTX_ERR" if "4096" in str(err) or "context" in str(err).lower() else "FAILED")
                continue
            f_item = f_map.get(fk, {})
            st = f_item.get("status", "NOT_PRESENT")
            score = f_item.get("match_score")
            mat[r_idx, c_idx] = status_code_map.get(st, 3)
            if st == "VERIFIED":
                row_texts.append(f"OK ({score:.0f})" if score is not None else "OK")
            elif st == "VALUE_NOT_IN_QUOTE":
                row_texts.append(f"VAL! ({score:.0f})" if score is not None else "VAL!")
            elif st == "QUOTE_NOT_FOUND":
                row_texts.append("NO_Q")
            else:
                row_texts.append("NULL")
        cell_texts.append(row_texts)

    fig, ax = plt.subplots(figsize=(12.5, max(4.8, 0.55 * len(rows) + 2.0)))
    ax.imshow(mat, cmap=cmap, vmin=0, vmax=4, aspect="auto")

    for i in range(len(rows)):
        for j in range(len(field_keys)):
            code = mat[i, j]
            ax.text(
                j,
                i,
                cell_texts[i][j],
                ha="center",
                va="center",
                fontsize=8,
                fontweight="bold",
                color=text_colors[code],
            )

    ax.set_xticks(np.arange(len(field_keys)))
    ax.set_xticklabels([lbl for _, lbl in field_keys], fontsize=9, fontweight="bold")
    ax.set_yticks(np.arange(len(rows)))
    ax.set_yticklabels(y_labels, fontsize=8.5)
    ax.set_xticks(np.arange(-0.5, len(field_keys), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(rows), 1), minor=True)
    ax.grid(which="minor", color="#ffffff", linestyle="-", linewidth=1.5)
    ax.tick_params(which="minor", bottom=False, left=False)

    legend_items = [
        Patch(facecolor=palette[0], edgecolor="#94a3b8", label="VERIFIED (score)"),
        Patch(facecolor=palette[1], edgecolor="#94a3b8", label="VALUE_NOT_IN_QUOTE"),
        Patch(facecolor=palette[2], edgecolor="#94a3b8", label="QUOTE_NOT_FOUND"),
        Patch(facecolor=palette[3], edgecolor="#94a3b8", label="NOT_PRESENT (null)"),
        Patch(facecolor=palette[4], edgecolor="#94a3b8", label="FAILED (vượt 4096 tok)"),
    ]
    ax.legend(handles=legend_items, loc="upper center", bbox_to_anchor=(0.5, -0.10), ncol=5, fontsize=8)
    ax.set_title(
        "Ma trận trạng thái trích xuất trên hợp đồng thật — Cấu hình (c) Verifier + Retry",
        fontweight="bold",
        pad=10,
    )

    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_stress_per_field_recall(
    stress_report: dict[str, Any],
    out_path: Path,
) -> Path | None:
    """Biểu đồ Recall phát hiện lỗi giả mạo theo từng loại field ở ngưỡng CITATION_THRESHOLD 85 vs 95."""
    by_thr = stress_report.get("by_threshold", {})
    if not by_thr:
        return None

    sorted_keys = sorted(by_thr.keys(), key=lambda x: int(x))
    chosen = [k for k in ("85", "95") if k in by_thr]
    if not chosen:
        chosen = sorted_keys[-2:] if len(sorted_keys) >= 2 else sorted_keys

    first_by_field = by_thr[chosen[0]].get("by_field", {})
    if not first_by_field:
        return None

    field_order = [
        "party_a_name",
        "party_b_name",
        "party_b_tax_code",
        "party_b_legal_representative",
        "contract_value",
        "effective_date",
        "payment_terms",
    ]
    present_fields = [f for f in field_order if f in first_by_field] or list(first_by_field.keys())
    short_labels = {
        "party_a_name": "Bên A",
        "party_b_name": "Bên B",
        "party_b_tax_code": "MST",
        "party_b_legal_representative": "Đại diện",
        "contract_value": "Giá trị",
        "effective_date": "Ngày HL",
        "payment_terms": "Thanh toán",
    }

    x = np.arange(len(present_fields))
    width = 0.35 if len(chosen) == 2 else 0.5
    colors = ["#2563eb", "#0d9488"]

    fig, ax = plt.subplots(figsize=(10.5, 5.0))
    for idx, thr in enumerate(chosen):
        bf = by_thr[thr].get("by_field", {})
        rates = [bf.get(f, {}).get("rate", 0.0) * 100.0 for f in present_fields]
        lows = [max(0.0, (bf.get(f, {}).get("rate", 0.0) - bf.get(f, {}).get("ci_low", 0.0)) * 100.0) for f in present_fields]
        highs = [max(0.0, (bf.get(f, {}).get("ci_high", 0.0) - bf.get(f, {}).get("rate", 0.0)) * 100.0) for f in present_fields]
        offset = (idx - (len(chosen) - 1) / 2.0) * width
        bars = ax.bar(
            x + offset,
            rates,
            width,
            yerr=[lows, highs],
            capsize=3,
            label=f"Ngưỡng {thr}" + (" (mặc định)" if thr == "85" else ""),
            color=colors[idx % len(colors)],
        )
        for b, val in zip(bars, rates):
            ax.text(
                b.get_x() + b.get_width() / 2.0,
                min(103.0, val + 2.5),
                f"{val:.0f}%",
                ha="center",
                va="bottom",
                fontsize=7.5,
            )

    ax.set_xticks(x)
    ax.set_xticklabels([short_labels.get(f, f) for f in present_fields])
    ax.set_ylim(0, 114)
    ax.set_ylabel("Tỷ lệ phát hiện lỗi (Recall %, Wilson 95% CI)")
    ax.set_title(
        "Stress Test Verifier: Tỷ lệ phát hiện lỗi theo từng loại trường dữ liệu",
        fontweight="bold",
    )
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(loc="lower right")

    fig.tight_layout()
    _ensure_dir(out_path.parent)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_dataset_difficulty_progression(
    ablation_summary: dict[str, Any] | None,
    real_ablation: dict[str, Any] | None,
    out_path: Path,
) -> Path | None:
    """So sánh mức độ thử thách từ tập tổng hợp (DEV -> TEST) đến hợp đồng thật (REAL) ở cấu hình (c)."""
    splits = (ablation_summary or {}).get("splits", {})
    buckets: list[dict[str, Any]] = []

    split_specs = [
        ("dev", "DEV\n(tổng hợp)"),
        ("test_seen", "TEST\n(mẫu cũ)"),
        ("test_unseen", "TEST\n(mẫu mới)"),
        ("test_conflicting", "TEST\n(mâu thuẫn)"),
    ]
    for s_key, s_label in split_specs:
        s_data = splits.get(s_key, {}).get("c_verifier_retry")
        if not s_data:
            continue
        fm = s_data["field_metrics"]
        dm = s_data["doc_metrics"]
        n_docs = s_data.get("n_docs") or dm.get("overall_accuracy", {}).get("n", 0)
        fc = fm["counts"]
        n_non_null = fm.get("non_null_gt_total") or (
            fc.get("DUNG", 0) + fc.get("SAI_TIN", 0) + fc.get("BI_CHAN", 0) + fc.get("BO_SOT", 0)
        )
        # Trong tập có ground truth, tỷ lệ non-null VERIFIED (đúng hoặc bịa trên null tính riêng)
        verified_non_null = fm["counts"]["DUNG"] + fm["counts"]["SAI_TIN"]
        blocked_non_null = fm["counts"]["BI_CHAN"]
        missed_non_null = fm["counts"]["BO_SOT"]
        pct_verified = (verified_non_null / n_non_null * 100.0) if n_non_null else 0.0
        pct_blocked_or_err = (blocked_non_null / n_non_null * 100.0) if n_non_null else 0.0
        pct_null_or_miss = (missed_non_null / n_non_null * 100.0) if n_non_null else 0.0
        buckets.append(
            {
                "label": f"{s_label}\n(n={n_docs})",
                "pct_verified": pct_verified,
                "pct_blocked_or_err": pct_blocked_or_err,
                "pct_null_or_miss": pct_null_or_miss,
                "median_s": dm["timing_seconds"]["total"]["median"] or 0.0,
                "pct_failed_docs": 0.0,
            }
        )

    real_c = (real_ablation or {}).get("configs", {}).get("c_verifier_retry")
    if real_c:
        sc = real_c.get("status_counts", {})
        total_pairs = sum(sc.values()) or 1
        n_valid = real_ablation.get("n_valid_contracts", real_c.get("n_total", 0))
        n_failed = real_c.get("n_failed", 0)
        buckets.append(
            {
                "label": f"REAL\n(n={n_valid} HĐ thật)",
                "pct_verified": sc.get("VERIFIED", 0) / total_pairs * 100.0,
                "pct_blocked_or_err": (
                    sc.get("QUOTE_NOT_FOUND", 0) + sc.get("VALUE_NOT_IN_QUOTE", 0) + sc.get("FAILED_DOC_FIELD", 0)
                )
                / total_pairs
                * 100.0,
                "pct_null_or_miss": sc.get("NOT_PRESENT", 0) / total_pairs * 100.0,
                "median_s": float(real_c.get("median_seconds") or 0.0),
                "pct_failed_docs": (n_failed / max(n_valid, 1)) * 100.0,
            }
        )

    if not buckets:
        return None

    x = np.arange(len(buckets))
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.0))

    p_v = [b["pct_verified"] for b in buckets]
    p_b = [b["pct_blocked_or_err"] for b in buckets]
    p_n = [b["pct_null_or_miss"] for b in buckets]
    ax1.bar(x, p_v, width=0.55, label="% VERIFIED", color="#16a34a")
    ax1.bar(x, p_b, width=0.55, bottom=p_v, label="% Bị chặn / Lỗi ngữ cảnh", color="#f59e0b")
    bot2 = [v + b for v, b in zip(p_v, p_b)]
    ax1.bar(x, p_n, width=0.55, bottom=bot2, label="% Thiếu / NOT_PRESENT", color="#94a3b8")
    for idx, val in enumerate(p_v):
        ax1.text(idx, max(val / 2.0, 4.0), f"{val:.1f}%", ha="center", va="center", color="white", fontsize=8, fontweight="bold")
    ax1.set_xticks(x)
    ax1.set_xticklabels([b["label"] for b in buckets], fontsize=8.5)
    ax1.set_ylim(0, 108)
    ax1.set_ylabel("Tỷ lệ theo tập dữ liệu (%)")
    ax1.set_title("Độ phủ VERIFIED & tỷ lệ ca bị chặn theo độ khó tập dữ liệu", fontweight="bold")
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.legend(loc="lower left", fontsize=8)

    med_s = [b["median_s"] for b in buckets]
    bars = ax2.bar(x, med_s, width=0.5, color="#0ea5e9", label="Độ trễ trung vị (s)")
    max_s = max(med_s + [1.0])
    for b, val, bkt in zip(bars, med_s, buckets):
        extra = f"\n({bkt['pct_failed_docs']:.0f}% fail ctx)" if bkt["pct_failed_docs"] > 0 else ""
        ax2.text(
            b.get_x() + b.get_width() / 2.0,
            val + max_s * 0.02,
            f"{val:.1f}s{extra}",
            ha="center",
            va="bottom",
            fontsize=8,
        )
    ax2.set_xticks(x)
    ax2.set_xticklabels([b["label"] for b in buckets], fontsize=8.5)
    ax2.set_ylim(0, max_s * 1.24)
    ax2.set_ylabel("Thời gian xử lý trung vị (giây/file)")
    ax2.set_title("Chi phí thời gian & giới hạn context 4096 trên dữ liệu thật", fontweight="bold")
    ax2.grid(axis="y", linestyle="--", alpha=0.35)

    fig.suptitle(
        "Tiến trình độ khó: Dữ liệu tổng hợp (DEV/TEST) đến Hợp đồng thật (Cấu hình c)",
        fontsize=12,
        fontweight="bold",
    )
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
    real_ablation: dict[str, Any] | None = None,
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
        p = plot_latency_breakdown(
            ablation_summary,
            charts_dir / "05_latency_breakdown.png",
            real_ablation=real_ablation,
        )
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
        p = plot_stress_per_field_recall(stress_report, charts_dir / "08_stress_per_field_recall.png")
        if p:
            created.append(p)

    if real_ablation:
        p = plot_real_contracts_ablation(real_ablation, charts_dir / "06_real_contracts_ablation.png")
        if p:
            created.append(p)
        p = plot_real_contracts_field_heatmap(real_ablation, charts_dir / "07_real_contracts_field_heatmap.png")
        if p:
            created.append(p)

    if ablation_summary or real_ablation:
        p = plot_dataset_difficulty_progression(
            ablation_summary,
            real_ablation,
            charts_dir / "09_dataset_difficulty_progression.png",
        )
        if p:
            created.append(p)

    return created
