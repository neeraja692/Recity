"""
AI Space Visual Transformation Service
Generates site-specific Before-to-After visualizations (Concepts A, B, C)
directly from the reported space's uploaded photograph and metadata.

Pipeline:
1. Tier 1 (Cloud Multimodal Image-to-Image AI, when API key is configured):
   - Gemini (`GEMINI_API_KEY` / `GOOGLE_API_KEY`)
   - OpenAI (`OPENAI_API_KEY`)
   - Hugging Face Inference (`HF_TOKEN`)
2. Tier 2 (Built-in Zero-Key Site-Preserving Spatial Visualizer):
   - Step A: Detects the site's wall/building horizon and front road/curb, then
     clears all overgrown weeds, debris, and rubble from the ground plot while
     preserving the site's natural shadows and surrounding architecture/trees/sky.
   - Step B: Perspective-warps (`QUAD`) and composites photorealistic Concept A/B/C
     transformations onto the cleared ground plot without foreign buildings or signage.
"""

import base64
import json
import os
import urllib.error
import urllib.request
from io import BytesIO
from typing import Dict, Optional, Tuple

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps


BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
ASSETS_DIR = os.path.join(BASE_DIR, "frontend", "assets")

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
        f"First completely clear all overgrown weeds, rubble, trash, and debris from the ground plot "
        f"right up to the base of the boundary walls/buildings, and then build the transformation on the cleared ground. "
    )
    if description:
        base_context += f"Site context: {description[:200]}. "

    if concept_key == "A":
        return (
            base_context
            + "Transform the cleared plot into a lush Community Pocket Garden & Urban Oasis: "
            "add neat raised timber vegetable and flower planter beds with marigolds and leafy herbs, "
            "a clean permeable gravel and stone garden pathway, a shaded cedar timber pergola with warm string lights "
            "and wooden benches, and native shade shrubs. Natural daylight matching the original scene."
        )
    if concept_key == "B":
        return (
            base_context
            + "Transform the cleared plot into a vibrant Inclusive Children's Play & Family Recreation Zone: "
            "resurface the cleared ground with colorful poured-in-place EPDM safety rubber flooring "
            "(emerald green, sky blue, warm amber zones), add a natural timber play tower with slide, "
            "a modern swing frame, colorful tensioned shade sails overhead, a low child-safe perimeter railing "
            "with flowering border planters, and shaded parent benches. Natural daylight matching the original scene."
        )
    return (
        base_context
        + "Transform the cleared plot into an Open-Air Learning Pavilion & Skill Exchange Hub: "
        "pave the cleared ground with clean permeable stone plaza tiles; construct an open-air timber "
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
                for cand in data.get("candidates", []):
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
        with Image.open(before_image_path) as raw_img:
            transposed = ImageOps.exif_transpose(raw_img)
            orig_size = transposed.size
            img = transposed.convert("RGBA")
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


def _try_hf_image_edit(
    before_image_path: str,
    output_path: str,
    prompt: str,
) -> bool:
    """Attempts image-to-image transformation via Hugging Face Inference API if HF_TOKEN is set."""
    hf_token = _load_env_key("HF_TOKEN") or _load_env_key("HUGGINGFACE_API_KEY")
    if not hf_token:
        return False

    try:
        with Image.open(before_image_path) as raw_img:
            transposed = ImageOps.exif_transpose(raw_img)
            orig_size = transposed.size
            img = transposed.convert("RGB")
        img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=90)
        b64_img = base64.b64encode(buf.getvalue()).decode("ascii")

        for model in ("black-forest-labs/FLUX.1-Kontext-dev", "timbrooks/instruct-pix2pix"):
            url = f"https://router.huggingface.co/hf-inference/models/{model}"
            payload = {"inputs": b64_img, "parameters": {"prompt": prompt[:500]}}
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {hf_token}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=50) as resp:
                    ctype = resp.headers.get("content-type", "")
                    if "image" in ctype:
                        raw = resp.read()
                        gen_img = Image.open(BytesIO(raw)).convert("RGB")
                        gen_img = gen_img.resize(orig_size, Image.Resampling.LANCZOS)
                        gen_img.save(output_path, format="JPEG", quality=92)
                        return True
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
                continue
    except Exception:
        return False
    return False


