"""
AI Space Visual Transformation Service
Generates site-specific Before-to-After visualizations (Concepts A, B, C)
directly from the reported space's uploaded photograph and metadata.

Tier 1: Multimodal Image-to-Image AI (Gemini / OpenAI / HuggingFace) when an API key is configured.
Tier 2: Built-in Local Spatial Scene Synthesizer (Pillow + NumPy) that preserves the
        reported site's exact surroundings (buildings, trees, sky, walls, perspective)
        while transforming the neglected plot into 3 distinct architectural concepts.
"""

import base64
import json
import math
import os
import random
import urllib.error
import urllib.request
from typing import Dict, Optional, Tuple

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps


BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
DEFAULT_AFTER_IMAGES = {
    "A": "/assets/after_garden.jpg",
    "B": "/assets/after_play.jpg",
    "C": "/assets/after_learning.jpg",
}


def _load_env_key(key_name: str) -> Optional[str]:
    """Reads an API key from environment variables or optional .env file."""
    val = os.environ.get(key_name)
    if val:
        return val.strip()
    env_path = os.path.join(BASE_DIR, ".env")
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    if k.strip() == key_name:
                        return v.strip().strip('"').strip("'")
        except OSError:
            pass
    return None


def _build_concept_prompt(
    concept_key: str,
    space_title: str,
    location_name: str,
    ward: str,
    area_sqm: float,
    current_condition: str,
    space_type: str,
    primary_community_need: str,
    description: str = "",
) -> str:
    """Constructs a site-preserving architectural edit prompt for generative image-to-image APIs."""
    base_context = (
        f"Photorealistic architectural transformation of this exact urban site "
        f"('{space_title}' in {location_name}, {ward}, approx {area_sqm:.0f} sqm {space_type}, "
        f"currently {current_condition}). "
        f"CRITICAL: Keep the exact surrounding buildings, compound walls, trees, sky, neighboring streets, "
        f"camera angle, and perspective from the original photograph unchanged. "
        f"Only transform the neglected ground/plot area in the foreground/midground. "
    )
    if description:
        base_context += f"Site context: {description[:200]}. "

    if concept_key == "A":
        return (
            base_context
            + "Transform the neglected plot into a lush Community Pocket Garden & Urban Oasis: "
            "clear all weeds, trash, and rubble; add neat raised timber vegetable and flower planter beds "
            "with marigolds and leafy herbs, a clean permeable gravel and stone garden pathway, "
            "a shaded cedar timber pergola with warm string lights and wooden benches, and native shade shrubs. "
            "Natural daylight matching the original scene."
        )
    if concept_key == "B":
        return (
            base_context
            + "Transform the neglected plot into a vibrant Inclusive Children's Play & Family Recreation Zone: "
            "clear all debris and resurface with colorful poured-in-place EPDM safety rubber flooring "
            "(emerald green, sky blue, warm amber zones), add a natural timber play tower with slide, "
            "a modern swing frame, colorful tensioned shade sails overhead, a low child-safe perimeter railing "
            "with flowering border planters, and shaded parent benches. Natural daylight matching the original scene."
        )
    return (
        base_context
        + "Transform the neglected plot into an Open-Air Learning Pavilion & Skill Exchange Hub: "
        "clear all debris and pave with clean permeable stone plaza tiles; construct an open-air timber "
        "pavilion with angled rooftop solar panels, warm recessed LED lighting, communal wooden study tables "
        "and benches, an outdoor weatherproof community library bookshelf and whiteboard wall, "
        "and neat green border planters. Realistic lighting matching the original scene."
    )


def _try_gemini_image_edit(
    before_image_path: str,
    output_path: str,
    prompt: str,
) -> bool:
    """Attempts real image-to-image transformation via Gemini Multimodal Image Generation API."""
    api_key = _load_env_key("GEMINI_API_KEY") or _load_env_key("GOOGLE_API_KEY")
    if not api_key:
        return False

    try:
        with Image.open(before_image_path) as raw_img:
            img = ImageOps.exif_transpose(raw_img).convert("RGB")
        img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        from io import BytesIO
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=88)
        b64_img = base64.b64encode(buf.getvalue()).decode("ascii")

        models = [
            "gemini-2.5-flash-image",
            "gemini-2.0-flash-exp-image-generation",
        ]
        for model in models:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent?key={api_key}"
            )
            payload = {
                "contents": [
                    {
                        "parts": [
                            {"text": prompt},
                            {"inlineData": {"mimeType": "image/jpeg", "data": b64_img}},
                        ]
                    }
                ],
                "generationConfig": {
                    "responseModalities": ["IMAGE", "TEXT"],
                },
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                candidates = data.get("candidates", [])
                for cand in candidates:
                    for part in cand.get("content", {}).get("parts", []):
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            out_bytes = base64.b64decode(inline["data"])
                            with open(output_path, "wb") as f:
                                f.write(out_bytes)
                            return True
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError):
                continue
    except Exception:
        return False
    return False


