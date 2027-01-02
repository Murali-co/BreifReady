"""ONNX Runtime NLI inference wrapper (zero PyTorch at runtime)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from app.config import get_settings

logger = logging.getLogger("app.nli")

NLILabel = Literal["entailment", "contradiction", "neutral"]

_VALID_LABELS: frozenset[str] = frozenset({"entailment", "contradiction", "neutral"})


@dataclass(frozen=True)
class NLIThresholds:
    """Configurable probability thresholds for NLI gating."""

    entailment_min: float = 0.55
    contradiction_min: float = 0.55


@dataclass(frozen=True)
class NLIPrediction:
    """Normalized NLI classification probabilities."""

    label: NLILabel
    score: float
    scores: dict[NLILabel, float]


class NLIUnavailableError(RuntimeError):
    """Raised when the NLI ONNX model or tokenizer cannot be loaded."""


class NLIModelProtocol(Protocol):
    """Interface for NLI inference (real ONNX model or unavailable stub)."""

    @property
    def is_available(self) -> bool:
        """Whether the NLI model is loaded and ready for inference."""

    def predict(self, premise: str, hypothesis: str) -> NLIPrediction:
        """Score (premise, hypothesis) pair."""


class OnnxNLIModel:
    """cross-encoder/nli-deberta-v3-small running on ONNX Runtime."""

    def __init__(self, model_dir: Path) -> None:
        config_path = model_dir / "config.json"
        tokenizer_path = model_dir / "tokenizer.json"
        onnx_path = model_dir / "model.onnx"

        if not (config_path.is_file() and tokenizer_path.is_file() and onnx_path.is_file()):
            raise NLIUnavailableError(f"Missing NLI assets in {model_dir}")

        raw_cfg = json.loads(config_path.read_text(encoding="utf-8"))
        raw_id2label = raw_cfg.get("id2label")
        if not isinstance(raw_id2label, dict) or not raw_id2label:
            raise NLIUnavailableError("NLI config.json is missing 'id2label'.")

        self.id2label: dict[int, NLILabel] = {}
        for k, v in raw_id2label.items():
            label_norm = str(v).strip().lower()
            if label_norm not in _VALID_LABELS:
                raise NLIUnavailableError(f"Unexpected NLI label {v!r} in config.json")
            self.id2label[int(k)] = label_norm  # type: ignore[assignment]

        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._tokenizer = Tokenizer.from_file(str(tokenizer_path))
        self._tokenizer.enable_truncation(max_length=512)

        sess_options = ort.SessionOptions()
        sess_options.enable_cpu_mem_arena = False
        sess_options.enable_mem_pattern = False
        sess_options.intra_op_num_threads = 1
        sess_options.inter_op_num_threads = 1
        sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        self._session = ort.InferenceSession(
            str(onnx_path),
            sess_options=sess_options,
            providers=["CPUExecutionProvider"],
        )
        self._input_names = {inp.name for inp in self._session.get_inputs()}

    @property
    def is_available(self) -> bool:
        return True

    def predict(self, premise: str, hypothesis: str) -> NLIPrediction:
        import numpy as np

        encoding = self._tokenizer.encode(premise, hypothesis)
        inputs: dict[str, Any] = {
            "input_ids": np.array([encoding.ids], dtype=np.int64),
            "attention_mask": np.array([encoding.attention_mask], dtype=np.int64),
        }
        if "token_type_ids" in self._input_names:
            inputs["token_type_ids"] = np.array([encoding.type_ids], dtype=np.int64)

        outputs = self._session.run(None, inputs)
        logits = np.asarray(outputs[0][0], dtype=np.float64)
        shifted = logits - np.max(logits)
        exp_vals = np.exp(shifted)
        probs = exp_vals / np.sum(exp_vals)

        scores: dict[NLILabel, float] = {"entailment": 0.0, "contradiction": 0.0, "neutral": 0.0}
        for idx, label in self.id2label.items():
            scores[label] = float(probs[idx])

        best_label = max(scores, key=lambda lbl: scores[lbl])
        return NLIPrediction(
            label=best_label,
            score=scores[best_label],
            scores=scores,
        )


class UnavailableNLIModel:
    """Fallback placeholder when NLI ONNX assets are not available."""

    @property
    def is_available(self) -> bool:
        return False

    def predict(self, premise: str, hypothesis: str) -> NLIPrediction:
        raise NLIUnavailableError("NLI model is unavailable.")


def resolve_nli_model_dir(configured_path: str | Path | None = None) -> Path:
    """Resolve NLI model directory from settings or backend-relative path."""
    raw = Path(configured_path) if configured_path else Path(get_settings().nli_model_path)
    if raw.is_absolute() or raw.exists():
        return raw
    backend_root = Path(__file__).resolve().parents[2]
    candidate = backend_root / raw
    return candidate


_cached_nli_model: NLIModelProtocol | None = None


def load_nli_model(
    model_path: str | Path | None = None, *, force_reload: bool = False
) -> NLIModelProtocol:
    """Load the NLI ONNX model lazily on first need, or return UnavailableNLIModel."""
    global _cached_nli_model
    if not get_settings().enable_nli:
        logger.info("nli_model_disabled_via_env")
        return UnavailableNLIModel()

    if _cached_nli_model is not None and not force_reload:
        return _cached_nli_model

    resolved = resolve_nli_model_dir(model_path)
    try:
        model: NLIModelProtocol = OnnxNLIModel(resolved)
        logger.info("nli_model_loaded dir=%s labels=%s", resolved, getattr(model, "id2label", {}))
    except Exception as exc:  # noqa: BLE001
        logger.warning("nli_model_unavailable dir=%s error=%s", resolved, type(exc).__name__)
        model = UnavailableNLIModel()

    _cached_nli_model = model
    return model


def get_nli_model() -> NLIModelProtocol:
    """Return the startup-loaded NLI model singleton."""
    return load_nli_model()


def check_nli_available(model_path: str | Path | None = None) -> bool:
    """Return True if NLI is enabled and assets exist (or already loaded) without forcing a load."""
    if not get_settings().enable_nli:
        return False
    if _cached_nli_model is not None:
        return _cached_nli_model.is_available
    resolved = resolve_nli_model_dir(model_path)
    return (
        (resolved / "config.json").is_file()
        and (resolved / "tokenizer.json").is_file()
        and (resolved / "model.onnx").is_file()
    )


def reset_nli_cache() -> None:
    """Reset cached NLI model (for tests)."""
    global _cached_nli_model
    _cached_nli_model = None
