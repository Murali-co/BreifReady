"""Download the cross-encoder/nli-deberta-v3-small ONNX model and tokenizer assets."""

from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

from huggingface_hub import hf_hub_download

REPO_ID = "cross-encoder/nli-deberta-v3-small"

MODEL_VARIANTS: dict[str, str] = {
    "fp32": "onnx/model.onnx",
    "quint8": "onnx/model_quint8_avx2.onnx",
}

TOKENIZER_AND_CONFIG_FILES: tuple[str, ...] = (
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
)


def _download_hf_file(filename: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"[skip] {dest} already exists ({dest.stat().st_size} bytes)")
        return

    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"[download] {REPO_ID}/{filename} -> {dest}")
    cached_path = Path(hf_hub_download(repo_id=REPO_ID, filename=filename))
    shutil.copy2(cached_path, dest)
    print(f"[done] {dest} ({dest.stat().st_size} bytes)")


def download_nli_model(target_dir: Path, variant: str = "quint8") -> Path:
    """Download ONNX weights, config.json, and tokenizer files into target_dir."""
    if variant not in MODEL_VARIANTS:
        raise ValueError(f"Unsupported variant '{variant}'. Choose from: {list(MODEL_VARIANTS)}")

    target_dir.mkdir(parents=True, exist_ok=True)
    for filename in TOKENIZER_AND_CONFIG_FILES:
        _download_hf_file(filename, target_dir / filename)

    _download_hf_file(MODEL_VARIANTS[variant], target_dir / "model.onnx")
    return target_dir


def main() -> None:
    default_dir = Path(
        os.environ.get(
            "NLI_MODEL_PATH",
            str(Path(__file__).resolve().parents[1] / "models" / "nli-deberta-v3-small-onnx"),
        )
    )
    parser = argparse.ArgumentParser(description="Download NLI ONNX model for BriefReady.")
    parser.add_argument("--output-dir", type=Path, default=default_dir)
    parser.add_argument(
        "--variant",
        choices=sorted(MODEL_VARIANTS.keys()),
        default="quint8",
        help="ONNX weights variant (quint8 is 172MB AVX2-quantized; fp32 is 568MB).",
    )
    args = parser.parse_args()
    download_nli_model(args.output_dir, variant=args.variant)


if __name__ == "__main__":
    main()
