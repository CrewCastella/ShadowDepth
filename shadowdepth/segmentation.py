"""Lasso-guided SAM selection, ranked with the existing inverse-depth estimate.

SAM's answer for the whole loop is often only one part of a character, such as the face. So SAM is also
asked about many points inside the loop, and the parts that stay inside it are added to that answer.
"""
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

import depth

REPO = "facebook/sam-vit-base"
REVISION = "ffc4cfb15475797c60fa5d938a644fdfd804e182"
_model = None
_processor = None


def lasso_mask(points, size):
    """Fill the loop drawn by the user. points are (x, y) in 0..1, size is (width, height)."""
    w, h = size
    image = Image.new("1", size, 0)
    ImageDraw.Draw(image).polygon([(x * (w - 1), y * (h - 1)) for x, y in points], fill=1, outline=1)
    return np.array(image, dtype=bool)


def trim_tails(lasso):
    """Drop thin slivers, such as the lead-in line of a loop started away from the subject.

    They would stretch the box given to SAM. A loop that is thin all over is kept as drawn.
    """
    core = ndimage.binary_opening(lasso, iterations=max(1, round(max(lasso.shape) * 0.008)))
    return core if core.sum() >= lasso.sum() * 0.5 else lasso


def _bounds(mask):
    ys, xs = np.nonzero(mask)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def _box_iou(a, b):
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return float(inter / (area(a) + area(b) - inter))


def _loop_areas(lasso):
    """Where the selection may go, and the band just inside the line."""
    size = max(lasso.shape)
    # Allow a hand-drawn line to clip the subject by a few pixels.
    allowed = ndimage.binary_dilation(lasso, iterations=max(1, round(size * 0.006)))
    # The band is mostly background, unless the user traced the outline closely.
    band = lasso & ~ndimage.binary_erosion(lasso, iterations=max(1, round(size * 0.012)), border_value=1)
    return allowed, band


def choose_mask(masks, scores, inv, lasso):
    """Pick the candidate that best matches what the user circled, and keep it inside the loop."""
    if not lasso.any():
        raise ValueError("囲んだ範囲が小さすぎます")
    allowed, band = _loop_areas(lasso)
    finite = np.isfinite(inv) & (inv > 0)
    valid_values = inv[finite]
    scale = max(float(np.percentile(valid_values, 90) - np.percentile(valid_values, 10)), 1e-6) if valid_values.size else 1.0
    best, best_score = None, -float("inf")
    for mask, confidence in zip(masks, scores):
        clipped = mask & allowed
        total, kept = int(mask.sum()), int(clipped.sum())
        # A candidate mostly outside the loop is something else, such as the whole background.
        if not kept or kept < total * 0.5:
            continue
        values = inv[clipped & finite]
        # Penalize wide depth spread gently: people and objects can span multiple depths.
        spread = float(np.percentile(values, 90) - np.percentile(values, 10)) / scale if values.size > 8 else 0.0
        score = (float(confidence)
                 + _box_iou(_bounds(clipped), _bounds(lasso))  # fills the circled area, not just a part of it
                 + 0.5 * kept / total                          # does not spill outside the loop
                 - 0.5 * (float(clipped[band].mean()) if band.any() else 0.0)
                 - 0.18 * min(spread, 2.0))
        if score > best_score:
            best, best_score = clipped, score
    if best is None:
        raise ValueError("囲んだ中に被写体が見つかりませんでした。被写体をぐるっと囲んでください")
    return best


def point_grid(lasso, count=64):
    """About count evenly spaced (x, y) pixels inside the loop, kept off the line."""
    if not lasso.any():
        return []
    distance = ndimage.distance_transform_edt(np.pad(lasso, 1))[1:-1, 1:-1]
    step = max(4.0, (lasso.sum() / count) ** 0.5)
    margin = min(step * 0.25, distance.max() * 0.5)
    x0, y0, x1, y1 = _bounds(lasso)
    return [(float(x), float(y))
            for y in np.arange(y0 + step / 2, y1, step) for x in np.arange(x0 + step / 2, x1, step)
            if distance[int(y), int(x)] >= margin]