def _try_openai_image_edit(
    before_image_path: str,
    output_path: str,
    prompt: str,
) -> bool:
    """Attempts image-to-image transformation via OpenAI Images Edit API if OPENAI_API_KEY is set."""
    api_key = _load_env_key("OPENAI_API_KEY")
    if not api_key:
        return False

    try:
        from io import BytesIO
        with Image.open(before_image_path) as raw_img:
            img = ImageOps.exif_transpose(raw_img).convert("RGBA")
            orig_size = ImageOps.exif_transpose(raw_img).size
        img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        png_buf = BytesIO()
        img.save(png_buf, format="PNG")
        png_bytes = png_buf.getvalue()

        boundary = f"----ReCityBoundary{os.urandom(8).hex()}"
        parts = []
        for field_name, field_val in [("model", "gpt-image-1"), ("prompt", prompt[:1000]), ("size", "1024x1024")]:
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field_name}"\r\n\r\n'
                f"{field_val}\r\n".encode("utf-8")
            )
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="site.png"\r\n'
            f"Content-Type: image/png\r\n\r\n".encode("utf-8")
            + png_bytes
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)

        req = urllib.request.Request(
            "https://api.openai.com/v1/images/edits",
            data=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        item = (data.get("data") or [{}])[0]
        if item.get("b64_json"):
            raw = base64.b64decode(item["b64_json"])
            gen_img = Image.open(BytesIO(raw)).convert("RGB")
            gen_img = gen_img.resize(orig_size, Image.Resampling.LANCZOS)
            gen_img.save(output_path, format="JPEG", quality=92)
            return True
    except Exception:
        return False
    return False


# ---------------------------------------------------------------------------
# Tier 2: Built-In Site-Preserving Spatial Scene Synthesizer (Pillow + NumPy)
# ---------------------------------------------------------------------------

def _estimate_plot_bounds(arr: "np.ndarray") -> Tuple[int, int]:
    """
    Analyzes vertical color/edge profile of the uploaded site photograph to locate:
    - horizon_y: where surrounding walls/buildings/sky transition into the neglected ground plot
    - road_y: where a clean front road/sidewalk begins (if present at bottom of frame)
    """
    h, w, _ = arr.shape
    r = arr[:, :, 0].astype(np.float32)
    g = arr[:, :, 1].astype(np.float32)
    b = arr[:, :, 2].astype(np.float32)

    lum = 0.299 * r + 0.587 * g + 0.114 * b
    maxc = np.maximum(np.maximum(r, g), b)
    minc = np.minimum(np.minimum(r, g), b)
    sat = np.divide(maxc - minc, np.maximum(maxc, 1.0), dtype=np.float32)
    sat = np.where(maxc > 1.0, sat, 0.0)

    # Sky mask: bright & blueish or bright overcast in upper portion
    is_sky = ((b > r + 8) & (lum > 110)) | ((lum > 195) & (sat < 0.22))
    sky_frac_row = is_sky.mean(axis=1)

    # Find lowest row in upper 55% with notable sky presence
    sky_rows = np.where(sky_frac_row[: int(h * 0.55)] > 0.12)[0]
    last_sky_row = int(sky_rows[-1]) if len(sky_rows) > 0 else int(h * 0.22)

    # Vertical vs horizontal edge energy per row to detect ground plane onset
    gx = np.abs(np.diff(lum, axis=1, prepend=lum[:, :1]))
    gy = np.abs(np.diff(lum, axis=0, prepend=lum[:1, :]))

    # Ground-like pixels: earthy browns, dry grass, weeds, gravel/rubble
    is_ground_hue = ((r >= b - 5) & (lum < 210)) | ((g > b + 6) & (lum < 190))
    ground_row_score = np.zeros(h, dtype=np.float32)
    for y in range(int(h * 0.34), int(h * 0.72)):
        # Ground has high horizontal micro-texture (gy) & earthy/weedy hue
        texture = float(np.mean(gy[y, :]) + 0.6 * np.mean(gx[y, :]))
        hue_ratio = float(np.mean(is_ground_hue[y, :]))
        ground_row_score[y] = hue_ratio * (1.0 + min(texture / 22.0, 1.5))

    # Locate horizon below sky and below top buildings
    search_start = max(int(h * 0.38), min(int(h * 0.52), last_sky_row + int(h * 0.12)))
    search_end = int(h * 0.60)
    horizon_y = int(h * 0.48)

    if search_end > search_start:
        # Smooth score and pick transition point where ground score crosses 65% of max ground score
        peak = float(np.max(ground_row_score[search_start:int(h * 0.72)]))
        for y in range(search_start, search_end):
            if ground_row_score[y] >= 0.72 * peak:
                horizon_y = y
                break
    horizon_y = max(int(h * 0.40), min(int(h * 0.57), horizon_y))

    # Detect clean paved road/curb strip at the very bottom (e.g. bottom 6-14% of photo)
    road_y = int(h * 0.94)
    for y in range(int(h * 0.93), int(h * 0.80), -1):
        row_sat = float(np.mean(sat[y, :]))
        row_tex = float(np.mean(gy[y, :]))
        if row_sat < 0.14 and row_tex < 14.0:
            road_y = y
        else:
            break
    road_y = max(int(h * 0.84), min(int(h * 0.96), road_y))

    return horizon_y, road_y


def _build_plot_mask(h: int, w: int, horizon_y: int, road_y: int, arr: Optional["np.ndarray"] = None) -> "np.ndarray":
    """Creates a smooth, perspective-shaped ground plot mask with feathered boundaries."""
    mask_img = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask_img)

    # Trapezoidal plot area (narrower at horizon, full width in foreground)
    top_inset = int(w * 0.04)
    bot_inset = int(w * 0.01)
    poly = [
        (top_inset, horizon_y),
        (w - top_inset, horizon_y),
        (w - bot_inset, road_y),
        (bot_inset, road_y),
    ]
    draw.polygon(poly, fill=245)

    # Feather mask smoothly so horizon and road edge blend organically
    feather_r = max(8, int(min(h, w) * 0.022))
    mask_img = mask_img.filter(ImageFilter.GaussianBlur(radius=feather_r))
    mask = np.asarray(mask_img, dtype=np.float32) / 255.0

    # Preserve bright sky/tall white walls if any protrude slightly into top of horizon
    if arr is not None:
        r = arr[:, :, 0].astype(np.float32)
        g = arr[:, :, 1].astype(np.float32)
        b = arr[:, :, 2].astype(np.float32)
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        # Only protect upper transition band
        upper_band = np.clip(1.0 - (np.arange(h, dtype=np.float32)[:, None] - horizon_y) / max(1.0, h * 0.12), 0.0, 1.0)
        bright_wall_or_sky = ((lum > 205) & (b > r - 10)).astype(np.float32)
        mask = mask * (1.0 - 0.65 * upper_band * bright_wall_or_sky)

    return np.clip(mask, 0.0, 1.0)


