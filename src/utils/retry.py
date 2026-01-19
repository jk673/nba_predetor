"""
Retry utility with exponential backoff.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import requests


def retry_with_backoff(
    func: Any,
    args: tuple = (),
    kwargs: dict | None = None,
    max_retries: int = 3,
    initial_delay: float = 1.0,
    backoff_factor: float = 2.0,
    max_delay: float = 60.0,
    retryable_exceptions: tuple = (
        requests.exceptions.RequestException,
        ConnectionError,
        TimeoutError,
        OSError,
    ),
    logger: logging.Logger | None = None,
) -> Any:
    """
    Execute a function with exponential backoff retry.

    Args:
        func: Function to execute
        args: Positional arguments for func
        kwargs: Keyword arguments for func
        max_retries: Maximum number of retry attempts
        initial_delay: Initial delay in seconds
        backoff_factor: Multiplier for delay on each retry
        max_delay: Maximum delay between retries
        retryable_exceptions: Exception types that trigger retry
        logger: Logger instance for retry messages

    Returns:
        Result of func(*args, **kwargs)

    Raises:
        Exception: Re-raises the last exception after max_retries exhausted
    """
    if kwargs is None:
        kwargs = {}
    if logger is None:
        logger = logging.getLogger(__name__)

    last_exception: Exception | None = None
    delay = initial_delay

    for attempt in range(max_retries + 1):
        try:
            return func(*args, **kwargs)
        except retryable_exceptions as e:
            if isinstance(e, requests.exceptions.HTTPError) and e.response is not None:
                status = e.response.status_code
                # Do not retry on most 4xx client errors (except 429)
                if 400 <= status < 500 and status != 429:
                    logger.error(
                        f"Non-retryable HTTP {status}: {type(e).__name__}: {e}",
                        exc_info=True,
                    )
                    raise

            last_exception = e
            if attempt < max_retries:
                logger.warning(
                    f"Retry {attempt + 1}/{max_retries} after {delay:.1f}s: "
                    f"{type(e).__name__}: {str(e)[:100]}"
                )
                time.sleep(delay)
                delay = min(delay * backoff_factor, max_delay)
            else:
                logger.error(
                    f"Failed after {max_retries} retries: {type(e).__name__}: {e}",
                    exc_info=True,
                )
                raise
        except Exception as e:
            # Non-retryable exception - fail immediately
            logger.error(f"Non-retryable error: {type(e).__name__}: {e}", exc_info=True)
            raise

    if last_exception:
        raise last_exception
