"""Bounded local image checks. No network, faces, raw images, GPS or private EXIF."""
from hashlib import sha256
from io import BytesIO
from threading import BoundedSemaphore

from PIL import Image, ImageOps, ImageStat, UnidentifiedImageError

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 12_000_000
VERSION = "image-clues-v1"
FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
SLOTS = BoundedSemaphore(2)
EDITORS = {
    "photoshop": "Photoshop", "lightroom": "Lightroom", "gimp": "GIMP",
    "snapseed": "Snapseed", "affinity photo": "Affinity Photo", "imagemagick": "ImageMagick",
    "paint.net": "Paint.NET",
}


class ImageBusy(RuntimeError):
    pass


def inspect_image(data, media_type):
    """Validate the actual format and fully decode within a fixed resource budget."""
    if media_type not in FORMATS or not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Choose a JPEG, PNG or WebP image up to 5 MiB")
    if not SLOTS.acquire(blocking=False):
        raise ImageBusy("Image processing capacity busy")
    try:
        with Image.open(BytesIO(data), formats=tuple(FORMATS.values())) as image:
            if (image.format != FORMATS[media_type] or image.width <= 0 or image.height <= 0
                    or image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1):
                raise ValueError("Unsupported format, size or animated image")
            image.verify()
        with Image.open(BytesIO(data), formats=tuple(FORMATS.values())) as image:
            image.load()
            exif = image.getexif()
            software = " ".join(str(value)[:512].casefold() for value in
                                (exif.get(305, ""), image.info.get("Software", ""), image.info.get("software", "")))
            # Only allow-listed editor names and boolean tag presence. Never keep free-form
            # metadata, timestamp values, GPS coordinates, camera identifiers or author names.
            clues = {"exif_present": bool(exif), "icc_profile_present": bool(image.info.get("icc_profile")),
                     "timestamp_tag_present": any(key in exif for key in (306, 36867, 36868)),
                     "software_tag_present": bool(software.strip()),
                     "recognized_editing_software": sorted(label for token, label in EDITORS.items() if token in software)}
            oriented = ImageOps.exif_transpose(image)
            # Hash the canonical rendered RGBA pixels including dimensions. No pixels are retained.
            rgba = oriented.convert("RGBA")
            pixels = sha256(f"{rgba.width}x{rgba.height}:".encode())
            pixels.update(rgba.tobytes())
            # Composite alpha onto white for a perceptual grayscale comparison. Flat/very
            # low texture images do not yield useful perceptual hashes.
            canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            canvas.alpha_composite(rgba)
            gray = canvas.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            visual_hash = None
            if ImageStat.Stat(gray).stddev[0] >= 8:
                p = list(gray.getdata()) if not hasattr(gray, "get_flattened_data") else gray.get_flattened_data()
                bits = 0
                for y in range(8):
                    for x in range(8):
                        bits = (bits << 1) | int(p[y * 9 + x] > p[y * 9 + x + 1])
                # Horizontal gradients can be deceptively identical; suppress extremes.
                if 4 <= bits.bit_count() <= 60:
                    visual_hash = f"{bits:016x}"
            return {"sha256": sha256(data).hexdigest(), "pixel_sha256": pixels.hexdigest(),
                    "visual_hash": visual_hash, "format": image.format, "width": rgba.width, "height": rgba.height,
                    "byte_size": len(data), "metadata_clues": clues, "method_version": VERSION}
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, OverflowError, IndexError, TypeError, ValueError) as exc:
        raise ValueError("Invalid or unsupported image") from exc
    finally:
        SLOTS.release()


def hamming(left, right):
    return (int(left, 16) ^ int(right, 16)).bit_count()
