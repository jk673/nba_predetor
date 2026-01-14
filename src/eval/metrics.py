"""
Evaluation metrics for prediction quality.
"""

import logging
from typing import List, Dict, Tuple

import numpy as np
from sklearn.metrics import accuracy_score, log_loss, brier_score_loss, roc_auc_score

logger = logging.getLogger(__name__)


def calculate_accuracy(
    predictions: np.ndarray, actuals: np.ndarray, threshold: float = 0.5
) -> float:
    """
    Calculate prediction accuracy.

    Args:
        predictions: Predicted probabilities
        actuals: Actual outcomes (0 or 1)
        threshold: Decision threshold

    Returns:
        Accuracy score
    """
    predicted_labels = (predictions >= threshold).astype(int)
    return accuracy_score(actuals, predicted_labels)


def calculate_log_loss(predictions: np.ndarray, actuals: np.ndarray) -> float:
    """
    Calculate log loss (cross-entropy).

    Lower is better. Measures calibration and sharpness.

    Args:
        predictions: Predicted probabilities
        actuals: Actual outcomes (0 or 1)

    Returns:
        Log loss value
    """
    return log_loss(actuals, predictions)


def calculate_brier_score(predictions: np.ndarray, actuals: np.ndarray) -> float:
    """
    Calculate Brier score.

    Lower is better. Mean squared error of probability predictions.

    Args:
        predictions: Predicted probabilities
        actuals: Actual outcomes (0 or 1)

    Returns:
        Brier score
    """
    return brier_score_loss(actuals, predictions)


def calculate_calibration(
    predictions: np.ndarray,
    actuals: np.ndarray,
    n_bins: int = 10,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Calculate calibration curve.

    Perfect calibration means predicted probabilities match observed frequencies.

    Args:
        predictions: Predicted probabilities
        actuals: Actual outcomes (0 or 1)
        n_bins: Number of probability bins

    Returns:
        Tuple of (bin_centers, observed_frequencies, counts)
    """
    bins = np.linspace(0, 1, n_bins + 1)
    bin_indices = np.digitize(predictions, bins) - 1
    bin_indices = np.clip(bin_indices, 0, n_bins - 1)

    bin_centers = np.zeros(n_bins)
    observed_freqs = np.zeros(n_bins)
    counts = np.zeros(n_bins)

    for i in range(n_bins):
        mask = bin_indices == i
        if mask.sum() > 0:
            bin_centers[i] = predictions[mask].mean()
            observed_freqs[i] = actuals[mask].mean()
            counts[i] = mask.sum()

    return bin_centers, observed_freqs, counts


def evaluate_predictions(
    predictions: np.ndarray,
    actuals: np.ndarray,
    labels: List[str] = None,
) -> Dict[str, float]:
    """
    Comprehensive evaluation of predictions.

    Args:
        predictions: Predicted probabilities
        actuals: Actual outcomes (0 or 1)
        labels: Optional labels for logging

    Returns:
        Dictionary of evaluation metrics
    """
    metrics = {
        "accuracy": calculate_accuracy(predictions, actuals),
        "log_loss": calculate_log_loss(predictions, actuals),
        "brier_score": calculate_brier_score(predictions, actuals),
        "auc_roc": roc_auc_score(actuals, predictions),
    }

    # Additional metrics
    metrics["n_samples"] = len(predictions)
    metrics["mean_prediction"] = float(predictions.mean())
    metrics["mean_actual"] = float(actuals.mean())

    # Log results
    logger.info("Evaluation Metrics:")
    logger.info(f"  Accuracy: {metrics['accuracy']:.3f}")
    logger.info(f"  Log Loss: {metrics['log_loss']:.3f}")
    logger.info(f"  Brier Score: {metrics['brier_score']:.3f}")
    logger.info(f"  AUC-ROC: {metrics['auc_roc']:.3f}")
    logger.info(f"  Samples: {metrics['n_samples']}")

    return metrics


def compare_models(
    predictions_dict: Dict[str, np.ndarray],
    actuals: np.ndarray,
) -> Dict[str, Dict[str, float]]:
    """
    Compare multiple models on the same dataset.

    Args:
        predictions_dict: Dictionary mapping model names to predictions
        actuals: Actual outcomes

    Returns:
        Dictionary mapping model names to their metrics
    """
    results = {}

    for model_name, predictions in predictions_dict.items():
        logger.info(f"\nEvaluating {model_name}:")
        results[model_name] = evaluate_predictions(predictions, actuals)

    # Find best model by each metric
    logger.info("\nBest models:")
    for metric in ["accuracy", "auc_roc"]:
        best_model = max(results.items(), key=lambda x: x[1][metric])
        logger.info(f"  {metric}: {best_model[0]} ({best_model[1][metric]:.3f})")

    for metric in ["log_loss", "brier_score"]:
        best_model = min(results.items(), key=lambda x: x[1][metric])
        logger.info(f"  {metric}: {best_model[0]} ({best_model[1][metric]:.3f})")

    return results
