# *** HOLOFOIL STAMPS - Draw and Replace Card Stamps ***
import base64
import io
import re
import os
import time

from PIL import (
    Image,
    ImageChops,
    ImageDraw,
    ImageFilter,
    ImageStat,
    ImageOps,
)


# Deckadance silver emblem placement — edit these values to tune the logo.
# Position anchors the D outline center, not the full logo's visible bounds.
# X and size are percentages of card width; Y is a percentage of card height.
# Lower X moves left; lower Y moves up. Positive tilt rotates clockwise.
DECKADANCE_EMBLEM_CENTER_X_PERCENT = 50.9
DECKADANCE_EMBLEM_CENTER_Y_PERCENT = 94.0
DECKADANCE_EMBLEM_WIDTH_PERCENT = 6.4
CUSTOM_EMBLEM_WIDTH_PERCENT = 6.4
DECKADANCE_EMBLEM_TILT_DEGREES = 16.5


REPLACEMENT_NONE = "none"
REPLACEMENT_BACKGROUND = "background"
REPLACEMENT_DECKADANCE = "deckadance"

SUPPORTED_REPLACEMENTS = {
    REPLACEMENT_NONE,
    REPLACEMENT_BACKGROUND,
    REPLACEMENT_DECKADANCE,
    "custom",
}

HOLOFOIL_SUPPORTED_FRAME_VERSIONS = {
    "2015",
}

STAMP_SEARCH_BOX = (
    0.410,
    0.895, #0.885
    0.590,
    0.958,
)

STAMP_COMPONENT_BOX = (
    0.433,
    0.904, #0.890
    0.567,
    0.955,
)

DIFFERENCE_THRESHOLD = 34
MIN_COMPONENT_PIXELS = 36
MAX_COMPONENT_COVERAGE = 0.62

CONTEXT_GAP_RATIO = 0.004
CONTEXT_WIDTH_RATIO = 0.025

RESTORATION_CONTEXT_WIDTH_RATIO = 0.012
DARK_CONTEXT_LUMINANCE_THRESHOLD = 72.0
DARK_CONTEXT_MIN_FRACTION = 0.25
DARK_CONTEXT_VERTICAL_RADIUS_RATIO = 0.002
LIGHT_CONTEXT_LUMINANCE_THRESHOLD = 145.0
LIGHT_CONTEXT_MIN_FRACTION = 0.12
LIGHT_CONTEXT_BACKGROUND_MEDIAN_MIN_LUMINANCE = 135.0
LIGHT_CONTEXT_VERTICAL_RADIUS_RATIO = 0.004
TEXT_SAFE_TOP_FRACTION = 0.45
TEXT_SAFE_BOTTOM_FRACTION = 0.20

TEXT_PRESERVE_BOTTOM_FRACTION = 0.45
TEXT_PRESERVE_LUMINANCE_THRESHOLD = 180.0
TEXT_PRESERVE_BACKGROUND_MAX_LUMINANCE = 110.0
TEXT_PRESERVE_MAX_CHANNEL_SPREAD = 24
TEXT_PRESERVE_DARK_LUMINANCE_THRESHOLD = 105.0
TEXT_PRESERVE_LIGHT_BACKGROUND_MIN_LUMINANCE = 145.0
TEXT_PRESERVE_MIN_CONTRAST = 55.0
TEXT_PRESERVE_DARK_MAX_CHANNEL_SPREAD = 40
TEXT_PRESERVE_UPPER_CANONICAL_FRACTION = 0.85
TEXT_PRESERVE_UPPER_ANCHOR_MARGIN = 2
TEXT_PRESERVE_UPPER_COMPONENT_MAX_WIDTH_RATIO = 0.35
TEXT_PRESERVE_UPPER_COMPONENT_MAX_HEIGHT_RATIO = 0.55
TEXT_PRESERVE_UPPER_LIGHT_LUMINANCE_THRESHOLD = 236.0 #180.0
TEXT_PRESERVE_UPPER_LIGHT_MIN_CONTRAST = 35.0
TEXT_PRESERVE_UPPER_DILATION_SIZE = 5
TEXT_PRESERVE_DILATION_SIZE = 3

STAMP_SHAPE_UNKNOWN = "unknown"
STAMP_SHAPE_OVAL = "oval"
STAMP_SHAPE_TRIANGLE = "triangle"

SECURITY_STAMP_SHAPE_MAP = {
    "oval": STAMP_SHAPE_OVAL,
    "circle": STAMP_SHAPE_OVAL,
    "triangle": STAMP_SHAPE_TRIANGLE,
}

OVAL_MIDDLE_BULGE_RATIO = 1.28
TRIANGLE_BOTTOM_TAPER_RATIO = 0.70

OVAL_TARGET_WIDTH_RATIO = 0.110
OVAL_TARGET_HEIGHT_RATIO = 0.043

TRIANGLE_TARGET_WIDTH_RATIO = 0.120 #0.120
TRIANGLE_TARGET_HEIGHT_RATIO = 0.046 #0.064
TRIANGLE_SHOULDER_WIDTH_RATIO = 0.142 #0.142
TRIANGLE_SHOULDER_HEIGHT_RATIO = 0.018

CANONICAL_TARGET_PAD_SIZE = 5
STAMP_UPPER_MASK_PAD_RATIO = 0.005

OVAL_MASK_EXPANSION_SIZE = 9
TRIANGLE_MASK_EXPANSION_SIZE = 39
TRIANGLE_SHADOW_PAD_SIZE = 9
TRIANGLE_SHADOW_UPPER_FRACTION = 0.60
MASK_FEATHER_RADIUS = 2.0


