"""Chart images for the email (PNG, because Outlook and Gmail do not render SVG). Optional: without matplotlib the email
falls back to coloured bars drawn with table cells."""

from __future__ import annotations

import io
import logging
from typing import Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


def donut(values: Sequence[Tuple[str, float]], *, size_px: int = 220) -> Optional[bytes]:
    """values: (colour, amount) pairs. Returns PNG bytes, or None when it cannot be drawn."""
    values = [(c, float(v)) for c, v in values if v and v > 0]
    if not values:
        return None
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return None
    try:
        dpi = 100
        fig, ax = plt.subplots(figsize=(size_px / dpi, size_px / dpi), dpi=int(dpi * 1.5))
        ax.pie([v for _, v in values], colors=[c for c, _ in values], startangle=90, counterclock=False,
               wedgeprops={"width": 0.34, "edgecolor": "white", "linewidth": 2})
        ax.set_aspect("equal")
        ax.axis("off")
        fig.subplots_adjust(0, 0, 1, 1)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", transparent=False, facecolor="white")
        plt.close(fig)
        return _shrink(buf.getvalue())
    except Exception as exc:
        logger.warning("web analytics: chart could not be drawn (%s)", type(exc).__name__)
        return None


def _shrink(png: bytes) -> bytes:
    """A few flat colours need no full-colour PNG: a 64-colour palette keeps the email light."""
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(png)).convert("RGB").quantize(colors=64, method=Image.Quantize.MEDIANCUT)
        out = io.BytesIO()
        img.save(out, format="PNG", optimize=True)
        return out.getvalue() if out.tell() < len(png) else png
    except Exception:
        return png