def _generate_ground_texture(
    h: int,
    w: int,
    horizon_y: int,
    road_y: int,
    concept_key: str,
    lum_field: "np.ndarray",
    seed: int = 42,
) -> "np.ndarray":
    """Generates a perspective-aware, shadow-preserving ground surface for Concept A, B, or C."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

    span = max(1.0, float(road_y - horizon_y))
    # Depth factor t in [0 (horizon) .. 1 (foreground)]
    t = np.clip((yy - horizon_y) / span, 0.0, 1.0)
    # Perspective coordinate (u, v)
    persp_scale = 0.25 + 0.75 * (t ** 1.35)
    cx = (xx - w * 0.5) / np.maximum(0.22, persp_scale)
    cy = (t ** 0.85) * 20.0

    noise = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    fine_noise = np.asarray(
        Image.fromarray(((noise * 30 + 128).clip(0, 255)).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2)),
        dtype=np.float32,
    ) / 255.0 - 0.5

    out = np.zeros((h, w, 3), dtype=np.float32)

    if concept_key == "A":
        # Lush emerald lawn + organic grass variation + curved gravel garden path
        base_r = 56.0 + 24.0 * fine_noise + 10.0 * np.sin(cx * 0.04 + cy * 0.8)
        base_g = 118.0 + 38.0 * fine_noise + 12.0 * np.cos(cx * 0.03 - cy * 0.6)
        base_b = 42.0 + 16.0 * fine_noise

        # Curved warm gravel pathway running from front-center toward back-right pergola
        path_center = w * (0.46 + 0.14 * (1.0 - t) + 0.05 * np.sin(t * math.pi * 1.4))
        path_half_w = w * (0.045 + 0.11 * (t ** 1.15))
        dist_path = np.abs(xx - path_center) / np.maximum(1.0, path_half_w)
        is_path = np.clip(1.0 - (dist_path - 0.85) * 5.0, 0.0, 1.0)

        gravel_grain = rng.normal(0.0, 14.0, (h, w)).astype(np.float32)
        path_r = 192.0 + gravel_grain + 10.0 * fine_noise
        path_g = 166.0 + gravel_grain + 8.0 * fine_noise
        path_b = 126.0 + gravel_grain + 6.0 * fine_noise

        # Dark timber-edged border along path
        is_edge = np.clip(1.0 - np.abs(dist_path - 0.96) * 14.0, 0.0, 1.0) * (1.0 - is_path * 0.5)

        out[:, :, 0] = base_r * (1 - is_path) + path_r * is_path
        out[:, :, 1] = base_g * (1 - is_path) + path_g * is_path
        out[:, :, 2] = base_b * (1 - is_path) + path_b * is_path

        out[:, :, 0] = out[:, :, 0] * (1 - is_edge) + 115.0 * is_edge
        out[:, :, 1] = out[:, :, 1] * (1 - is_edge) + 78.0 * is_edge
        out[:, :, 2] = out[:, :, 2] * (1 - is_edge) + 46.0 * is_edge

    elif concept_key == "B":
        # Vibrant EPDM poured-in-place safety rubber flooring with green lawn perimeter
        margin_x = np.abs(xx - w * 0.5) / (w * (0.34 + 0.14 * t))
        in_court = (margin_x < 0.92) & (t > 0.06) & (t < 0.93)
        court_blend = np.asarray(
            Image.fromarray((in_court.astype(np.uint8) * 255)).filter(ImageFilter.GaussianBlur(4)),
            dtype=np.float32,
        ) / 255.0

        # Geometric color zones on safety rubber court
        zone_diag = (cx / max(1.0, w * 0.35)) + (t * 1.4)
        sky_zone = (np.sin(zone_diag * 2.2) > 0.0).astype(np.float32)
        amber_circle = np.clip(1.0 - np.hypot((xx - w * 0.52) / (w * 0.18), (t - 0.52) / 0.24), 0.0, 1.0) > 0.35
        amber_f = amber_circle.astype(np.float32)

        granule = rng.normal(0.0, 7.0, (h, w)).astype(np.float32)
        # Base teal-blue + emerald court
        court_r = np.where(sky_zone > 0.5, 58.0, 48.0) + granule
        court_g = np.where(sky_zone > 0.5, 148.0, 168.0) + granule
        court_b = np.where(sky_zone > 0.5, 198.0, 118.0) + granule

        # Warm coral/amber activity zone highlight
        court_r = np.where(amber_f > 0.5, 232.0 + granule, court_r)
        court_g = np.where(amber_f > 0.5, 162.0 + granule, court_g)
        court_b = np.where(amber_f > 0.5, 58.0 + granule, court_b)

        # Crisp white safety court border line
        border_line = np.clip(1.0 - np.abs(margin_x - 0.90) * 28.0, 0.0, 1.0) * ((t > 0.06) & (t < 0.93))

        # Lush green lawn perimeter
        lawn_r = 62.0 + 20.0 * fine_noise
        lawn_g = 132.0 + 30.0 * fine_noise
        lawn_b = 52.0 + 14.0 * fine_noise

        out[:, :, 0] = lawn_r * (1 - court_blend) + court_r * court_blend
        out[:, :, 1] = lawn_g * (1 - court_blend) + court_g * court_blend
        out[:, :, 2] = lawn_b * (1 - court_blend) + court_b * court_blend

        out[:, :, 0] = out[:, :, 0] * (1 - border_line) + 238.0 * border_line
        out[:, :, 1] = out[:, :, 1] * (1 - border_line) + 242.0 * border_line
        out[:, :, 2] = out[:, :, 2] * (1 - border_line) + 240.0 * border_line

    else:
        # Concept C: Clean permeable stone plaza paving with perspective tile joints & green borders
        margin_x = np.abs(xx - w * 0.5) / (w * (0.36 + 0.14 * t))
        in_plaza = (margin_x < 0.88) & (t > 0.05) & (t < 0.95)
        plaza_blend = np.asarray(
            Image.fromarray((in_plaza.astype(np.uint8) * 255)).filter(ImageFilter.GaussianBlur(4)),
            dtype=np.float32,
        ) / 255.0

        tile_u = (cx / max(1.0, w * 0.075))
        tile_v = (t ** 0.72) * 14.0
        joint_u = np.abs((tile_u % 1.0) - 0.5) > 0.46
        joint_v = np.abs((tile_v % 1.0) - 0.5) > 0.45
        is_joint = (joint_u | joint_v).astype(np.float32)

        stone_var = ((np.floor(tile_u) * 7 + np.floor(tile_v) * 13) % 5) * 4.5 - 9.0
        granule = rng.normal(0.0, 6.0, (h, w)).astype(np.float32)
        pave_r = 166.0 + stone_var + granule - 28.0 * is_joint
        pave_g = 164.0 + stone_var + granule - 28.0 * is_joint
        pave_b = 158.0 + stone_var + granule - 26.0 * is_joint

        lawn_r = 58.0 + 22.0 * fine_noise
        lawn_g = 122.0 + 32.0 * fine_noise
        lawn_b = 48.0 + 14.0 * fine_noise

        out[:, :, 0] = lawn_r * (1 - plaza_blend) + pave_r * plaza_blend
        out[:, :, 1] = lawn_g * (1 - plaza_blend) + pave_g * plaza_blend
        out[:, :, 2] = lawn_b * (1 - plaza_blend) + pave_b * plaza_blend

    # Modulate generated ground texture by smoothed macro-luminance of the original site
    # so existing wall/tree shadows & sunlight direction stay consistent!
    lum_norm = np.clip(lum_field / max(1.0, float(np.median(lum_field[horizon_y:road_y, :]))), 0.55, 1.38)
    lum_factor = 0.58 + 0.42 * lum_norm
    out = out * lum_factor[:, :, None]
    return np.clip(out, 0, 255)


def _draw_foliage_cluster(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    rng: random.Random,
    leaf_palette: Tuple[Tuple[int, int, int], ...],
    flower_colors: Optional[Tuple[Tuple[int, int, int], ...]] = None,
    density: int = 28,
):
    """Draws organic, multi-layered textured botanical foliage with natural leaf highlights & delicate blossoms."""
    # Soft dark botanical undercarriage shadow
    draw.ellipse(
        [cx - rx * 0.95, cy - ry * 0.4, cx + rx * 0.95, cy + ry * 0.92],
        fill=(22, 54, 24, 195),
    )
    # Dense layered small irregular leaf clusters (dark base -> mid foliage -> sunlit tips)
    total_leaves = max(45, density * 3)
    for idx in range(total_leaves):
        ang = rng.uniform(0, math.tau)
        rad = math.sqrt(rng.uniform(0.0, 1.0))
        ox = math.cos(ang) * rx * rad
        oy = math.sin(ang) * ry * rad
        lw = rng.uniform(max(2.5, rx * 0.055), max(5.0, rx * 0.12))
        lh = lw * rng.uniform(0.65, 1.15)
        # Upper leaves catch more sunlight
        col = rng.choice(leaf_palette)
        if oy < -ry * 0.15:
            col = tuple(min(255, c + rng.randint(12, 28)) for c in col)
        elif oy > ry * 0.25:
            col = tuple(max(0, c - rng.randint(10, 22)) for c in col)
        draw.ellipse(
            [cx + ox - lw, cy + oy - lh, cx + ox + lw, cy + oy + lh],
            fill=(*col, 242),
        )
    if flower_colors:
        for _ in range(max(8, density // 2)):
            ang = rng.uniform(0, math.tau)
            rad = math.sqrt(rng.uniform(0.0, 0.85))
            ox = math.cos(ang) * rx * rad
            oy = math.sin(ang) * ry * 0.72 * rad - ry * 0.1
            rf = rng.uniform(max(1.8, rx * 0.025), max(3.2, rx * 0.052))
            fc = rng.choice(flower_colors)
            # Tiny 4-petal cluster so flowers look natural, not geometric dots
            for dx, dy in [(-rf * 0.55, 0), (rf * 0.55, 0), (0, -rf * 0.55), (0, rf * 0.55)]:
                draw.ellipse([cx + ox + dx - rf * 0.65, cy + oy + dy - rf * 0.65, cx + ox + dx + rf * 0.65, cy + oy + dy + rf * 0.65], fill=(*fc, 245))
            draw.ellipse([cx + ox - rf * 0.35, cy + oy - rf * 0.35, cx + ox + rf * 0.35, cy + oy + rf * 0.35], fill=(115, 74, 24, 245))


def _draw_raised_planter_bed(
    draw: ImageDraw.ImageDraw,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    depth_h: float,
    rng: random.Random,
    with_flowers: bool = True,
):
    """Draws a 3D perspective raised timber planter bed with soil, foliage, and contact shadow."""
    # Contact shadow
    draw.polygon(
        [(x1 - 6, y2 + 4), (x2 + 10, y2 + 6), (x2 + 16, y2 + depth_h + 12), (x1 - 2, y2 + depth_h + 9)],
        fill=(15, 28, 12, 85),
    )
    # Front timber wall
    draw.polygon(
        [(x1, y2), (x2, y2), (x2, y2 + depth_h), (x1, y2 + depth_h)],
        fill=(146, 98, 56, 255),
        outline=(94, 60, 32, 255),
    )
    # Horizontal timber plank seam
    mid_y = y2 + depth_h * 0.5
    draw.line([(x1, mid_y), (x2, mid_y)], fill=(102, 66, 36, 220), width=2)

    # Top timber rim & dark soil bed
    inset_x = (x2 - x1) * 0.05
    draw.polygon(
        [(x1 + inset_x, y1), (x2 - inset_x, y1), (x2, y2), (x1, y2)],
        fill=(166, 114, 68, 255),
        outline=(104, 68, 38, 255),
    )
    pad = max(4.0, (x2 - x1) * 0.04)
    draw.polygon(
        [(x1 + inset_x + pad, y1 + 3), (x2 - inset_x - pad, y1 + 3), (x2 - pad, y2 - 3), (x1 + pad, y2 - 3)],
        fill=(64, 46, 32, 255),
    )

    # Dense greenery inside planter
    leaf_palette = ((44, 112, 46), (62, 140, 56), (84, 162, 68), (34, 92, 40))
    flowers = ((245, 198, 42), (242, 134, 40), (236, 96, 122)) if with_flowers else None
    cx = (x1 + x2) * 0.5
    cy = (y1 + y2) * 0.5 - depth_h * 0.25
    _draw_foliage_cluster(
        draw,
        cx,
        cy,
        (x2 - x1) * 0.44,
        max(14.0, (y2 - y1) * 0.65 + depth_h * 0.4),
        rng,
        leaf_palette,
        flowers,
        density=38,
    )


def _draw_bench(draw: ImageDraw.ImageDraw, cx: float, cy: float, bw: float, bh: float):
    """Draws a shaded park bench in perspective."""
    # Shadow
    draw.ellipse([cx - bw * 0.58, cy + bh * 0.2, cx + bw * 0.58, cy + bh * 0.65], fill=(15, 25, 15, 90))
    # Steel legs
    draw.rectangle([cx - bw * 0.42, cy, cx - bw * 0.36, cy + bh * 0.42], fill=(45, 52, 56, 255))
    draw.rectangle([cx + bw * 0.36, cy, cx + bw * 0.42, cy + bh * 0.42], fill=(45, 52, 56, 255))
    # Backrest slats
    draw.rectangle([cx - bw * 0.48, cy - bh * 0.42, cx + bw * 0.48, cy - bh * 0.14], fill=(162, 106, 56, 255), outline=(96, 60, 28, 255))
    # Seat plank
    draw.polygon(
        [(cx - bw * 0.50, cy - bh * 0.08), (cx + bw * 0.50, cy - bh * 0.08),
         (cx + bw * 0.54, cy + bh * 0.12), (cx - bw * 0.54, cy + bh * 0.12)],
        fill=(182, 124, 70, 255),
        outline=(96, 60, 28, 255),
    )


def _render_concept_overlay(
    w: int,
    h: int,
    horizon_y: int,
    road_y: int,
    concept_key: str,
    seed: int = 42,
) -> Image.Image:
    """
    Renders a 2x supersampled RGBA overlay of architectural & landscape elements
    matched to the site's horizon_y and road_y perspective bounds.
    """
    S = 2  # Supersampling scale for crisp anti-aliased geometry
    W, H = w * S, h * S
    hy = horizon_y * S
    ry = road_y * S
    span = max(80, ry - hy)

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    rng = random.Random(seed + ord(concept_key))

    if concept_key == "A":
        # --- CONCEPT A: COMMUNITY POCKET GARDEN & URBAN OASIS ---
        # 1. Background cedar pergola on mid-right
        px1, px2 = int(W * 0.50), int(W * 0.88)
        ptop = hy - int(span * 0.14)
        pbot = hy + int(span * 0.46)
        post_w = max(8, int(W * 0.011))

        # Pergola soft ground shadow
        draw.polygon(
            [(px1 - 12, pbot), (px2 + 12, pbot), (px2 + 28, pbot + 22), (px1 + 8, pbot + 22)],
            fill=(15, 28, 12, 85),
        )
        # Climbing vine trellis on back posts
        draw.rectangle([px1, ptop + 20, px2, pbot], outline=(108, 72, 42, 160), width=3)
        leaf_pal = ((42, 118, 48), (64, 148, 58), (88, 170, 74))
        for vx in range(px1 + 18, px2 - 12, max(24, (px2 - px1) // 10)):
            _draw_foliage_cluster(draw, vx, ptop + (pbot - ptop) * 0.42, 24, 34, rng, leaf_pal, ((238, 118, 146), (248, 212, 68)), density=14)

        # Back & Front cedar posts
        for px in [px1, int((px1 + px2) * 0.5), px2 - post_w]:
            draw.rectangle([px, ptop, px + post_w, pbot], fill=(138, 86, 44, 255), outline=(88, 52, 24, 255))
        # Roof beams & rafters
        draw.polygon(
            [(px1 - 18, ptop), (px2 + 18, ptop - 6), (px2 + 8, ptop + 22), (px1 - 10, ptop + 26)],
            fill=(158, 102, 54, 255),
            outline=(92, 56, 28, 255),
        )
        for rx in range(px1, px2, max(22, (px2 - px1) // 11)):
            draw.line([(rx, ptop + 2), (rx - 10, ptop + 24)], fill=(112, 68, 34, 240), width=5)

        # Warm festoon string lights under pergola beams
        glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow_layer, "RGBA")
        num_lights = 11
        for i in range(num_lights):
            lx = px1 + 14 + (px2 - px1 - 28) * (i / max(1, num_lights - 1))
            sag = math.sin(i / max(1, num_lights - 1) * math.pi) * 14
            ly = ptop + 26 + sag
            gdraw.ellipse([lx - 18, ly - 18, lx + 18, ly + 18], fill=(255, 224, 128, 110))
            gdraw.ellipse([lx - 6, ly - 6, lx + 6, ly + 6], fill=(255, 248, 200, 245))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=4))
        layer = Image.alpha_composite(layer, glow_layer)
        draw = ImageDraw.Draw(layer, "RGBA")

        # Two neatly spaced benches inside pergola
        _draw_bench(draw, px1 + (px2 - px1) * 0.28, pbot - 8, (px2 - px1) * 0.30, 34)
        _draw_bench(draw, px1 + (px2 - px1) * 0.72, pbot - 6, (px2 - px1) * 0.30, 34)

        # 2. Raised Timber Planter Beds (left, mid-center, front-left, front-right)
        _draw_raised_planter_bed(
            draw, W * 0.08, hy + span * 0.14, W * 0.36, hy + span * 0.28, span * 0.09, rng, with_flowers=True
        )
        _draw_raised_planter_bed(
            draw, W * 0.16, hy + span * 0.42, W * 0.45, hy + span * 0.60, span * 0.11, rng, with_flowers=True
        )
        _draw_raised_planter_bed(
            draw, W * 0.05, hy + span * 0.70, W * 0.42, hy + span * 0.88, span * 0.11, rng, with_flowers=True
        )
        _draw_raised_planter_bed(
            draw, W * 0.63, hy + span * 0.62, W * 0.93, hy + span * 0.82, span * 0.11, rng, with_flowers=True
        )

        # 3. Charming wooden garden entry gate & community sign on front-right
        gx1, gx2 = int(W * 0.56), int(W * 0.67)
        gy_top, gy_bot = hy + int(span * 0.54), hy + int(span * 0.86)
        draw.rectangle([gx1, gy_top, gx1 + 10, gy_bot], fill=(142, 92, 48, 255), outline=(88, 52, 24, 255))
        draw.rectangle([gx2 - 10, gy_top, gx2, gy_bot], fill=(142, 92, 48, 255), outline=(88, 52, 24, 255))
        # Gate cross slats
        draw.rectangle([gx1 + 10, gy_top + 14, gx2 - 10, gy_bot - 8], fill=(168, 116, 68, 235), outline=(98, 62, 32, 255), width=3)
        draw.line([(gx1 + 12, gy_top + 16), (gx2 - 12, gy_bot - 10)], fill=(116, 74, 38, 255), width=5)
        draw.line([(gx2 - 12, gy_top + 16), (gx1 + 12, gy_bot - 10)], fill=(116, 74, 38, 255), width=5)

    elif concept_key == "B":
        # --- CONCEPT B: INCLUSIVE CHILDREN'S PLAY & FAMILY RECREATION ZONE ---
        # 1. Colorful Tensioned Shade Sails in mid-upper area
        sails = [
            ([(W * 0.36, hy - span * 0.10), (W * 0.58, hy - span * 0.16), (W * 0.50, hy + span * 0.06)], (244, 114, 72, 215)),
            ([(W * 0.52, hy - span * 0.14), (W * 0.74, hy - span * 0.08), (W * 0.64, hy + span * 0.08)], (45, 186, 174, 210)),
            ([(W * 0.64, hy - span * 0.18), (W * 0.84, hy - span * 0.10), (W * 0.76, hy + span * 0.04)], (246, 190, 52, 210)),
        ]
        # Steel support poles
        for px, py_top, py_bot in [
            (W * 0.36, hy - span * 0.10, hy + span * 0.25),
            (W * 0.58, hy - span * 0.16, hy + span * 0.22),
            (W * 0.74, hy - span * 0.08, hy + span * 0.28),
            (W * 0.84, hy - span * 0.10, hy + span * 0.25),
        ]:
            draw.line([(px, py_top), (px, py_bot)], fill=(110, 122, 130, 255), width=6)
        for pts, col in sails:
            draw.polygon(pts, fill=col, outline=(255, 255, 255, 160))

        # 2. Timber Play Tower & Slide on mid-left
        tx1, tx2 = int(W * 0.18), int(W * 0.33)
        ttop, tbot = hy - int(span * 0.18), hy + int(span * 0.52)
        # Shadow
        draw.ellipse([tx1 - 15, tbot - 14, tx2 + 65, tbot + 26], fill=(15, 25, 35, 80))
        # Tower posts & platform
        draw.rectangle([tx1, ttop + 35, tx1 + 12, tbot], fill=(156, 108, 62, 255), outline=(92, 58, 28, 255))
        draw.rectangle([tx2 - 12, ttop + 35, tx2, tbot], fill=(156, 108, 62, 255), outline=(92, 58, 28, 255))
        draw.rectangle([tx1, ttop + 95, tx2, ttop + 115], fill=(178, 128, 76, 255), outline=(92, 58, 28, 255))
        # Pitched roof
        draw.polygon(
            [(tx1 - 14, ttop + 42), ((tx1 + tx2) * 0.5, ttop), (tx2 + 14, ttop + 42)],
            fill=(232, 94, 68, 255),
            outline=(152, 48, 32, 255),
        )
        # Curved silver-blue slide extending right
        draw.polygon(
            [(tx2 - 6, ttop + 112), (tx2 + 18, ttop + 112), (tx2 + 86, tbot), (tx2 + 54, tbot)],
            fill=(218, 228, 236, 255),
            outline=(120, 134, 148, 255),
        )
        # Slide guard rails
        draw.line([(tx2 - 4, ttop + 104), (tx2 + 56, tbot - 8)], fill=(244, 178, 42, 255), width=6)
        draw.line([(tx2 + 16, ttop + 104), (tx2 + 84, tbot - 8)], fill=(244, 178, 42, 255), width=6)

        # 3. Modern Swing Frame on mid-right
        sx1, sx2 = int(W * 0.64), int(W * 0.86)
        stop, sbot = hy - int(span * 0.04), hy + int(span * 0.54)
        draw.ellipse([sx1 - 10, sbot - 12, sx2 + 10, sbot + 20], fill=(15, 25, 35, 75))
        # A-frame legs & top bar
        draw.line([(sx1, sbot), (sx1 + 26, stop)], fill=(96, 108, 120, 255), width=9)
        draw.line([(sx1 + 48, sbot + 8), (sx1 + 26, stop)], fill=(96, 108, 120, 255), width=9)
        draw.line([(sx2, sbot), (sx2 - 26, stop)], fill=(96, 108, 120, 255), width=9)
        draw.line([(sx2 - 48, sbot + 8), (sx2 - 26, stop)], fill=(96, 108, 120, 255), width=9)
        draw.line([(sx1 + 24, stop), (sx2 - 24, stop)], fill=(76, 88, 98, 255), width=11)
        # Two suspended swings
        for swx, seat_col in [(sx1 + (sx2 - sx1) * 0.36, (238, 86, 68, 255)), (sx1 + (sx2 - sx1) * 0.64, (56, 168, 224, 255))]:
            draw.line([(swx - 14, stop + 4), (swx - 14, sbot - 36)], fill=(70, 74, 80, 255), width=3)
            draw.line([(swx + 14, stop + 4), (swx + 14, sbot - 36)], fill=(70, 74, 80, 255), width=3)
            draw.rounded_rectangle([swx - 18, sbot - 40, swx + 18, sbot - 28], radius=4, fill=seat_col)

        # 4. Parent benches in center background
        _draw_bench(draw, W * 0.48, hy + span * 0.30, W * 0.11, 34)
        _draw_bench(draw, W * 0.56, hy + span * 0.34, W * 0.11, 34)

        # 5. Low child-safe perimeter fence & colorful mural panels + front shrub border
        fy_top = hy + int(span * 0.68)
        fy_bot = hy + int(span * 0.86)
        fx1, fx2 = int(W * 0.04), int(W * 0.96)
        gate_l, gate_r = int(W * 0.45), int(W * 0.55)
        for seg_a, seg_b in [(fx1, gate_l), (gate_r, fx2)]:
            draw.rectangle([seg_a, fy_top, seg_b, fy_bot], fill=(226, 232, 238, 165), outline=(124, 134, 144, 255), width=3)
            # Vertical balusters
            for bx in range(seg_a, seg_b, max(16, (seg_b - seg_a) // 18)):
                draw.line([(bx, fy_top), (bx, fy_bot)], fill=(138, 148, 158, 235), width=3)
            # Playful painted panel strip
            mural_col = (56, 178, 132, 225) if seg_a == fx1 else (58, 148, 214, 225)
            draw.rectangle([seg_a + 12, fy_top + 14, seg_b - 12, fy_bot - 6], fill=mural_col, outline=(255, 255, 255, 190), width=2)

        # Flowering shrub border along front curb
        leaf_pal = ((48, 128, 52), (72, 156, 66), (92, 174, 78))
        flower_pal = ((192, 118, 224), (242, 168, 72), (242, 108, 136))
        for sx in [W * 0.09, W * 0.22, W * 0.35, W * 0.66, W * 0.79, W * 0.91]:
            _draw_foliage_cluster(draw, sx, fy_bot + 4, W * 0.055, span * 0.08, rng, leaf_pal, flower_pal, density=20)

    else:
        # --- CONCEPT C: OPEN-AIR LEARNING PAVILION & SKILL EXCHANGE HUB ---
        # 1. Open-Air Timber Pavilion with angled Solar-Panel Roof
        px1, px2 = int(W * 0.16), int(W * 0.84)
        roof_y_l = hy - int(span * 0.14)
        roof_y_r = hy - int(span * 0.32)
        pbot = hy + int(span * 0.56)

        # Soft ground shadow under pavilion
        draw.polygon(
            [(px1 - 14, pbot - 12), (px2 + 14, pbot - 12), (px2 + 24, pbot + 26), (px1 - 24, pbot + 26)],
            fill=(18, 24, 30, 95),
        )

        # Warm glowing interior lighting under pavilion roof
        glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow_layer, "RGBA")
        gdraw.polygon(
            [(px1 + 16, roof_y_l + 32), (px2 - 16, roof_y_r + 34), (px2 - 20, pbot - 6), (px1 + 20, pbot - 6)],
            fill=(255, 212, 132, 72),
        )
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=14))
        layer = Image.alpha_composite(layer, glow_layer)
        draw = ImageDraw.Draw(layer, "RGBA")

        # Back timber workshop wall + backlit whiteboard
        wb_x1, wb_x2 = int(W * 0.34), int(W * 0.64)
        wb_y1, wb_y2 = hy + int(span * 0.02), hy + int(span * 0.32)
        draw.rectangle([wb_x1 - 14, wb_y1 - 18, wb_x2 + 14, pbot - 16], fill=(142, 92, 50, 245), outline=(88, 54, 28, 255), width=3)
        draw.rounded_rectangle([wb_x1, wb_y1, wb_x2, wb_y2], radius=6, fill=(248, 250, 252, 248), outline=(188, 198, 208, 255), width=3)
        # Subtle mind-map sketch lines on whiteboard
        draw.line([(wb_x1 + 30, (wb_y1 + wb_y2) * 0.5), (wb_x2 - 40, (wb_y1 + wb_y2) * 0.5)], fill=(120, 144, 168, 160), width=3)
        draw.rectangle([wb_x1 + 36, wb_y1 + 22, wb_x1 + 112, wb_y1 + 52], outline=(16, 148, 112, 180), width=3)

        # Timber bookshelves on right side of pavilion
        bx1, bx2 = int(W * 0.68), int(W * 0.80)
        by1, by2 = hy + int(span * 0.04), pbot - 12
        draw.rectangle([bx1, by1, bx2, by2], fill=(152, 102, 56, 255), outline=(92, 58, 28, 255), width=3)
        book_cols = [(220, 78, 66), (48, 146, 198), (236, 178, 52), (56, 168, 108), (146, 98, 198)]
        for row_i in range(3):
            sy = by1 + 14 + row_i * ((by2 - by1 - 24) // 3)
            draw.line([(bx1 + 4, sy + 24), (bx2 - 4, sy + 24)], fill=(92, 58, 28, 255), width=4)
            for bkx in range(bx1 + 8, bx2 - 12, 11):
                bc = rng.choice(book_cols)
                bh = rng.randint(14, 21)
                draw.rectangle([bkx, sy + 22 - bh, bkx + 7, sy + 22], fill=(*bc, 245))

        # Communal wooden study tables & benches in center
        tx1, tx2 = int(W * 0.36), int(W * 0.62)
        ty_top, ty_bot = hy + int(span * 0.36), hy + int(span * 0.52)
        draw.polygon(
            [(tx1 + 18, ty_top), (tx2 - 18, ty_top), (tx2, ty_bot), (tx1, ty_bot)],
            fill=(186, 132, 78, 255),
            outline=(108, 68, 34, 255),
        )
        # Table legs
        draw.rectangle([tx1 + 12, ty_bot, tx1 + 22, pbot + 4], fill=(92, 58, 28, 255))
        draw.rectangle([tx2 - 22, ty_bot, tx2 - 12, pbot + 4], fill=(92, 58, 28, 255))
        _draw_bench(draw, (tx1 + tx2) * 0.5, ty_bot + 16, (tx2 - tx1) * 0.78, 28)

        # Main cedar support columns (outer edges + side posts behind whiteboard/bookshelf so center stays open)
        for col_x, col_top in [
            (px1, roof_y_l + 24),
            (int(px1 + (px2 - px1) * 0.14), int(roof_y_l + (roof_y_r - roof_y_l) * 0.14) + 24),
            (int(px1 + (px2 - px1) * 0.94), int(roof_y_l + (roof_y_r - roof_y_l) * 0.94) + 24),
            (px2 - 14, roof_y_r + 24),
        ]:
            draw.rectangle([col_x, col_top, col_x + 14, pbot], fill=(144, 92, 48, 255), outline=(88, 52, 24, 255))

        # Angled Solar-Panel Roof canopy
        roof_poly = [
            (px1 - 22, roof_y_l + 24),
            (px2 + 22, roof_y_r + 24),
            (px2 + 8, roof_y_r - 22),
            (px1 - 8, roof_y_l - 8),
        ]
        draw.polygon(roof_poly, fill=(38, 56, 82, 252), outline=(176, 134, 86, 255), width=5)
        # Solar cell grid lines across roof
        for i in range(1, 9):
            frac = i / 9.0
            rx_b = (px1 - 14) + ((px2 + 14) - (px1 - 14)) * frac
            ry_b = (roof_y_l + 20) + ((roof_y_r + 20) - (roof_y_l + 20)) * frac
            rx_t = (px1 - 4) + ((px2 + 4) - (px1 - 4)) * frac
            ry_t = (roof_y_l - 6) + ((roof_y_r - 20) - (roof_y_l - 6)) * frac
            draw.line([(rx_b, ry_b), (rx_t, ry_t)], fill=(124, 158, 198, 195), width=3)

        # Warm under-eave LED dots
        for i in range(12):
            frac = (i + 0.5) / 12.0
            lx = px1 + (px2 - px1) * frac
            ly = roof_y_l + 28 + (roof_y_r - roof_y_l) * frac
            draw.ellipse([lx - 5, ly - 5, lx + 5, ly + 5], fill=(255, 236, 168, 245))

        # 2. Foreground border planter beds framing plaza entrance
        _draw_raised_planter_bed(
            draw, W * 0.04, hy + span * 0.68, W * 0.34, hy + span * 0.88, span * 0.10, rng, with_flowers=True
        )
        _draw_raised_planter_bed(
            draw, W * 0.66, hy + span * 0.68, W * 0.96, hy + span * 0.88, span * 0.10, rng, with_flowers=True
        )

    # Downsample 2x -> 1x with crisp anti-aliasing
    return layer.resize((w, h), Image.Resampling.LANCZOS)


def _synthesize_local_after_image(
    before_image_path: str,
    output_path: str,
    concept_key: str,
    seed: int = 42,
) -> bool:
    """
    Pure-local, deterministic site-preserving image transformation.
    Preserves the reported site's real buildings, trees, sky, walls, and road,
    while transforming the neglected ground plot into Concept A, B, or C.
    """
    with Image.open(before_image_path) as raw_img:
        orig = ImageOps.exif_transpose(raw_img).convert("RGB")
    max_dim = 1200
    if max(orig.size) > max_dim:
        orig.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    w, h = orig.size

    if HAS_NUMPY:
        arr = np.asarray(orig, dtype=np.float32)
        horizon_y, road_y = _estimate_plot_bounds(arr)
        plot_mask = _build_plot_mask(h, w, horizon_y, road_y, arr=arr)

        # Extract smooth macro-luminance field from original site
        lum_orig = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        lum_smooth = np.asarray(
            Image.fromarray(lum_orig.clip(0, 255).astype(np.uint8)).filter(
                ImageFilter.GaussianBlur(radius=max(10, int(min(h, w) * 0.025)))
            ),
            dtype=np.float32,
        )

        ground_tex = _generate_ground_texture(
            h=h,
            w=w,
            horizon_y=horizon_y,
            road_y=road_y,
            concept_key=concept_key,
            lum_field=lum_smooth,
            seed=seed,
        )

        # Blend revitalized ground texture into the detected plot mask
        blended = arr * (1.0 - plot_mask[:, :, None]) + ground_tex * plot_mask[:, :, None]
        base_img = Image.fromarray(blended.clip(0, 255).astype(np.uint8), mode="RGB").convert("RGBA")
    else:
        # Pure-Pillow fallback if numpy is absent
        horizon_y = int(h * 0.48)
        road_y = int(h * 0.92)
        base_img = orig.convert("RGBA")
        tint_colors = {
            "A": (46, 128, 56, 175),
            "B": (48, 152, 188, 175),
            "C": (152, 154, 148, 175),
        }
        ground_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(ground_layer, "RGBA")
        gdraw.polygon(
            [(int(w * 0.04), horizon_y), (int(w * 0.96), horizon_y), (w, road_y), (0, road_y)],
            fill=tint_colors.get(concept_key, (46, 128, 56, 175)),
        )
        ground_layer = ground_layer.filter(ImageFilter.GaussianBlur(radius=8))
        base_img = Image.alpha_composite(base_img, ground_layer)

    # Composite architectural & landscape elements onto the transformed ground
    overlay = _render_concept_overlay(w, h, horizon_y, road_y, concept_key, seed=seed)
    composed = Image.alpha_composite(base_img, overlay).convert("RGB")

    # Concept-specific atmospheric lighting polish (preserves real site identity)
    if concept_key == "A":
        # Subtle sunny golden-hour warmth
        composed = ImageEnhance.Color(composed).enhance(1.08)
        composed = ImageEnhance.Brightness(composed).enhance(1.03)
    elif concept_key == "B":
        # Crisp bright daylight vibrancy
        composed = ImageEnhance.Color(composed).enhance(1.10)
        composed = ImageEnhance.Contrast(composed).enhance(1.04)
    else:
        # Clean twilight/evening study ambiance with slightly richer cool-warm contrast
        composed = ImageEnhance.Color(composed).enhance(1.05)
        composed = ImageEnhance.Contrast(composed).enhance(1.05)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    composed.save(output_path, format="JPEG", quality=92)
    return True


def generate_concept_visuals(
    before_image_path: Optional[str],
    space_title: str,
    location_name: str,
    ward: str,
    area_sqm: float,
    current_condition: str,
    space_type: str,
    primary_community_need: str,
    description: str = "",
    token: Optional[str] = None,
) -> Dict[str, str]:
    """
    Generates 3 space-specific 'After' visualization URLs (/uploads/after_<token>_<A|B|C>.jpg)
    for Concepts A, B, and C using the uploaded 'Before' photograph.

    If no custom photograph was uploaded (default seeded '/assets/before_plot.jpg'),
    returns the matching default concept assets.
    """
    if not before_image_path or not os.path.exists(before_image_path):
        return dict(DEFAULT_AFTER_IMAGES)

    # If the space uses the default demo asset, its matching 3 after assets are already exact pairs
    norm_path = os.path.normpath(before_image_path)
    if norm_path.endswith(os.path.normpath(os.path.join("assets", "before_plot.jpg"))):
        return dict(DEFAULT_AFTER_IMAGES)

    os.makedirs(UPLOADS_DIR, exist_ok=True)
    viz_token = token or os.urandom(4).hex()
    seed = abs(hash(f"{space_title}:{location_name}:{viz_token}")) % 100000

    results: Dict[str, str] = {}
    for key in ("A", "B", "C"):
        filename = f"after_{viz_token}_{key}.jpg"
        out_path = os.path.join(UPLOADS_DIR, filename)

        prompt = _build_concept_prompt(
            concept_key=key,
            space_title=space_title,
            location_name=location_name,
            ward=ward,
            area_sqm=area_sqm,
            current_condition=current_condition,
            space_type=space_type,
            primary_community_need=primary_community_need,
            description=description,
        )

        # Tier 1: Cloud Generative Image-to-Image AI (if API keys configured)
        success = (
            _try_gemini_image_edit(before_image_path, out_path, prompt)
            or _try_openai_image_edit(before_image_path, out_path, prompt)
        )

        # Tier 2: Built-in Site-Preserving Spatial Scene Synthesizer (guaranteed fallback)
        if not success:
            try:
                success = _synthesize_local_after_image(
                    before_image_path=before_image_path,
                    output_path=out_path,
                    concept_key=key,
                    seed=seed,
                )
            except Exception as err:
                print(f"[WARN] Local visual synthesis failed for Concept {key}: {err}")
                success = False

        results[key] = f"/uploads/{filename}" if success else DEFAULT_AFTER_IMAGES[key]

    return results