# ---------------------------------------------------------------------------
# Tier 2: Site-Preserving Ground-Clear + Photorealistic Plot Compositor
# ---------------------------------------------------------------------------

def _estimate_plot_bounds(arr: "np.ndarray") -> Tuple[int, int]:
    """
    Locates:
    - horizon_y: where surrounding buildings/walls/sky end and neglected ground/weeds begin
    - road_y: where a clean foreground road/curb strip starts at the bottom of the frame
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

    gy = np.abs(np.diff(lum, axis=0, prepend=lum[:1, :]))

    # Scan from 35% to 54% height for onset of earthy/weedy ground texture below wall/buildings
    horizon_y = int(h * 0.41)
    x_l, x_r = int(w * 0.15), int(w * 0.85)
    for y in range(int(h * 0.35), int(h * 0.54)):
        warm_or_green = ((g[y, x_l:x_r] - b[y, x_l:x_r]) > 10) | ((r[y, x_l:x_r] - b[y, x_l:x_r]) > 14)
        row_tex = float(np.mean(gy[y, x_l:x_r]))
        if float(np.mean(warm_or_green)) > 0.50 and row_tex > 10.0:
            horizon_y = y
            break
    horizon_y = max(int(h * 0.36), min(int(h * 0.54), horizon_y))

    # Detect clean paved road/curb strip at the bottom
    road_y = int(h * 0.92)
    for y in range(int(h * 0.94), int(h * 0.80), -1):
        row_sat = float(np.mean(sat[y, :]))
        row_tex = float(np.mean(gy[y, :]))
        if row_sat < 0.15 and row_tex < 15.0:
            road_y = y
        else:
            break
    road_y = max(int(h * 0.84), min(int(h * 0.95), road_y))

    return horizon_y, road_y


def _clear_ground_layer(
    orig: Image.Image,
    horizon_y: int,
    road_y: int,
    concept_key: str,
    seed: int,
) -> Image.Image:
    """
    Step 1: Clears overgrown weeds, rubble, and trash from the neglected plot
    right up to the boundary wall/horizon while preserving macro-shadows and
    leaving buildings, trees, sky, and front road untouched.
    """
    w, h = orig.size
    if not HAS_NUMPY:
        return orig.copy()

    arr = np.asarray(orig, dtype=np.float32)
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    lum_smooth = np.asarray(
        Image.fromarray(lum.clip(0, 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(radius=max(10, int(min(h, w) * 0.025)))
        ),
        dtype=np.float32,
    )
    lum_med = max(1.0, float(np.median(lum_smooth[horizon_y:road_y, :])))
    lum_factor = 0.65 + 0.35 * np.clip(lum_smooth / lum_med, 0.55, 1.35)

    clear_poly = Image.new("L", (w, h), 0)
    ImageDraw.Draw(clear_poly).polygon(
        [(0, horizon_y), (w, horizon_y), (w, road_y), (0, road_y)],
        fill=255,
    )
    clear_mask = np.asarray(
        clear_poly.filter(ImageFilter.GaussianBlur(radius=max(6, int(min(h, w) * 0.015)))),
        dtype=np.float32,
    ) / 255.0

    rng = np.random.default_rng(seed)
    tex_noise = rng.normal(0.0, 5.0, (h, w)).astype(np.float32)

    base_colors = {
        "A": np.array([96.0, 124.0, 62.0], dtype=np.float32),   # clean leveled garden turf/earth
        "B": np.array([82.0, 136.0, 68.0], dtype=np.float32),   # clean mowed park grass
        "C": np.array([150.0, 146.0, 138.0], dtype=np.float32), # clean leveled stone plaza
    }
    base_col = base_colors.get(concept_key, base_colors["A"])
    cleared_ground = (base_col[None, None, :] + tex_noise[:, :, None]) * lum_factor[:, :, None]
    cleared_arr = arr * (1.0 - clear_mask[:, :, None]) + cleared_ground * clear_mask[:, :, None]
    return Image.fromarray(cleared_arr.clip(0, 255).astype(np.uint8))


def _composite_photorealistic_concept(
    cleared_img: Image.Image,
    horizon_y: int,
    road_y: int,
    concept_key: str,
) -> Optional[Image.Image]:
    """
    Step 2: Extracts ONLY the photorealistic park/garden/playground/pavilion
    transformation (removing foreign buildings, streets, cars, and signage)
    and warps it via QUAD perspective mapping onto the site's cleared ground.
    """
    ref_map = {"A": "garden", "B": "play", "C": "learning"}
    name = ref_map.get(concept_key, "garden")
    before_path = os.path.join(ASSETS_DIR, "before_plot.jpg")
    after_path = os.path.join(ASSETS_DIR, f"after_{name}.jpg")
    if not (os.path.exists(before_path) and os.path.exists(after_path) and HAS_NUMPY):
        return None

    with Image.open(before_path) as b_raw:
        before_ref = np.asarray(b_raw.convert("RGB"), dtype=np.float32)
    with Image.open(after_path) as a_raw:
        ref_img = a_raw.convert("RGB")

    rw, rh = ref_img.size
    if before_ref.shape[:2] != (rh, rw):
        return None

    # Cleanly remove local signage text so generated visuals are site-neutral
    if name == "garden":
        patch = ref_img.crop((int(rw * 0.84), int(rh * 0.56), int(rw * 0.91), int(rh * 0.67))).resize(
            (int(rw * 0.085), int(rh * 0.12)), Image.Resampling.LANCZOS
        )
        p_mask = Image.new("L", patch.size, 0)
        ImageDraw.Draw(p_mask).ellipse([2, 2, patch.width - 2, patch.height - 2], fill=255)
        ref_img.paste(patch, (int(rw * 0.748), int(rh * 0.615)), p_mask.filter(ImageFilter.GaussianBlur(4)))
    elif name == "play":
        patch = ref_img.crop((int(rw * 0.57), int(rh * 0.67), int(rw * 0.635), int(rh * 0.79))).resize(
            (int(rw * 0.068), int(rh * 0.12)), Image.Resampling.LANCZOS
        )
        ref_img.paste(patch, (int(rw * 0.642), int(rh * 0.665)))
    elif name == "learning":
        patch = ref_img.crop((int(rw * 0.74), int(rh * 0.73), int(rw * 0.82), int(rh * 0.82))).resize(
            (int(rw * 0.075), int(rh * 0.095)), Image.Resampling.LANCZOS
        )
        ref_img.paste(patch, (int(rw * 0.638), int(rh * 0.725)))

    ref_arr = np.asarray(ref_img, dtype=np.float32)
    diff = np.mean(np.abs(ref_arr - before_ref), axis=2)
    ry_grid, xx_grid = np.mgrid[0:rh, 0:rw]

    if name == "garden":
        quad = (rw * 0.16, rh * 0.33, rw * 0.04, rh * 0.86, rw * 0.92, rh * 0.86, rw * 0.85, rh * 0.33)
        # Keep foreground + trellis + pergola solidly opaque; exclude distant cars behind top-right gap
        is_pergola_roof = (xx_grid > rw * 0.54) & (xx_grid < rw * 0.87) & (ry_grid > rh * 0.33) & (ry_grid < rh * 0.45) & (diff > 14.0)
        is_struct = ((diff > 20.0) | (ry_grid > rh * 0.49) | is_pergola_roof) & ~(
            (xx_grid > rw * 0.72) & (ry_grid > rh * 0.41) & (ry_grid < rh * 0.49) & (diff < 22.0)
        )
    elif name == "play":
        quad = (rw * 0.19, rh * 0.31, rw * 0.04, rh * 0.83, rw * 0.93, rh * 0.83, rw * 0.83, rh * 0.31)
        max_c = np.max(ref_arr, axis=2)
        min_c = np.min(ref_arr, axis=2)
        sat = np.divide(max_c - min_c, np.maximum(max_c, 1.0))
        # Wooden play tower (warm wood tone), colorful shade sails, swing arch, and playground floor
        is_tower = (xx_grid > rw * 0.27) & (xx_grid < rw * 0.43) & (ry_grid > rh * 0.32) & (ref_arr[:, :, 0] > ref_arr[:, :, 2] + 15) & (diff > 24.0)
        is_sail = (ry_grid > rh * 0.36) & (ry_grid < rh * 0.47) & (sat > 0.22) & (diff > 24.0)
        is_swing = (xx_grid > rw * 0.58) & (xx_grid < rw * 0.85) & (ry_grid > rh * 0.37) & (ry_grid < rh * 0.48) & (diff > 22.0)
        is_struct = (ry_grid > rh * 0.43) | is_tower | is_sail | is_swing
    else:
        quad = (rw * 0.16, rh * 0.30, rw * 0.03, rh * 0.87, rw * 0.94, rh * 0.87, rw * 0.88, rh * 0.30)
        r_c, b_c = ref_arr[:, :, 0], ref_arr[:, :, 2]
        is_twilight_sky = (b_c > r_c + 18) & (ry_grid < rh * 0.45)
        # Keep angled solar pavilion roof solid & crisp
        # Roof top edge goes from (0.18, 0.43) to (0.88, 0.30); bottom edge ~(0.18, 0.48) to (0.88, 0.36)
        x_frac = np.clip((xx_grid - rw * 0.17) / max(1.0, rw * 0.71), 0.0, 1.0)
        roof_top = rh * (0.43 - 0.13 * x_frac)
        roof_bot = rh * (0.49 - 0.11 * x_frac)
        is_solar_roof = (xx_grid >= rw * 0.17) & (xx_grid <= rw * 0.88) & (ry_grid >= roof_top) & (ry_grid <= roof_bot)
        is_struct = (((diff > 22.0) | (ry_grid > rh * 0.46) | is_solar_roof) & ~is_twilight_sky)

    uw, uh = cleared_img.size
    top_y = max(0, horizon_y - int((road_y - horizon_y) * 0.15))
    target_h = max(20, road_y - top_y)

    warped_ref = ref_img.transform((uw, target_h), Image.Transform.QUAD, quad, resample=Image.Resampling.BICUBIC)
    mask_img = Image.fromarray((is_struct.astype(np.uint8) * 255))
    warped_mask = mask_img.transform((uw, target_h), Image.Transform.QUAD, quad, resample=Image.Resampling.BILINEAR)
    warped_mask = warped_mask.filter(ImageFilter.GaussianBlur(radius=3))

    full_fg = Image.new("RGB", (uw, uh), (0, 0, 0))
    full_fg.paste(warped_ref, (0, top_y))
    full_alpha = Image.new("L", (uw, uh), 0)
    full_alpha.paste(warped_mask, (0, top_y))

    return Image.composite(full_fg, cleared_img, full_alpha)


def _synthesize_local_after_image(
    before_image_path: str,
    output_path: str,
    concept_key: str,
    seed: int = 42,
) -> bool:
    """
    Zero-key site-preserving visual transformation:
    1. Clears weeds/rubble from the reported site's ground up to the horizon/wall.
    2. Composites a perspective-warped photorealistic transformation for Concept A/B/C
       while keeping the reported site's real buildings, trees, sky, and front road intact.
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
    else:
        horizon_y, road_y = int(h * 0.42), int(h * 0.90)

    cleared = _clear_ground_layer(orig, horizon_y, road_y, concept_key, seed=seed)
    composed = _composite_photorealistic_concept(cleared, horizon_y, road_y, concept_key)
    if composed is None:
        composed = cleared

    # Subtle ambient lighting polish matched to concept
    if concept_key == "A":
        composed = ImageEnhance.Color(composed).enhance(1.05)
    elif concept_key == "B":
        composed = ImageEnhance.Color(composed).enhance(1.06)
    else:
        composed = ImageEnhance.Contrast(composed).enhance(1.03)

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

        # Tier 1: Cloud Multimodal Image-to-Image AI (when API key is configured)
        success = (
            _try_gemini_image_edit(before_image_path, out_path, prompt)
            or _try_openai_image_edit(before_image_path, out_path, prompt)
            or _try_hf_image_edit(before_image_path, out_path, prompt)
        )

        # Tier 2: Built-in Site-Preserving Ground-Clear + Photorealistic Plot Compositor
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