def add_parts(base, parts, inv, lasso):
    """Add to base the parts that belong inside the loop. parts yields (mask, confidence, stability)."""
    allowed, band = _loop_areas(lasso)
    smallest = max(20, lasso.sum() * 0.002)
    added = np.zeros_like(base)
    for mask, confidence, stability in parts:
        area = int(mask.sum())
        if confidence < 0.7 or stability < 0.75 or area < smallest:
            continue
        # Background reaches out of the loop, or runs along most of the line.
        if (mask & allowed).sum() < area * 0.8 or (band.any() and mask[band].mean() > 0.55):
            continue
        added |= mask & allowed
    # Leave out what is clearly farther away than the subject, such as a wall seen through a gap.
    values = inv[base & np.isfinite(inv)]
    if values.size:
        added &= inv >= np.percentile(values, 5) * 0.8
    return base | added


def clean_mask(best):
    # Drop specks, but keep sizable separate pieces (a subject can be split by something in front of it).
    labels, _ = ndimage.label(best)
    areas = np.bincount(labels.ravel())
    areas[0] = 0
    keep = areas >= max(1.0, areas.max() * 0.03)
    best = keep[labels]
    # Fill pinholes inside the selection. Large gaps, such as between an arm and the body, stay open.
    holes, _ = ndimage.label(ndimage.binary_fill_holes(best) & ~best)
    hole_areas = np.bincount(holes.ravel())
    small = hole_areas <= best.sum() * 0.01
    small[0] = False
    return best | small[holes]


def load_pretrained():
    from transformers import SamModel, SamProcessor

    processor = SamProcessor.from_pretrained(REPO, revision=REVISION)
    model = SamModel.from_pretrained(REPO, revision=REVISION)
    return processor, model


def segment(path, inverse_depth, points):
    global _model, _processor
    import torch

    if _model is None:
        processor, model = load_pretrained()
        _processor, _model = processor, model.to(depth.pick_device(torch)).eval()
    rgb = Image.fromarray(depth.load_rgb(path))
    rgb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    w, h = rgb.size
    lasso = trim_tails(lasso_mask(points, (w, h)))
    if not lasso.any():
        raise ValueError("囲んだ範囲が小さすぎます")
    inv = np.asarray(Image.fromarray(inverse_depth.astype(np.float32)).resize((w, h), Image.Resampling.BILINEAR))
    pixels = _processor(images=rgb, return_tensors="pt")["pixel_values"].to(_model.device)
    with torch.inference_mode():
        embeddings = _model.get_image_embeddings(pixels)  # the slow part, shared by all prompts

    def predict(**prompt):
        """Return mask logits (prompts, 3, h, w) and confidences (prompts, 3) at the size of rgb."""
        inputs = _processor(images=rgb, return_tensors="pt", **prompt)
        original_sizes, reshaped_sizes = inputs["original_sizes"], inputs["reshaped_input_sizes"]
        # 座標は float64 で返ってくるが、Mac (MPS) は float64 を扱えないので float32 にする
        prompts = {k: inputs[k].to(_model.device, torch.float32) for k in ("input_points", "input_boxes") if k in inputs}
        with torch.inference_mode():
            result = _model(image_embeddings=embeddings, multimask_output=True, **prompts)
        logits = _processor.image_processor.post_process_masks(
            result.pred_masks.cpu(), original_sizes, reshaped_sizes, binarize=False)[0].numpy()
        return logits, result.iou_scores[0].float().cpu().numpy()

    def parts():
        points = point_grid(lasso)
        for start in range(0, len(points), 16):  # small batches keep memory use low
            logits, scores = predict(input_points=[[[[x, y]] for x, y in points[start:start + 16]]])
            for candidates, confidences in zip(logits, scores):
                for logit, confidence in zip(candidates, confidences):
                    # A stable mask keeps its size when the threshold moves.
                    stability = (logit > 1).sum() / max(1, (logit > -1).sum())
                    yield logit > 0, float(confidence), float(stability)

    box = [float(v) for v in _bounds(lasso)]
    logits, scores = predict(input_boxes=[[box]])
    base = choose_mask(logits[0] > 0, scores[0], inv, lasso)
    mask = clean_mask(add_parts(base, parts(), inv, lasso))
    image = Image.new("RGBA", (w, h), "white")
    image.putalpha(Image.fromarray((mask * 255).astype(np.uint8)))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()
