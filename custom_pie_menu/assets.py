"""Managed, embedded user icons. Files live outside the replaceable installation."""
import base64
import hashlib
import math
import struct
from pathlib import Path

import bpy
import bpy.utils.previews

ASSETS = Path(__file__).parent / 'assets'
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_ICON_BYTES = 2 * 1024 * 1024
_previews = None
_images = {}


def legacy_directory():
    """Where versions before 1.4 (and the add-on installed as a legacy add-on) keep data."""
    return Path(bpy.utils.user_resource('CONFIG')) / 'custom_pie_menu'


def data_directory():
    """Add-on data folder: the extension's user folder, or the legacy config folder."""
    package = __package__ or ''
    if package.startswith('bl_ext.'):
        folder = Path(bpy.utils.extension_path_user(package, create=True))
    else:
        config = bpy.utils.user_resource('CONFIG', create=True)
        if not config:
            raise OSError('Blender configuration folder is unavailable')
        folder = Path(config) / 'custom_pie_menu'
    # Absolute, because Blender resolves relative image paths against the open .blend file.
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def decode_png(encoded):
    if not isinstance(encoded, str) or len(encoded) > MAX_ICON_BYTES * 4 // 3 + 8:
        raise ValueError('Icon is larger than 2 MB')
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, UnicodeError):
        raise ValueError('Invalid embedded icon') from None
    if len(raw) < 33 or not raw.startswith(PNG_SIGNATURE) or raw[12:16] != b'IHDR':
        raise ValueError('Embedded icon must be a PNG image')
    width, height = struct.unpack('>II', raw[16:24])
    if not 1 <= width <= 512 or not 1 <= height <= 512:
        raise ValueError('Embedded icon dimensions must be 1 to 512 pixels')
    if len(raw) > MAX_ICON_BYTES:
        raise ValueError('Icon is larger than 2 MB')
    return raw


def icon_path(encoded):
    raw = decode_png(encoded)
    digest = hashlib.sha256(raw).hexdigest()
    folder = data_directory() / 'icons'
    folder.mkdir(exist_ok=True)
    path = folder / (digest + '.png')
    if not path.exists() or path.read_bytes() != raw:
        path.write_bytes(raw)
    return path


def import_icon(filepath):
    path = Path(filepath)
    if path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError('Source image is larger than 20 MB')
    image = bpy.data.images.load(str(path), check_existing=False)
    temporary = None
    try:
        width, height = image.size
        if width < 1 or height < 1:
            raise ValueError('Image could not be decoded')
        factor = min(1.0, 256 / max(width, height))
        if factor < 1:
            image.scale(max(1, round(width * factor)), max(1, round(height * factor)))
        folder = data_directory() / 'icons'
        folder.mkdir(exist_ok=True)
        # The source file is never changed; Blender owns this separate image datablock.
        import uuid
        temporary = folder / ('import-' + uuid.uuid4().hex + '.png')
        image.filepath_raw = str(temporary)
        image.file_format = 'PNG'
        image.save()
        encoded = base64.b64encode(temporary.read_bytes()).decode('ascii')
        icon_path(encoded)
        return encoded, path.name
    finally:
        bpy.data.images.remove(image)
        if temporary and temporary.exists():
            temporary.unlink()


def preview_file(path):
    global _previews
    if _previews is None:
        _previews = bpy.utils.previews.new()
    key = str(path)
    if key not in _previews:
        _previews.load(key, key, 'IMAGE')
    return _previews[key].icon_id


def preview_icon(encoded):
    try:
        return preview_file(icon_path(encoded))
    except (OSError, ValueError, RuntimeError):
        return 0


def direction_icon(direction):
    return preview_file(ASSETS / ('arrow_' + direction + '.png'))


def image_file(path):
    """Call before installing a draw callback, never mutate bpy.data during drawing."""
    key = str(path)
    image = _images.get(key)
    try:
        if image and image.name in bpy.data.images:
            return image
    except ReferenceError:
        pass
    image = bpy.data.images.load(key, check_existing=False)
    image.name = '.CPM Icon ' + path.stem
    image.colorspace_settings.name = 'Non-Color'
    image.alpha_mode = 'STRAIGHT'
    _images[key] = image
    return image


def pixels(image):
    """RGBA pixels as a (height, width, 4) array; row 0 is the bottom of the image."""
    import numpy
    width, height = image.size
    data = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(data)
    return data.reshape(height, width, 4)


def _box_weights(source, target):
    import numpy
    scale = source / target
    weights = numpy.zeros((target, source), dtype=numpy.float32)
    for index in range(target):
        start, end = index * scale, (index + 1) * scale
        for pixel in range(int(start), min(source, math.ceil(end))):
            weights[index, pixel] = min(end, pixel + 1) - max(start, pixel)
        weights[index] /= weights[index].sum()
    return weights


def resample(rgba, width, height):
    """Area-average resize with premultiplied alpha.

    Icons are drawn texel-to-pixel at their final size, so the GPU never filters
    them and edges stay as sharp as Blender's own icons.
    """
    import numpy
    source = rgba.astype(numpy.float32)
    premultiplied = source.copy()
    premultiplied[..., :3] *= source[..., 3:4]
    rows = _box_weights(source.shape[0], height)
    columns = _box_weights(source.shape[1], width)
    result = numpy.einsum('ij,jkc->ikc', rows, premultiplied)
    result = numpy.einsum('kl,ilc->ikc', columns, result)
    alpha = result[..., 3:4]
    result[..., :3] = numpy.where(alpha > 1e-6, result[..., :3] / numpy.maximum(alpha, 1e-6), 0)
    return numpy.clip(result, 0, 1)


def clear():
    global _previews
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None
    for image in _images.values():
        try:
            bpy.data.images.remove(image)
        except (ReferenceError, RuntimeError):
            pass
    _images.clear()