class HolofoilStampProcessor:
    def process(
        self,
        payload,
        result,
    ):
        if not isinstance(
            payload,
            dict,
        ):
            return result

        if (
            "holofoil_stamp_replacement"
            not in payload
        ):
            return result

        replacement = str(
            payload.get(
                "holofoil_stamp_replacement",
                REPLACEMENT_NONE,
            )
            or REPLACEMENT_NONE
        ).strip().lower()

        if (
            replacement
            not in SUPPORTED_REPLACEMENTS
        ):
            raise ValueError(
                "Unsupported holofoil stamp "
                "replacement mode: "
                f"{replacement}"
            )

        if (
            replacement
            == REPLACEMENT_NONE
        ):
            return result

        if not isinstance(
            result,
            dict,
        ):
            raise RuntimeError(
                "Holofoil stamp post-processing "
                "requires an Upscale result object."
            )

        card = (
            payload.get(
                "card"
            )
            or {}
        )

        if not isinstance(
            card,
            dict,
        ):
            card = {}

        frame_version = str(
            card.get(
                "frame_version",
                "",
            )
            or ""
        ).strip().lower()

        security_stamp = str(
            card.get(
                "security_stamp",
                "",
            )
            or ""
        ).strip().lower()

        security_stamp_shape = (
            SECURITY_STAMP_SHAPE_MAP.get(
                security_stamp
            )
        )

        # Missing preview/custom-card metadata is not evidence of no stamp.
        # Keep explicit unsupported shapes/frames out of this detector, but
        # confirm a missing value from the image below.
        if security_stamp and not security_stamp_shape:
            result[
                "holofoil_stamp"
            ] = {
                "replacement": replacement,
                "detected": False,
                "background_restored": False,
                "normalized_box": None,
                "skipped": True,
                "skip_reason": "unsupported_security_stamp",
                "frame_version": frame_version,
                "security_stamp": security_stamp,
                "processing_ms": 0.0,
            }

            return result

        if (
            frame_version
            and frame_version
            not in HOLOFOIL_SUPPORTED_FRAME_VERSIONS
        ):
            result[
                "holofoil_stamp"
            ] = {
                "replacement": replacement,
                "detected": False,
                "background_restored": False,
                "normalized_box": None,
                "skipped": True,
                "skip_reason": "unsupported_frame_version",
                "frame_version": frame_version,
                "processing_ms": 0.0,
            }

            return result

        output_path = (
            self._resolve_output_path(
                payload,
                result,
            )
        )

        started_at = (
            time.perf_counter()
        )

        with Image.open(
            output_path
        ) as output_file:
            output_image = (
                output_file.convert(
                    "RGB"
                )
            )

        detection_source = "metadata"
        if not security_stamp_shape or not frame_version:
            detection_source = "image"
            visual_shape = self._infer_stamp_shape(output_image)
            # Require an enclosed foil-sized island at the bottom center.
            # The broad background-difference mask can also include frame
            # lines or artwork, so it cannot establish a stamp on its own.
            security_stamp_shape = (
                (security_stamp_shape or visual_shape) if visual_shape else None
            )

        if not security_stamp_shape:
            restored_image, normalized_box = output_image, None
        elif replacement in (REPLACEMENT_DECKADANCE, "custom"):
            restored_image, normalized_box = self._replace_stamp_interior(
                output_image, security_stamp_shape,
                replacement=replacement, options=payload.get("holofoil_emblem_options") or {},
            )
        else:
            restored_image, normalized_box = self._restore_background(
                output_image, security_stamp=security_stamp_shape,
            )

        detected = (
            normalized_box
            is not None
        )

        if detected:
            restored_image.save(
                output_path,
                format="PNG",
            )

        result[
            "holofoil_stamp"
        ] = {
            "replacement": replacement,
            "detected": detected,
            "background_restored": detected,
            "emblem_applied": detected and replacement in (REPLACEMENT_DECKADANCE, "custom"),
            "normalized_box": (
                list(
                    normalized_box
                )
                if normalized_box
                else None
            ),
            "skipped": False,
            "skip_reason": "",
            "frame_version": frame_version,
            "security_stamp": security_stamp,
            "resolved_stamp_shape": security_stamp_shape,
            "detection_source": detection_source,
            "processing_ms": round(
                (
                    time.perf_counter()
                    - started_at
                )
                * 1000.0,
                2,
            ),
        }

        return result

    def _infer_stamp_shape(self, image):
        """Validate a foil contour before using missing card metadata."""
        interior = self._find_stamp_interior(image)
        if interior is None:
            return None
        mask = interior[3]
        mask = mask.crop(mask.getbbox())
        width, height = mask.size
        if not 1.3 <= width / height <= 3.2:
            return None
        scores = []
        for shape in (STAMP_SHAPE_OVAL, STAMP_SHAPE_TRIANGLE):
            expected = Image.new("L", mask.size, 0)
            draw = ImageDraw.Draw(expected)
            if shape == STAMP_SHAPE_OVAL:
                draw.ellipse((0, 0, width - 1, height - 1), fill=255)
            else:
                draw.polygon(((0, 0), (width - 1, 0), ((width - 1) / 2, height - 1)), fill=255)
            intersection = ImageStat.Stat(ImageChops.darker(mask, expected)).sum[0]
            union = ImageStat.Stat(ImageChops.lighter(mask, expected)).sum[0]
            scores.append((intersection / max(1, union), shape))
        score, shape = max(scores)
        # A texture patch or lettering may be enclosed too; require a close
        # oval/triangle match, allowing for scan noise and rounded corners.
        return shape if score >= 0.80 else None

    def _find_stamp_interior(self, image):
        """Locate an enclosed foil island without requiring card metadata."""
        width, height = image.size
        roi_box = self._normalized_box_to_pixels(
            image.size, (0.44, 0.895, 0.56, 0.965),
        )
        roi = image.crop(roi_box).convert("L")
        # Estimate the dark housing from this card, not a fixed black value.
        histogram = roi.histogram()
        target = roi.width * roi.height * 0.25
        cumulative = 0
        housing_luma = 0
        for value, count in enumerate(histogram):
            cumulative += count
            if cumulative >= target:
                housing_luma = value
                break
        threshold = min(160, max(30, housing_luma + 20))
        binary = roi.point(lambda value: 255 if value > threshold else 0)
        pixels = binary.load()
        seen = set()
        candidates = []
        # The foil is enclosed by a dark housing. Frame/text components that
        # touch the search boundary must never be used as replacement targets.
        for y in range(binary.height):
            for x in range(binary.width):
                if not pixels[x, y] or (x, y) in seen:
                    continue
                pending = [(x, y)]
                seen.add((x, y))
                points = []
                boundary = False
                while pending:
                    px, py = pending.pop()
                    points.append((px, py))
                    boundary |= px in (0, binary.width - 1) or py in (0, binary.height - 1)
                    for nx, ny in ((px-1, py), (px+1, py), (px, py-1), (px, py+1)):
                        if (0 <= nx < binary.width and 0 <= ny < binary.height
                                and pixels[nx, ny] and (nx, ny) not in seen):
                            seen.add((nx, ny))
                            pending.append((nx, ny))
                if boundary or len(points) < width * height * 0.0002:
                    continue
                left = min(p[0] for p in points) + roi_box[0]
                top = min(p[1] for p in points) + roi_box[1]
                right = max(p[0] for p in points) + roi_box[0] + 1
                bottom = max(p[1] for p in points) + roi_box[1] + 1
                if (0.045 * width <= right-left <= 0.11 * width
                        and 0.012 * height <= bottom-top <= 0.05 * height
                        and abs((left+right)/2 - width/2) < width*0.02):
                    candidates.append((len(points), (left, top, right, bottom), points))
        if not candidates:
            return None
        _, box, points = max(candidates, key=lambda item: item[0])
        # Follow the detected scan contour, including its asymmetric edges.
        # Fill enclosed dark print in the foil by joining each detected row.
        local_mask = Image.new("L", roi.size, 0)
        draw = ImageDraw.Draw(local_mask)
        rows = {}
        for x, y in points:
            rows.setdefault(y, []).append(x)
        for y, xs in rows.items():
            draw.line((min(xs), y, max(xs), y), fill=255)
        return roi_box, threshold, box, local_mask

    def _replace_stamp_interior(self, image, shape, replacement="deckadance", options=None):
        """Keep the original frame/housing; replace only its enclosed foil island."""
        interior = self._find_stamp_interior(image)
        if interior is None:
            return image, None
        roi_box, threshold, box, local_mask = interior
        roi = image.crop(roi_box).convert("L")
        width, height = image.size
        pad = max(1, round(width / 672))
        # Cover antialias fringes without replacing the outer card-frame rim.
        local_mask = local_mask.filter(ImageFilter.MaxFilter(2 * pad + 1))
        ring = ImageChops.subtract(
            local_mask.filter(ImageFilter.MaxFilter(6 * pad + 1)), local_mask,
        )
        dark_ring = ImageChops.multiply(
            ring, roi.point(lambda value: 255 if value <= threshold else 0),
        )
        if not dark_ring.getbbox():
            return image, None
        housing_color = tuple(int(value) for value in ImageStat.Stat(
            image.crop(roi_box), dark_ring,
        ).median)
        mask = Image.new("L", image.size, 0)
        mask.paste(local_mask, roi_box[:2])
        output = Image.composite(
            Image.new(image.mode, image.size, housing_color), image, mask,
        )
        # Artwork placement is independent of scan detection. These are the
        # user's approved values; never refit or recenter it to the foil mask.
        output = self._apply_deckadance_emblem(
            output, options, replacement,
            stamp_center=((box[0]+box[2])/2/width*100, (box[1]+box[3])/2/height*100),
        )
        left, top, right, bottom = mask.getbbox()
        return output, (left/width, top/height, right/width, bottom/height)

    @staticmethod
    def _apply_deckadance_emblem(image, options=None, replacement="deckadance", stamp_center=None):
        options = options or {}
        if replacement == "custom":
            data = base64.b64decode(options.get("custom_png", ""), validate=True)
            if not data:
                raise ValueError("No custom emblem has been uploaded.")
            with Image.open(io.BytesIO(data)) as source:
                emblem = source.convert("RGBA")
            mode = options.get("center_mode", "card")
            if mode not in ("card", "holofoil"):
                raise ValueError("Invalid emblem centering mode.")
            if mode == "holofoil" and stamp_center is None:
                raise ValueError("Holofoil center was not detected.")
            origin_x, origin_y = stamp_center if mode == "holofoil" else (50.0, 95.0)
            center_x = origin_x + max(-100.0, min(100.0, float(options.get("custom_x", 0)))) * 0.02
            center_y = origin_y + max(-100.0, min(100.0, float(options.get("custom_y", 0)))) * 0.02
            tilt = 0.0
        else:
            color = options.get("color", "silver")
            if color not in ("silver", "gold", "white", "blue", "rainbow", "red", "green", "purple", "custom"):
                raise ValueError("Invalid foil color.")
            filename = "deckadance-foil-" + ("silver" if color == "custom" else color) + ".png"
            with Image.open(os.path.join(os.path.dirname(__file__), filename)) as source:
                emblem = source.convert("RGBA")
            if color == "custom":
                hex_color = options.get("custom_color", "#3a8dff")
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", hex_color):
                    raise ValueError("Invalid custom foil color.")
                rgb = tuple(int(hex_color[i:i+2], 16) for i in (1, 3, 5))
                shadow = tuple(round(c * 0.3) for c in rgb)
                shine = tuple(round(c + (255-c) * 0.92) for c in rgb)
                tinted = ImageOps.colorize(emblem.convert("L"), shadow, shine, mid=rgb, midpoint=175)
                tinted.putalpha(emblem.getchannel("A"))
                emblem = tinted
            center_x = DECKADANCE_EMBLEM_CENTER_X_PERCENT
            center_y = DECKADANCE_EMBLEM_CENTER_Y_PERCENT
            if "center_mode" in options:
                mode = options["center_mode"]
                if mode not in ("card", "holofoil"):
                    raise ValueError("Invalid emblem centering mode.")
                if mode == "holofoil" and stamp_center is None:
                    raise ValueError("Holofoil center was not detected.")
                origin_x, origin_y = stamp_center if mode == "holofoil" else (DECKADANCE_EMBLEM_CENTER_X_PERCENT, DECKADANCE_EMBLEM_CENTER_Y_PERCENT)
                center_x = origin_x + float(options.get("custom_x", 0)) * 0.02
                center_y = origin_y + float(options.get("custom_y", 0)) * 0.02
            tilt = DECKADANCE_EMBLEM_TILT_DEGREES
        width_percent = CUSTOM_EMBLEM_WIDTH_PERCENT if replacement == "custom" else DECKADANCE_EMBLEM_WIDTH_PERCENT
        size = max(1, round(image.width * width_percent / 100.0))
        emblem = emblem.resize((size, size), Image.Resampling.LANCZOS)
        emblem = emblem.rotate(-tilt, resample=Image.Resampling.BICUBIC, expand=True)
        output = image.convert("RGBA")
        output.alpha_composite(emblem, (
            round(image.width * center_x / 100.0 - emblem.width / 2),
            round(image.height * center_y / 100.0 - emblem.height / 2),
        ))
        return output.convert(image.mode)

    @staticmethod
    def _resolve_output_path(
        payload,
        result,
    ):
        output_path = os.path.abspath(
            str(
                result.get(
                    "output_path",
                    "",
                )
                or payload.get(
                    "output_path",
                    "",
                )
                or ""
            ).strip()
        )

        if not output_path:
            raise RuntimeError(
                "Holofoil stamp post-processing "
                "could not determine the Upscaled "
                "output path."
            )

        if not os.path.isfile(
            output_path
        ):
            raise FileNotFoundError(
                "Holofoil stamp post-processing "
                "could not find the Upscaled image: "
                f"{output_path}"
            )

        return output_path

    def _restore_background(
        self,
        image,
        security_stamp="",
    ):
        search_box = (
            self._normalized_box_to_pixels(
                image.size,
                STAMP_SEARCH_BOX,
            )
        )

        actual_patch = image.crop(
            search_box
        )

        expected_patch = (
            self._build_horizontal_background_patch(
                image,
                search_box,
            )
        )

        difference = ImageChops.difference(
            actual_patch,
            expected_patch,
        )

        (
            red_channel,
            green_channel,
            blue_channel,
        ) = difference.split()

        strongest_channel = (
            ImageChops.lighter(
                ImageChops.lighter(
                    red_channel,
                    green_channel,
                ),
                blue_channel,
            )
        )

        binary_mask = (
            strongest_channel.point(
                lambda value: (
                    255
                    if value
                    >= DIFFERENCE_THRESHOLD
                    else 0
                )
            ).filter(
                ImageFilter.MaxFilter(
                    5
                )
            )
        )

        component_box = (
            self._normalized_box_to_pixels(
                image.size,
                STAMP_COMPONENT_BOX,
            )
        )

        component_left = max(
            0,
            component_box[0]
            - search_box[0],
        )

        component_top = max(
            0,
            component_box[1]
            - search_box[1],
        )

        component_right = min(
            binary_mask.width,
            component_box[2]
            - search_box[0],
        )

        component_bottom = min(
            binary_mask.height,
            component_box[3]
            - search_box[1],
        )

        component_filter_mask = Image.new(
            "L",
            binary_mask.size,
            0,
        )

        if (
            component_right
            > component_left
            and component_bottom
            > component_top
        ):
            component_filter_mask.paste(
                binary_mask.crop(
                    (
                        component_left,
                        component_top,
                        component_right,
                        component_bottom,
                    )
                ),
                (
                    component_left,
                    component_top,
                ),
            )

        component_mask = (
            self._select_stamp_component(
                component_filter_mask,
                image.size,
                search_box,
            )
        )

        if component_mask is None:
            return (
                image,
                None,
            )

        stamp_shape = (
            self._resolve_stamp_shape(
                component_mask,
                security_stamp,
            )
        )

        canonical_target_mask = (
            self._build_canonical_stamp_target_mask(
                component_mask,
                image.size,
                stamp_shape,
            )
        )

        mask_expansion_size = (
            OVAL_MASK_EXPANSION_SIZE
        )

        if (
            stamp_shape
            == STAMP_SHAPE_TRIANGLE
        ):
            mask_expansion_size = (
                TRIANGLE_MASK_EXPANSION_SIZE
            )

        expanded_mask = (
            component_mask.filter(
                ImageFilter.MaxFilter(
                    mask_expansion_size
                )
            )
        )

        if (
            stamp_shape
            == STAMP_SHAPE_TRIANGLE
        ):
            triangle_box = (
                expanded_mask.getbbox()
            )

            if triangle_box:
                triangle_height = max(
                    1,
                    triangle_box[3]
                    - triangle_box[1],
                )

                shadow_cleanup_bottom = min(
                    expanded_mask.height,
                    triangle_box[1]
                    + max(
                        1,
                        int(
                            round(
                                triangle_height
                                * TRIANGLE_SHADOW_UPPER_FRACTION
                            )
                        ),
                    ),
                )

                shadow_cleanup_mask = (
                    expanded_mask.filter(
                        ImageFilter.MaxFilter(
                            TRIANGLE_SHADOW_PAD_SIZE
                        )
                    )
                )

                upper_shadow_mask = Image.new(
                    "L",
                    expanded_mask.size,
                    0,
                )

                upper_shadow_mask.paste(
                    shadow_cleanup_mask.crop(
                        (
                            0,
                            0,
                            expanded_mask.width,
                            shadow_cleanup_bottom,
                        )
                    ),
                    (
                        0,
                        0,
                    ),
                )

                expanded_mask = (
                    ImageChops.lighter(
                        expanded_mask,
                        upper_shadow_mask,
                    )
                )

        metadata_shape = (
            SECURITY_STAMP_SHAPE_MAP.get(
                str(
                    security_stamp
                    or ""
                ).strip().lower()
            )
        )

        canonical_box = (
            canonical_target_mask.getbbox()
        )

        if (
            metadata_shape
            and canonical_box
        ):
            upper_mask_pad = max(
                2,
                int(
                    round(
                        image.height
                        * STAMP_UPPER_MASK_PAD_RATIO
                    )
                ),
            )

            upper_mask_limit = max(
                0,
                canonical_box[1]
                - upper_mask_pad,
            )

            upper_clip_mask = Image.new(
                "L",
                expanded_mask.size,
                0,
            )

            upper_clip_mask.paste(
                255,
                (
                    0,
                    upper_mask_limit,
                    expanded_mask.width,
                    expanded_mask.height,
                ),
            )

            expanded_mask = (
                ImageChops.darker(
                    expanded_mask,
                    upper_clip_mask,
                )
            )

        restoration_context_box = (
            expanded_mask.getbbox()
        )

        if not restoration_context_box:
            return (
                image,
                None,
            )

        expanded_mask = (
            ImageChops.lighter(
                expanded_mask,
                canonical_target_mask,
            )
        )

        component_box = (
            expanded_mask.getbbox()
        )

        if not component_box:
            return (
                image,
                None,
            )

        blurred_mask = (
            expanded_mask.filter(
                ImageFilter.GaussianBlur(
                    MASK_FEATHER_RADIUS
                )
            )
        )

        feathered_mask = (
            blurred_mask
        )

        if (
            stamp_shape
            == STAMP_SHAPE_TRIANGLE
        ):
            feathered_mask = (
                ImageChops.lighter(
                    expanded_mask,
                    blurred_mask,
                )
            )

        restoration_patch = (
            self._build_local_restoration_patch(
                image,
                search_box,
                restoration_context_box,
            )
        )

        upper_text_protection_mask = (
            self._build_upper_text_protection_mask(
                actual_patch,
                restoration_patch,
                canonical_target_mask,
                component_box,
            )
        )

        if upper_text_protection_mask is not None:
            feathered_mask = (
                ImageChops.subtract(
                    feathered_mask,
                    upper_text_protection_mask,
                )
            )

        if (
            stamp_shape
            == STAMP_SHAPE_TRIANGLE
        ):
            text_protection_mask = (
                self._build_footer_text_protection_mask(
                    actual_patch,
                    restoration_patch,
                    component_box,
                )
            )

            if text_protection_mask is not None:
                text_protection_mask = (
                    ImageChops.subtract(
                        text_protection_mask,
                        canonical_target_mask,
                    )
                )

                feathered_mask = (
                    ImageChops.subtract(
                        feathered_mask,
                        text_protection_mask,
                    )
                )

        restored_patch = Image.composite(
            restoration_patch,
            actual_patch,
            feathered_mask,
        )

        restored_image = image.copy()

        restored_image.paste(
            restored_patch,
            search_box[:2],
        )

        full_box = (
            search_box[0]
            + component_box[0],
            search_box[1]
            + component_box[1],
            search_box[0]
            + component_box[2],
            search_box[1]
            + component_box[3],
        )

        normalized_box = tuple(
            round(
                value,
                6,
            )
            for value
            in (
                full_box[0]
                / image.width,
                full_box[1]
                / image.height,
                full_box[2]
                / image.width,
                full_box[3]
                / image.height,
            )
        )

        return (
            restored_image,
            normalized_box,
        )

    def _build_local_restoration_patch(
        self,
        image,
        search_box,
        component_box,
    ):
        (
            search_left,
            search_top,
            search_right,
            search_bottom,
        ) = search_box

        component_left = (
            component_box[0]
        )

        component_top = (
            component_box[1]
        )

        component_right = (
            component_box[2]
        )

        component_bottom = (
            component_box[3]
        )

        component_height = max(
            1,
            component_bottom
            - component_top,
        )

        text_safe_end = min(
            component_bottom,
            component_top
            + max(
                1,
                int(
                    round(
                        component_height
                        * TEXT_SAFE_TOP_FRACTION
                    )
                ),
            ),
        )

        text_safe_start = max(
            component_top,
            component_bottom
            - max(
                1,
                int(
                    round(
                        component_height
                        * TEXT_SAFE_BOTTOM_FRACTION
                    )
                ),
            ),
        )

        patch_width = max(
            1,
            search_right - search_left,
        )

        patch_height = max(
            1,
            search_bottom - search_top,
        )

        full_component_left = (
            search_left
            + component_left
        )

        full_component_right = (
            search_left
            + component_right
        )

        gap_pixels = max(
            2,
            int(
                round(
                    image.width
                    * CONTEXT_GAP_RATIO
                )
            ),
        )

        context_width = max(
            8,
            int(
                round(
                    image.width
                    * RESTORATION_CONTEXT_WIDTH_RATIO
                )
            ),
        )

        left_context_right = max(
            1,
            full_component_left
            - gap_pixels,
        )

        left_context_left = max(
            0,
            left_context_right
            - context_width,
        )

        right_context_left = min(
            image.width - 1,
            full_component_right
            + gap_pixels,
        )

        right_context_right = min(
            image.width,
            right_context_left
            + context_width,
        )

        dark_vertical_radius = max(
            3,
            int(
                round(
                    image.height
                    * DARK_CONTEXT_VERTICAL_RADIUS_RATIO
                )
            ),
        )

        light_vertical_radius = max(
            3,
            int(
                round(
                    image.height
                    * LIGHT_CONTEXT_VERTICAL_RADIUS_RATIO
                )
            ),
        )

        patch = Image.new(
            "RGB",
            (
                patch_width,
                patch_height,
            ),
        )

        patch_pixels = (
            patch.load()
        )

        component_denominator = max(
            1,
            component_right
            - component_left
            - 1,
        )

        for local_y in range(
            patch_height
        ):
            source_y = (
                search_top
                + local_y
            )

            sample_top = max(
                0,
                source_y - 1,
            )

            sample_bottom = min(
                image.height,
                source_y + 2,
            )

            left_color = self._median_color(
                image,
                (
                    left_context_left,
                    sample_top,
                    left_context_right,
                    sample_bottom,
                ),
                (
                    max(
                        0,
                        full_component_left - 1,
                    ),
                    source_y,
                ),
            )

            right_color = self._median_color(
                image,
                (
                    right_context_left,
                    sample_top,
                    right_context_right,
                    sample_bottom,
                ),
                (
                    min(
                        image.width - 1,
                        full_component_right,
                    ),
                    source_y,
                ),
            )

            left_luminance = (
                0.2126
                * left_color[0]
                + 0.7152
                * left_color[1]
                + 0.0722
                * left_color[2]
            )

            right_luminance = (
                0.2126
                * right_color[0]
                + 0.7152
                * right_color[1]
                + 0.0722
                * right_color[2]
            )

            use_light_text_safe_sampling = (
                local_y
                <= text_safe_end
            )

            used_light_background = False

            if use_light_text_safe_sampling:
                stable_top = max(
                    0,
                    source_y
                    - light_vertical_radius,
                )

                stable_bottom = min(
                    image.height,
                    source_y
                    + light_vertical_radius
                    + 1,
                )

                left_light_color = (
                    self._light_background_color(
                        image,
                        (
                            left_context_left,
                            stable_top,
                            left_context_right,
                            stable_bottom,
                        ),
                    )
                )

                right_light_color = (
                    self._light_background_color(
                        image,
                        (
                            right_context_left,
                            stable_top,
                            right_context_right,
                            stable_bottom,
                        ),
                    )
                )

                if (
                    left_light_color
                    is not None
                    and right_light_color
                    is not None
                ):
                    left_color = (
                        left_light_color
                    )

                    right_color = (
                        right_light_color
                    )

                    used_light_background = True

                elif (
                    left_light_color
                    is not None
                ):
                    left_color = (
                        left_light_color
                    )

                    right_color = (
                        left_light_color
                    )

                    used_light_background = True

                elif (
                    right_light_color
                    is not None
                ):
                    left_color = (
                        right_light_color
                    )

                    right_color = (
                        right_light_color
                    )

                    used_light_background = True

            use_dark_text_safe_sampling = (
                local_y
                >= text_safe_start
            )

            if (
                not used_light_background
                and (
                    use_dark_text_safe_sampling
                    or (
                        left_luminance
                        <= DARK_CONTEXT_LUMINANCE_THRESHOLD
                        and right_luminance
                        <= DARK_CONTEXT_LUMINANCE_THRESHOLD
                    )
                )
            ):
                stable_top = max(
                    0,
                    source_y
                    - dark_vertical_radius,
                )

                stable_bottom = min(
                    image.height,
                    source_y
                    + dark_vertical_radius
                    + 1,
                )

                left_dark_color = (
                    self._dark_background_color(
                        image,
                        (
                            left_context_left,
                            stable_top,
                            left_context_right,
                            stable_bottom,
                        ),
                    )
                )

                right_dark_color = (
                    self._dark_background_color(
                        image,
                        (
                            right_context_left,
                            stable_top,
                            right_context_right,
                            stable_bottom,
                        ),
                    )
                )

                if (
                    left_dark_color
                    is not None
                    and right_dark_color
                    is not None
                ):
                    left_color = (
                        left_dark_color
                    )

                    right_color = (
                        right_dark_color
                    )

            for local_x in range(
                patch_width
            ):
                ratio = (
                    local_x
                    - component_left
                ) / component_denominator

                ratio = max(
                    0.0,
                    min(
                        1.0,
                        ratio,
                    ),
                )

                patch_pixels[
                    local_x,
                    local_y,
                ] = tuple(
                    int(
                        round(
                            left_color[
                                channel
                            ]
                            + (
                                right_color[
                                    channel
                                ]
                                - left_color[
                                    channel
                                ]
                            )
                            * ratio
                        )
                    )
                    for channel
                    in range(3)
                )

        return patch

    def _build_horizontal_background_patch(
        self,
        image,
        search_box,
    ):
        (
            left,
            top,
            right,
            bottom,
        ) = search_box

        patch_width = max(
            1,
            right - left,
        )

        patch_height = max(
            1,
            bottom - top,
        )

        gap_pixels = max(
            2,
            int(
                round(
                    image.width
                    * CONTEXT_GAP_RATIO
                )
            ),
        )

        context_width = max(
            8,
            int(
                round(
                    image.width
                    * CONTEXT_WIDTH_RATIO
                )
            ),
        )

        left_context_right = max(
            1,
            left - gap_pixels,
        )

        left_context_left = max(
            0,
            left_context_right
            - context_width,
        )

        right_context_left = min(
            image.width - 1,
            right + gap_pixels,
        )

        right_context_right = min(
            image.width,
            right_context_left
            + context_width,
        )

        patch = Image.new(
            "RGB",
            (
                patch_width,
                patch_height,
            ),
        )

        patch_pixels = patch.load()

        denominator = max(
            1,
            patch_width - 1,
        )

        for local_y in range(
            patch_height
        ):
            source_y = (
                top
                + local_y
            )

            sample_top = max(
                0,
                source_y - 1,
            )

            sample_bottom = min(
                image.height,
                source_y + 2,
            )

            left_color = self._median_color(
                image,
                (
                    left_context_left,
                    sample_top,
                    left_context_right,
                    sample_bottom,
                ),
                (
                    max(
                        0,
                        left - 1,
                    ),
                    source_y,
                ),
            )

            right_color = self._median_color(
                image,
                (
                    right_context_left,
                    sample_top,
                    right_context_right,
                    sample_bottom,
                ),
                (
                    min(
                        image.width - 1,
                        right,
                    ),
                    source_y,
                ),
            )

            for local_x in range(
                patch_width
            ):
                ratio = (
                    local_x
                    / denominator
                )

                patch_pixels[
                    local_x,
                    local_y,
                ] = tuple(
                    int(
                        round(
                            left_color[
                                channel
                            ]
                            + (
                                right_color[
                                    channel
                                ]
                                - left_color[
                                    channel
                                ]
                            )
                            * ratio
                        )
                    )
                    for channel
                    in range(3)
                )

        return patch

    @staticmethod
    def _median_color(
        image,
        box,
        fallback_xy,
    ):
        (
            left,
            top,
            right,
            bottom,
        ) = box

        if (
            right <= left
            or bottom <= top
        ):
            return image.getpixel(
                fallback_xy
            )[:3]

        statistics = ImageStat.Stat(
            image.crop(
                box
            )
        )

        return tuple(
            int(
                round(
                    value
                )
            )
            for value
            in statistics.median[:3]
        )

    @staticmethod
    def _build_canonical_stamp_target_mask(
        component_mask,
        full_image_size,
        stamp_shape,
    ):
        component_box = (
            component_mask.getbbox()
        )

        target_mask = Image.new(
            "L",
            component_mask.size,
            0,
        )

        if not component_box:
            return target_mask

        (
            component_left,
            component_top,
            component_right,
            component_bottom,
        ) = component_box

        center_x = (
            target_mask.width
            / 2.0
        )

        center_y = (
            component_top
            + component_bottom
        ) / 2.0

        full_width = max(
            1,
            full_image_size[0],
        )

        full_height = max(
            1,
            full_image_size[1],
        )

        if (
            stamp_shape
            == STAMP_SHAPE_OVAL
        ):
            target_width = max(
                1,
                int(
                    round(
                        full_width
                        * OVAL_TARGET_WIDTH_RATIO
                    )
                ),
            )

            target_height = max(
                1,
                int(
                    round(
                        full_height
                        * OVAL_TARGET_HEIGHT_RATIO
                    )
                ),
            )

        elif (
            stamp_shape
            == STAMP_SHAPE_TRIANGLE
        ):
            target_width = max(
                1,
                int(
                    round(
                        full_width
                        * TRIANGLE_TARGET_WIDTH_RATIO
                    )
                ),
            )

            target_height = max(
                1,
                int(
                    round(
                        full_height
                        * TRIANGLE_TARGET_HEIGHT_RATIO
                    )
                ),
            )

        else:
            return component_mask.copy()

        left = max(
            0,
            int(
                round(
                    center_x
                    - target_width / 2.0
                )
            ),
        )

        top = max(
            0,
            int(
                round(
                    center_y
                    - target_height / 2.0
                )
            ),
        )

        right = min(
            target_mask.width,
            left + target_width,
        )

        bottom = min(
            target_mask.height,
            top + target_height,
        )

        if (
            right <= left
            or bottom <= top
        ):
            return target_mask

        draw = ImageDraw.Draw(
            target_mask
        )

        if (
            stamp_shape
            == STAMP_SHAPE_OVAL
        ):
            draw.ellipse(
                (
                    left,
                    top,
                    right - 1,
                    bottom - 1,
                ),
                fill=255,
            )

        else:
            shoulder_width = max(
                target_width,
                int(
                    round(
                        full_width
                        * TRIANGLE_SHOULDER_WIDTH_RATIO
                    )
                ),
            )

            shoulder_height = max(
                1,
                int(
                    round(
                        full_height
                        * TRIANGLE_SHOULDER_HEIGHT_RATIO
                    )
                ),
            )

            shoulder_left = max(
                0,
                int(
                    round(
                        center_x
                        - shoulder_width / 2.0
                    )
                ),
            )

            shoulder_right = min(
                target_mask.width,
                int(
                    round(
                        center_x
                        + shoulder_width / 2.0
                    )
                ),
            )

            shoulder_bottom = min(
                bottom - 1,
                top + shoulder_height,
            )

            draw.polygon(
                (
                    (
                        shoulder_left,
                        top,
                    ),
                    (
                        shoulder_right - 1,
                        top,
                    ),
                    (
                        right - 1,
                        shoulder_bottom,
                    ),
                    (
                        int(
                            round(
                                center_x
                            )
                        ),
                        bottom - 1,
                    ),
                    (
                        left,
                        shoulder_bottom,
                    ),
                ),
                fill=255,
            )

        return target_mask.filter(
            ImageFilter.MaxFilter(
                CANONICAL_TARGET_PAD_SIZE
            )
        )

    @staticmethod
    def _build_upper_text_protection_mask(
        actual_patch,
        restoration_patch,
        canonical_target_mask,
        component_box,
    ):
        canonical_box = (
            canonical_target_mask.getbbox()
        )

        if not canonical_box:
            return None

        (
            component_left,
            component_top,
            component_right,
            component_bottom,
        ) = component_box

        canonical_height = max(
            1,
            canonical_box[3]
            - canonical_box[1],
        )

        protect_start = max(
            0,
            component_top - 2,
        )

        protect_end = min(
            actual_patch.height,
            canonical_box[1]
            + max(
                2,
                int(
                    round(
                        canonical_height
                        * TEXT_PRESERVE_UPPER_CANONICAL_FRACTION
                    )
                ),
            ),
        )

        protect_left = max(
            0,
            component_left - 2,
        )

        protect_right = min(
            actual_patch.width,
            component_right + 2,
        )

        if (
            protect_right
            <= protect_left
            or protect_end
            <= protect_start
        ):
            return None

        actual_pixels = (
            actual_patch.load()
        )

        restoration_pixels = (
            restoration_patch.load()
        )

        candidate_mask = Image.new(
            "L",
            actual_patch.size,
            0,
        )

        candidate_pixels = (
            candidate_mask.load()
        )

        for y in range(
            protect_start,
            protect_end,
        ):
            for x in range(
                protect_left,
                protect_right,
            ):
                actual_pixel = (
                    actual_pixels[
                        x,
                        y,
                    ]
                )

                restoration_pixel = (
                    restoration_pixels[
                        x,
                        y,
                    ]
                )

                actual_luminance = (
                    0.2126
                    * actual_pixel[0]
                    + 0.7152
                    * actual_pixel[1]
                    + 0.0722
                    * actual_pixel[2]
                )

                restoration_luminance = (
                    0.2126
                    * restoration_pixel[0]
                    + 0.7152
                    * restoration_pixel[1]
                    + 0.0722
                    * restoration_pixel[2]
                )

                channel_spread = (
                    max(
                        actual_pixel[:3]
                    )
                    - min(
                        actual_pixel[:3]
                    )
                )

                dark_text_candidate = (
                    actual_luminance
                    <= TEXT_PRESERVE_DARK_LUMINANCE_THRESHOLD
                    and restoration_luminance
                    >= TEXT_PRESERVE_LIGHT_BACKGROUND_MIN_LUMINANCE
                    and (
                        restoration_luminance
                        - actual_luminance
                    )
                    >= TEXT_PRESERVE_MIN_CONTRAST
                    and channel_spread
                    <= TEXT_PRESERVE_DARK_MAX_CHANNEL_SPREAD
                )

                light_text_candidate = (
                    actual_luminance
                    >= TEXT_PRESERVE_UPPER_LIGHT_LUMINANCE_THRESHOLD
                    and (
                        actual_luminance
                        - restoration_luminance
                    )
                    >= TEXT_PRESERVE_UPPER_LIGHT_MIN_CONTRAST
                    and channel_spread
                    <= TEXT_PRESERVE_DARK_MAX_CHANNEL_SPREAD
                )

                if (
                    dark_text_candidate
                    or light_text_candidate
                ):
                    candidate_pixels[
                        x,
                        y,
                    ] = 255

        if not candidate_mask.getbbox():
            return None

        max_component_width = max(
            4,
            int(
                round(
                    actual_patch.width
                    * TEXT_PRESERVE_UPPER_COMPONENT_MAX_WIDTH_RATIO
                )
            ),
        )

        max_component_height = max(
            4,
            int(
                round(
                    actual_patch.height
                    * TEXT_PRESERVE_UPPER_COMPONENT_MAX_HEIGHT_RATIO
                )
            ),
        )

        canonical_anchor_y = max(
            0,
            canonical_box[1]
            - TEXT_PRESERVE_UPPER_ANCHOR_MARGIN,
        )

        source_pixels = (
            candidate_mask.load()
        )

        visited = bytearray(
            candidate_mask.width
            * candidate_mask.height
        )

        protection_mask = Image.new(
            "L",
            actual_patch.size,
            0,
        )

        protection_pixels = (
            protection_mask.load()
        )

        for y in range(
            protect_start,
            protect_end,
        ):
            for x in range(
                protect_left,
                protect_right,
            ):
                index = (
                    y
                    * candidate_mask.width
                    + x
                )

                if (
                    visited[index]
                    or source_pixels[
                        x,
                        y,
                    ] == 0
                ):
                    continue

                stack = [
                    (
                        x,
                        y,
                    )
                ]

                visited[index] = 1
                component = []

                while stack:
                    (
                        current_x,
                        current_y,
                    ) = stack.pop()

                    component.append(
                        (
                            current_x,
                            current_y,
                        )
                    )

                    for (
                        next_x,
                        next_y,
                    ) in (
                        (
                            current_x - 1,
                            current_y - 1,
                        ),
                        (
                            current_x,
                            current_y - 1,
                        ),
                        (
                            current_x + 1,
                            current_y - 1,
                        ),
                        (
                            current_x - 1,
                            current_y,
                        ),
                        (
                            current_x + 1,
                            current_y,
                        ),
                        (
                            current_x - 1,
                            current_y + 1,
                        ),
                        (
                            current_x,
                            current_y + 1,
                        ),
                        (
                            current_x + 1,
                            current_y + 1,
                        ),
                    ):
                        if not (
                            protect_left
                            <= next_x
                            < protect_right
                            and protect_start
                            <= next_y
                            < protect_end
                        ):
                            continue

                        next_index = (
                            next_y
                            * candidate_mask.width
                            + next_x
                        )

                        if (
                            visited[next_index]
                            or source_pixels[
                                next_x,
                                next_y,
                            ] == 0
                        ):
                            continue

                        visited[next_index] = 1

                        stack.append(
                            (
                                next_x,
                                next_y,
                            )
                        )

                min_x = min(
                    point[0]
                    for point
                    in component
                )

                max_x = max(
                    point[0]
                    for point
                    in component
                )

                min_y = min(
                    point[1]
                    for point
                    in component
                )

                max_y = max(
                    point[1]
                    for point
                    in component
                )

                component_width = (
                    max_x
                    - min_x
                    + 1
                )

                component_height = (
                    max_y
                    - min_y
                    + 1
                )

                if (
                    min_y
                    > canonical_anchor_y
                    or component_width
                    > max_component_width
                    or component_height
                    > max_component_height
                ):
                    continue

                for (
                    component_x,
                    component_y,
                ) in component:
                    protection_pixels[
                        component_x,
                        component_y,
                    ] = 255

        if not protection_mask.getbbox():
            return None

        protection_mask = (
            protection_mask.filter(
                ImageFilter.MaxFilter(
                    TEXT_PRESERVE_UPPER_DILATION_SIZE
                )
            )
        )

        clip_mask = Image.new(
            "L",
            actual_patch.size,
            0,
        )

        clip_mask.paste(
            255,
            (
                protect_left,
                protect_start,
                protect_right,
                protect_end,
            ),
        )

        return ImageChops.darker(
            protection_mask,
            clip_mask,
        )

    @staticmethod
    def _build_footer_text_protection_mask(
        actual_patch,
        restoration_patch,
        component_box,
    ):
        (
            component_left,
            component_top,
            component_right,
            component_bottom,
        ) = component_box

        component_height = max(
            1,
            component_bottom
            - component_top,
        )

        protect_start = max(
            component_top,
            component_bottom
            - max(
                1,
                int(
                    round(
                        component_height
                        * TEXT_PRESERVE_BOTTOM_FRACTION
                    )
                ),
            ),
        )

        protect_end = min(
            actual_patch.height,
            component_bottom + 2,
        )

        protect_left = max(
            0,
            component_left - 2,
        )

        protect_right = min(
            actual_patch.width,
            component_right + 2,
        )

        if (
            protect_right
            <= protect_left
            or protect_end
            <= protect_start
        ):
            return None

        actual_pixels = (
            actual_patch.load()
        )

        restoration_pixels = (
            restoration_patch.load()
        )

        protection_mask = Image.new(
            "L",
            actual_patch.size,
            0,
        )

        protection_pixels = (
            protection_mask.load()
        )

        for y in range(
            protect_start,
            protect_end,
        ):
            for x in range(
                protect_left,
                protect_right,
            ):
                actual_pixel = (
                    actual_pixels[
                        x,
                        y,
                    ]
                )

                restoration_pixel = (
                    restoration_pixels[
                        x,
                        y,
                    ]
                )

                actual_luminance = (
                    0.2126
                    * actual_pixel[0]
                    + 0.7152
                    * actual_pixel[1]
                    + 0.0722
                    * actual_pixel[2]
                )

                restoration_luminance = (
                    0.2126
                    * restoration_pixel[0]
                    + 0.7152
                    * restoration_pixel[1]
                    + 0.0722
                    * restoration_pixel[2]
                )

                channel_spread = (
                    max(
                        actual_pixel[:3]
                    )
                    - min(
                        actual_pixel[:3]
                    )
                )

                if (
                    actual_luminance
                    >= TEXT_PRESERVE_LUMINANCE_THRESHOLD
                    and restoration_luminance
                    <= TEXT_PRESERVE_BACKGROUND_MAX_LUMINANCE
                    and channel_spread
                    <= TEXT_PRESERVE_MAX_CHANNEL_SPREAD
                ):
                    protection_pixels[
                        x,
                        y,
                    ] = 255

        if not protection_mask.getbbox():
            return None

        protection_mask = (
            protection_mask.filter(
                ImageFilter.MaxFilter(
                    TEXT_PRESERVE_DILATION_SIZE
                )
            )
        )

        clip_mask = Image.new(
            "L",
            actual_patch.size,
            0,
        )

        clip_mask.paste(
            255,
            (
                protect_left,
                protect_start,
                protect_right,
                protect_end,
            ),
        )

        return ImageChops.darker(
            protection_mask,
            clip_mask,
        )

    @staticmethod
    def _light_background_color(
        image,
        box,
    ):
        (
            left,
            top,
            right,
            bottom,
        ) = box

        if (
            right <= left
            or bottom <= top
        ):
            return None

        region = image.crop(
            box
        )

        pixels = list(
            region.getdata()
        )

        if not pixels:
            return None

        luminance_values = sorted(
            (
                0.2126
                * pixel[0]
                + 0.7152
                * pixel[1]
                + 0.0722
                * pixel[2]
            )
            for pixel
            in pixels
        )

        luminance_count = len(
            luminance_values
        )

        luminance_middle = (
            luminance_count
            // 2
        )

        if (
            luminance_count
            % 2
        ):
            median_luminance = (
                luminance_values[
                    luminance_middle
                ]
            )

        else:
            median_luminance = (
                luminance_values[
                    luminance_middle - 1
                ]
                + luminance_values[
                    luminance_middle
                ]
            ) / 2.0

        if (
            median_luminance
            < LIGHT_CONTEXT_BACKGROUND_MEDIAN_MIN_LUMINANCE
        ):
            return None

        light_pixels = []

        for pixel in pixels:
            luminance = (
                0.2126
                * pixel[0]
                + 0.7152
                * pixel[1]
                + 0.0722
                * pixel[2]
            )

            if (
                luminance
                >= LIGHT_CONTEXT_LUMINANCE_THRESHOLD
            ):
                light_pixels.append(
                    pixel[:3]
                )

        minimum_light_pixels = max(
            1,
            int(
                round(
                    len(
                        pixels
                    )
                    * LIGHT_CONTEXT_MIN_FRACTION
                )
            ),
        )

        if (
            len(
                light_pixels
            )
            < minimum_light_pixels
        ):
            return None

        median_color = []

        for channel in range(3):
            channel_values = sorted(
                pixel[
                    channel
                ]
                for pixel
                in light_pixels
            )

            value_count = len(
                channel_values
            )

            middle_index = (
                value_count
                // 2
            )

            if (
                value_count
                % 2
            ):
                median_value = (
                    channel_values[
                        middle_index
                    ]
                )

            else:
                median_value = (
                    channel_values[
                        middle_index - 1
                    ]
                    + channel_values[
                        middle_index
                    ]
                ) / 2.0

            median_color.append(
                int(
                    round(
                        median_value
                    )
                )
            )

        return tuple(
            median_color
        )

    @staticmethod
    def _dark_background_color(
        image,
        box,
    ):
        (
            left,
            top,
            right,
            bottom,
        ) = box

        if (
            right <= left
            or bottom <= top
        ):
            return None

        region = image.crop(
            box
        )

        pixels = list(
            region.getdata()
        )

        if not pixels:
            return None

        dark_pixels = []

        for pixel in pixels:
            luminance = (
                0.2126
                * pixel[0]
                + 0.7152
                * pixel[1]
                + 0.0722
                * pixel[2]
            )

            if (
                luminance
                <= DARK_CONTEXT_LUMINANCE_THRESHOLD
            ):
                dark_pixels.append(
                    pixel[:3]
                )

        minimum_dark_pixels = max(
            1,
            int(
                round(
                    len(
                        pixels
                    )
                    * DARK_CONTEXT_MIN_FRACTION
                )
            ),
        )

        if (
            len(
                dark_pixels
            )
            < minimum_dark_pixels
        ):
            return None

        median_color = []

        for channel in range(3):
            channel_values = sorted(
                pixel[
                    channel
                ]
                for pixel
                in dark_pixels
            )

            value_count = len(
                channel_values
            )

            middle_index = (
                value_count
                // 2
            )

            if (
                value_count
                % 2
            ):
                median_value = (
                    channel_values[
                        middle_index
                    ]
                )

            else:
                median_value = (
                    channel_values[
                        middle_index - 1
                    ]
                    + channel_values[
                        middle_index
                    ]
                ) / 2.0

            median_color.append(
                int(
                    round(
                        median_value
                    )
                )
            )

        return tuple(
            median_color
        )

    @staticmethod
    def _resolve_stamp_shape(
        component_mask,
        security_stamp,
    ):
        metadata_shape = (
            SECURITY_STAMP_SHAPE_MAP.get(
                str(
                    security_stamp
                    or ""
                ).strip().lower()
            )
        )

        if metadata_shape:
            return metadata_shape

        return HolofoilStampProcessor._classify_stamp_shape(
            component_mask
        )

    @staticmethod
    def _classify_stamp_shape(
        component_mask,
    ):
        component_box = (
            component_mask.getbbox()
        )

        if not component_box:
            return STAMP_SHAPE_UNKNOWN

        component_region = (
            component_mask.crop(
                component_box
            )
        )

        region_pixels = (
            component_region.load()
        )

        row_widths = []

        for y in range(
            component_region.height
        ):
            row_width = 0

            for x in range(
                component_region.width
            ):
                if (
                    region_pixels[
                        x,
                        y,
                    ]
                    > 0
                ):
                    row_width += 1

            row_widths.append(
                row_width
            )

        if not row_widths:
            return STAMP_SHAPE_UNKNOWN

        quarter_size = max(
            1,
            len(
                row_widths
            )
            // 4,
        )

        top_width = (
            sum(
                row_widths[
                    :quarter_size
                ]
            )
            / quarter_size
        )

        middle_start = (
            len(
                row_widths
            )
            // 3
        )

        middle_end = max(
            middle_start + 1,
            (
                len(
                    row_widths
                )
                * 2
            )
            // 3,
        )

        middle_rows = (
            row_widths[
                middle_start:
                middle_end
            ]
        )

        middle_width = (
            sum(
                middle_rows
            )
            / max(
                1,
                len(
                    middle_rows
                ),
            )
        )

        bottom_width = (
            sum(
                row_widths[
                    -quarter_size:
                ]
            )
            / quarter_size
        )

        if (
            top_width
            > 0
            and bottom_width
            <= (
                top_width
                * TRIANGLE_BOTTOM_TAPER_RATIO
            )
        ):
            return STAMP_SHAPE_TRIANGLE

        shoulder_width = max(
            1.0,
            top_width,
            bottom_width,
        )

        if (
            middle_width
            >= (
                shoulder_width
                * OVAL_MIDDLE_BULGE_RATIO
            )
        ):
            return STAMP_SHAPE_OVAL

        return STAMP_SHAPE_TRIANGLE

    @staticmethod
    def _select_stamp_component(
        binary_mask,
        full_image_size,
        search_box,
    ):
        (
            width,
            height,
        ) = binary_mask.size

        source_pixels = (
            binary_mask.load()
        )

        visited = bytearray(
            width
            * height
        )

        full_width = (
            full_image_size[0]
        )

        full_height = (
            full_image_size[1]
        )

        expected_center_x = (
            full_width
            * 0.5
        )

        expected_center_y = (
            full_height
            * 0.925
        )

        maximum_area = (
            width
            * height
            * MAX_COMPONENT_COVERAGE
        )

        best_component = None
        best_score = None

        for y in range(
            height
        ):
            for x in range(
                width
            ):
                index = (
                    y
                    * width
                    + x
                )

                if (
                    visited[index]
                    or source_pixels[
                        x,
                        y,
                    ] == 0
                ):
                    continue

                stack = [
                    (
                        x,
                        y,
                    )
                ]

                visited[index] = 1
                component = []

                while stack:
                    (
                        current_x,
                        current_y,
                    ) = stack.pop()

                    component.append(
                        (
                            current_x,
                            current_y,
                        )
                    )

                    for (
                        next_x,
                        next_y,
                    ) in (
                        (
                            current_x - 1,
                            current_y,
                        ),
                        (
                            current_x + 1,
                            current_y,
                        ),
                        (
                            current_x,
                            current_y - 1,
                        ),
                        (
                            current_x,
                            current_y + 1,
                        ),
                    ):
                        if not (
                            0
                            <= next_x
                            < width
                            and 0
                            <= next_y
                            < height
                        ):
                            continue

                        next_index = (
                            next_y
                            * width
                            + next_x
                        )

                        if (
                            visited[
                                next_index
                            ]
                            or source_pixels[
                                next_x,
                                next_y,
                            ] == 0
                        ):
                            continue

                        visited[
                            next_index
                        ] = 1

                        stack.append(
                            (
                                next_x,
                                next_y,
                            )
                        )

                area = len(
                    component
                )

                if (
                    area
                    < MIN_COMPONENT_PIXELS
                    or area
                    > maximum_area
                ):
                    continue

                min_x = min(
                    point[0]
                    for point
                    in component
                )

                max_x = max(
                    point[0]
                    for point
                    in component
                )

                min_y = min(
                    point[1]
                    for point
                    in component
                )

                max_y = max(
                    point[1]
                    for point
                    in component
                )

                full_left = (
                    search_box[0]
                    + min_x
                )

                full_top = (
                    search_box[1]
                    + min_y
                )

                full_right = (
                    search_box[0]
                    + max_x
                    + 1
                )

                full_bottom = (
                    search_box[1]
                    + max_y
                    + 1
                )

                component_width = (
                    full_right
                    - full_left
                )

                component_height = (
                    full_bottom
                    - full_top
                )

                normalized_width = (
                    component_width
                    / full_width
                )

                normalized_height = (
                    component_height
                    / full_height
                )

                if not (
                    0.025
                    <= normalized_width
                    <= 0.145
                ):
                    continue

                if not (
                    0.012
                    <= normalized_height
                    <= 0.070
                ):
                    continue

                component_center_x = (
                    full_left
                    + full_right
                ) / 2.0

                component_center_y = (
                    full_top
                    + full_bottom
                ) / 2.0

                normalized_center_x = (
                    component_center_x
                    / full_width
                )

                normalized_center_y = (
                    component_center_y
                    / full_height
                )

                if not (
                    0.455
                    <= normalized_center_x
                    <= 0.545
                ):
                    continue

                if not (
                    0.895
                    <= normalized_center_y
                    <= 0.953
                ):
                    continue

                horizontal_distance = abs(
                    component_center_x
                    - expected_center_x
                ) / max(
                    1.0,
                    full_width
                    * 0.05,
                )

                vertical_distance = abs(
                    component_center_y
                    - expected_center_y
                ) / max(
                    1.0,
                    full_height
                    * 0.04,
                )

                score = (
                    area
                    / (
                        1.0
                        + horizontal_distance
                        + vertical_distance
                    )
                )

                if (
                    best_score is None
                    or score
                    > best_score
                ):
                    best_score = score
                    best_component = component

        if not best_component:
            return None

        component_mask = Image.new(
            "L",
            (
                width,
                height,
            ),
            0,
        )

        component_pixels = (
            component_mask.load()
        )

        for (
            x,
            y,
        ) in best_component:
            component_pixels[
                x,
                y,
            ] = 255

        return component_mask

    @staticmethod
    def _normalized_box_to_pixels(
        image_size,
        normalized_box,
    ):
        (
            width,
            height,
        ) = image_size

        left = max(
            0,
            min(
                width - 1,
                int(
                    round(
                        normalized_box[0]
                        * width
                    )
                ),
            ),
        )

        top = max(
            0,
            min(
                height - 1,
                int(
                    round(
                        normalized_box[1]
                        * height
                    )
                ),
            ),
        )

        right = max(
            left + 1,
            min(
                width,
                int(
                    round(
                        normalized_box[2]
                        * width
                    )
                ),
            ),
        )

        bottom = max(
            top + 1,
            min(
                height,
                int(
                    round(
                        normalized_box[3]
                        * height
                    )
                ),
            ),
        )

        return (
            left,
            top,
            right,
            bottom,
        )


HOLOFOIL_STAMP_PROCESSOR = (
    HolofoilStampProcessor()
)


def apply_holofoil_stamp_postprocess(
    payload,
    result,
):
    return HOLOFOIL_STAMP_PROCESSOR.process(
        payload,
        result,
    )
