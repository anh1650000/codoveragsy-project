"""Vẽ 5 biểu đồ so sánh Before/After V1 vs V2 và Pareto Frontier tại data/eval/eval_v2_comparison/charts/."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def plot_stress_v1_vs_v2(
    v1_row_85: dict[str, Any],
    v2_row_85: dict[str, Any],
    out_path: Path,
) -> Path:
    """Biểu đồ 1: So sánh Recall Stress Test tại ngưỡng 85 giữa Verifier V1 và V2."""
    _ensure_dir(out_path.parent)
    metrics = [
        ("semantic_recall", "Semantic/Structural\nRecall"),
        ("truncated_quote", "Quote cắt cụt\n(truncated_quote)"),
        ("wrong_value_1digit", "Sai 1 số/ngày\n(wrong_value_1digit)"),
        ("fabricated_quote", "Quote bịa\n(fabricated_quote)"),
        ("wrong_value_other_doc", "Value sai nguồn\n(wrong_value_other)"),
        ("control_fp", "Bắt oan sạch\n(Control FP ↓)"),
    ]
    labels = [lbl for _k, lbl in metrics]
    v1_vals = [float(v1_row_85[k]) * 100.0 for k, _lbl in metrics]
    v2_vals = [float(v2_row_85[k]) * 100.0 for k, _lbl in metrics]

    x = np.arange(len(metrics))
    width = 0.36
    fig, ax = plt.subplots(figsize=(11.5, 5.8))
    b1 = ax.bar(x - width / 2, v1_vals, width, label="Verifier V1 (eval-freeze)", color="#94a3b8")
    b2 = ax.bar(x + width / 2, v2_vals, width, label="Verifier V2 (Vá truncated + khóa số payment)", color="#10b981")

    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.annotate(
                f"{h:.1f}%",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 4),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylim(0, 114)
    ax.set_ylabel("Tỷ lệ (%)")
    ax.set_title("Stress Test Verifier tại CITATION_THRESHOLD=85: V1 vs V2 (n=1.827 ca)", pad=34, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    # Đặt legend ra ngoài phía trên vùng vẽ để không bao giờ che nhãn 100.0% trên cột.
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=2, frameon=True)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_retrieval_reduction_recall(
    retrieval_rows: list[dict[str, Any]],
    out_path: Path,
) -> Path:
    """Biểu đồ 2: Context Reduction (%) và Retrieval Recall@K của Hybrid BM25 Router theo từng tập."""
    _ensure_dir(out_path.parent)
    labels = [r["split_label"] for r in retrieval_rows]
    party_red = [float(r["party_reduction_pct"]) for r in retrieval_rows]
    terms_red = [float(r["terms_reduction_pct"]) for r in retrieval_rows]
    recall_vals = [
        float(r["retrieval_recall_pct"]) if r.get("retrieval_recall_pct") not in (None, "") else np.nan
        for r in retrieval_rows
    ]

    x = np.arange(len(labels))
    width = 0.26
    fig, ax = plt.subplots(figsize=(11, 5.6))
    b1 = ax.bar(x - width, party_red, width, label="Giảm ngữ cảnh — Party Agent (%)", color="#3b82f6")
    b2 = ax.bar(x, terms_red, width, label="Giảm ngữ cảnh — Terms Agent (%)", color="#6366f1")
    b3 = ax.bar(x + width, [0.0 if np.isnan(v) else v for v in recall_vals], width, label="Retrieval Recall@K (%)", color="#10b981")

    for idx, bars in enumerate((b1, b2, b3)):
        for j, bar in enumerate(bars):
            if idx == 2 and np.isnan(recall_vals[j]):
                ax.annotate(
                    "N/A\n(no GT)",
                    xy=(bar.get_x() + bar.get_width() / 2, 2),
                    ha="center",
                    va="bottom",
                    fontsize=8,
                    color="#475569",
                )
                continue
            h = bar.get_height()
            ax.annotate(
                f"{h:.1f}%",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8.2,
                fontweight="bold",
            )

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9.5)
    ax.set_ylim(0, 114)
    ax.set_ylabel("Tỷ lệ (%)")
    ax.set_title("Hiệu quả Hybrid BM25 Context Router: Giảm ngữ cảnh & Retrieval Recall@K", pad=34, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=3, frameon=True, fontsize=8.8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_v1_vs_v2_e2e_comparison(
    e2e_rows: list[dict[str, Any]],
    out_path: Path,
) -> Path:
    """Biểu đồ 3: So sánh End-to-End Before (V1) vs After (V2) trên DEV, TEST, test_long và Real Contracts."""
    _ensure_dir(out_path.parent)
    splits = [r["split_label"] for r in e2e_rows]
    x = np.arange(len(splits))
    width = 0.35

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.6))

    # Panel 1: Tỷ lệ chạy thành công ở num_ctx=4096
    v1_succ = [float(r["v1_success_rate_pct"]) for r in e2e_rows]
    v2_succ = [float(r["v2_success_rate_pct"]) for r in e2e_rows]
    b1 = ax1.bar(x - width / 2, v1_succ, width, label="V1 (Single-Agent, No Router)", color="#f87171")
    b2 = ax1.bar(x + width / 2, v2_succ, width, label="V2 (Layout + BM25 + Multi-Agent)", color="#10b981")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax1.annotate(
                f"{h:.1f}%",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )
    ax1.set_xticks(x)
    ax1.set_xticklabels(splits, fontsize=9)
    ax1.set_ylim(0, 114)
    ax1.set_ylabel("Tỷ lệ chạy thành công (%)")
    ax1.set_title("Khả năng xử lý ở num_ctx=4096", pad=28)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=2, frameon=True, fontsize=8.2)

    # Panel 2: Overall Match (%) trên các tập có ground truth (DEV, TEST, test_long)
    gt_rows = [r for r in e2e_rows if r.get("v1_overall_pct") not in (None, "")]
    xg = np.arange(len(gt_rows))
    v1_ov = [float(r["v1_overall_pct"]) for r in gt_rows]
    v2_ov = [float(r["v2_overall_pct"]) for r in gt_rows]
    b3 = ax2.bar(xg - width / 2, v1_ov, width, label="V1 Baseline", color="#94a3b8")
    b4 = ax2.bar(xg + width / 2, v2_ov, width, label="V2 Full", color="#2563eb")
    for bars in (b3, b4):
        for bar in bars:
            h = bar.get_height()
            ax2.annotate(
                f"{h:.1f}%",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )
    ax2.set_xticks(xg)
    ax2.set_xticklabels([r["split_label"] for r in gt_rows], fontsize=9)
    ax2.set_ylim(0, 114)
    ax2.set_ylabel("Overall Result Accuracy (%)")
    ax2.set_title("Độ chính xác kết luận tổng thể", pad=28)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=2, frameon=True, fontsize=8.5)

    fig.suptitle(
        "So sánh Before (V1) vs After (V2) — frob/qwen3.5-instruct:4b (num_ctx=4096)",
        fontsize=12.5,
        fontweight="bold",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_pareto_frontier(
    pareto_rows: list[dict[str, Any]],
    out_path: Path,
) -> Path:
    """Biểu đồ 4: Pareto Frontier giữa Overall Accuracy / Tỷ lệ CLEAN giả và Độ trễ trung vị (chống chồng chữ)."""
    _ensure_dir(out_path.parent)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.5, 6.2))

    color_map = {
        "frob/qwen3.5-instruct:4b": "#2563eb",
        "qwen3.5:4b": "#10b981",
        "qwen3.5:9b": "#f59e0b",
        "gemini-3.5-flash-lite": "#dc2626",
    }
    marker_map = {
        "v1_no_guardrail": "o",
        "v2_full": "D",
        "bare_9b": "^",
        "gemini_bare": "s",
        "gemini_full": "*",
    }

    # Vị trí hộp chú thích phân tầng bằng tay cho từng cấu hình để tránh tuyệt đối việc đè nhãn.
    acc_offsets: dict[str, tuple[float, float, str]] = {
        "Gemini-3.5-Flash-Lite (Chạy trần)": (0.5, 81.5, "left"),
        "Gemini-3.5-Flash-Lite (Full Pipeline)": (0.5, 113.5, "left"),
        "Instruct-4B (V1 trần)": (50.0, 56.5, "left"),
        "Instruct-4B (V2 Full)": (76.0, 113.5, "left"),
        "Qwen3.5-4B (V1 trần)": (84.0, 81.5, "left"),
        "Qwen3.5-4B (V2 Full)": (94.0, 102.0, "left"),
        "Qwen3.5-9B (Chạy trần)": (128.0, 64.0, "center"),
    }
    fc_offsets: dict[str, tuple[float, float, str]] = {
        "Instruct-4B (V1 trần)": (52.0, 77.0, "left"),
        "Gemini-3.5-Flash-Lite (Full Pipeline)": (0.5, 62.0, "left"),
        "Instruct-4B (V2 Full)": (76.0, 62.0, "left"),
        "Gemini-3.5-Flash-Lite (Chạy trần)": (0.5, 40.0, "left"),
        "Qwen3.5-4B (V1 trần)": (76.0, 40.0, "left"),
        "Qwen3.5-4B (V2 Full)": (76.0, 18.0, "left"),
        "Qwen3.5-9B (Chạy trần)": (132.0, 48.0, "center"),
    }

    # Tô vùng mục tiêu Pareto tối ưu trên cả hai đồ thị.
    ax1.axhspan(95.0, 119.0, xmin=0.0, xmax=0.42, color="#dcfce7", alpha=0.35, zorder=0)
    ax1.text(0.5, 96.2, "Vùng tối ưu (Nhanh & Chính xác)", fontsize=8, color="#166534", style="italic")

    ax2.axhspan(-4.0, 5.0, xmin=0.0, xmax=0.42, color="#dcfce7", alpha=0.35, zorder=0)
    ax2.text(0.5, 5.8, "Vùng an toàn (0% CLEAN giả)", fontsize=8, color="#166534", style="italic")

    for row in pareto_rows:
        lat = float(row["median_latency_s"])
        prec = float(row["field_precision_pct"])
        ov = float(row["overall_match_pct"])
        false_clean = float(row["false_clean_rate_pct"])
        color = color_map.get(row["model"], "#64748b")
        marker = marker_map.get(row["config_kind"], "s")
        raw_label = row["label"]
        n_docs = row["n_docs"]

        # Panel 1: Overall Match (%) vs Median Latency (s)
        ax1.scatter(lat, ov, color=color, marker=marker, s=130, zorder=5, edgecolors="black", linewidths=0.8)
        tx1, ty1, ha1 = acc_offsets.get(raw_label, (lat + 6, ov + 3, "left"))
        ax1.annotate(
            f"{raw_label} (n={n_docs})\nOverall={ov:.1f}% | Prec={prec:.1f}% | {lat:.1f}s",
            xy=(lat, ov),
            xytext=(tx1, ty1),
            ha=ha1,
            va="center",
            fontsize=8.2,
            bbox={"boxstyle": "round,pad=0.3", "facecolor": "white", "edgecolor": color, "alpha": 0.92},
            arrowprops={"arrowstyle": "->", "color": "#475569", "lw": 0.9, "shrinkA": 2, "shrinkB": 6},
            zorder=6,
        )

        # Panel 2: False CLEAN Rate (%) vs Median Latency (s)
        ax2.scatter(lat, false_clean, color=color, marker=marker, s=130, zorder=5, edgecolors="black", linewidths=0.8)
        tx2, ty2, ha2 = fc_offsets.get(raw_label, (lat + 6, false_clean + 6, "left"))
        ax2.annotate(
            f"{raw_label} (n={n_docs})\nCLEAN giả={false_clean:.1f}% | {lat:.1f}s",
            xy=(lat, false_clean),
            xytext=(tx2, ty2),
            ha=ha2,
            va="center",
            fontsize=8.2,
            bbox={"boxstyle": "round,pad=0.3", "facecolor": "white", "edgecolor": color, "alpha": 0.92},
            arrowprops={"arrowstyle": "->", "color": "#475569", "lw": 0.9, "shrinkA": 2, "shrinkB": 6},
            zorder=6,
        )

    ax1.set_xlim(-5, 165)
    ax1.set_ylim(50, 120)
    ax1.set_xlabel("Độ trễ trung vị mỗi hợp đồng (giây) ↓")
    ax1.set_ylabel("Độ chính xác kết luận tổng thể — Overall (%) ↑")
    ax1.set_title("Pareto: Độ chính xác Overall vs Độ trễ", fontweight="bold")
    ax1.grid(True, linestyle="--", alpha=0.35)

    ax2.set_xlim(-5, 165)
    ax2.set_ylim(-6, 86)
    ax2.set_xlabel("Độ trễ trung vị mỗi hợp đồng (giây) ↓")
    ax2.set_ylabel("Tỷ lệ CLEAN giả trên hồ sơ lỗi/mâu thuẫn (%) ↓")
    ax2.set_title("Pareto: An toàn chống CLEAN giả vs Độ trễ", fontweight="bold")
    ax2.grid(True, linestyle="--", alpha=0.35)

    fig.suptitle(
        "Pareto Frontier: Local Qwen3.5 (4 GB VRAM) vs Cloud Gemini 3.5 Flash Lite",
        fontsize=12.5,
        fontweight="bold",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def plot_real_contracts_v1_vs_v2(
    real_comp_rows: list[dict[str, Any]],
    out_path: Path,
) -> Path:
    """Biểu đồ 5: So sánh chi tiết 10 hợp đồng thật (số trường VERIFIED & độ trễ V1 vs V2)."""
    _ensure_dir(out_path.parent)
    files = [r["file"] for r in real_comp_rows]
    v1_ver = [int(r["v1_verified_count"]) for r in real_comp_rows]
    v2_ver = [int(r["v2_verified_count"]) for r in real_comp_rows]
    v1_lat = [float(r["v1_seconds"]) for r in real_comp_rows]
    v2_lat = [float(r["v2_seconds"]) for r in real_comp_rows]

    x = np.arange(len(files))
    width = 0.36
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12.5, 7.2), sharex=True)

    # Panel trên: số trường VERIFIED (trên 7)
    b1 = ax1.bar(x - width / 2, v1_ver, width, label="V1 (Bỏ qua bảng DOCX, lỗi >4096 tok)", color="#94a3b8")
    b2 = ax1.bar(x + width / 2, v2_ver, width, label="V2 (Đọc bảng + BM25 Router + Multi-Agent)", color="#10b981")
    for idx, bar in enumerate(b1):
        h = bar.get_height()
        lbl = "FAILED\n(>4k)" if real_comp_rows[idx]["v1_status"] == "FAILED" else f"{int(h)}/7"
        color_txt = "#dc2626" if real_comp_rows[idx]["v1_status"] == "FAILED" else "#1e293b"
        ax1.annotate(
            lbl,
            xy=(bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=7.5 if real_comp_rows[idx]["v1_status"] == "FAILED" else 8.0,
            fontweight="bold",
            color=color_txt,
        )
    for bar in b2:
        h = bar.get_height()
        ax1.annotate(
            f"{int(h)}/7",
            xy=(bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.2,
            fontweight="bold",
            color="#065f46",
        )
    ax1.set_ylim(0, 8.6)
    ax1.set_ylabel("Số trường VERIFIED")
    ax1.set_title("Hợp đồng thật (n=10): Cải thiện trích xuất bảng DOCX & xử lý file dài ở num_ctx=4096", pad=34, fontweight="bold")
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=2, frameon=True)

    # Panel dưới: độ trễ xử lý (giây)
    b3 = ax2.bar(x - width / 2, v1_lat, width, label="V1 Latency (s)", color="#cbd5e1")
    b4 = ax2.bar(x + width / 2, v2_lat, width, label="V2 Latency (s)", color="#3b82f6")
    for idx, bar in enumerate(b3):
        h = bar.get_height()
        lbl = "ERR" if real_comp_rows[idx]["v1_status"] == "FAILED" else f"{h:.1f}s"
        ax2.annotate(lbl, xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=7.8)
    for bar in b4:
        h = bar.get_height()
        ax2.annotate(f"{h:.1f}s", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=7.8)

    ax2.set_ylim(0, max(v1_lat + v2_lat, default=80) * 1.18)
    ax2.set_ylabel("Thời gian xử lý (giây)")
    ax2.set_xticks(x)
    ax2.set_xticklabels(files, rotation=20, ha="right", fontsize=9)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.legend(loc="upper right", ncol=2, frameon=True)

    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path
