"""ICC-positive/negative controls, independent of benchmark data and APIs."""
import ctypes
import ctypes.util
import io
import json

from PIL import Image, ImageCms, ImageDraw
import pytest

from examples.desktop_color_compat import check_color_managed_overlay, convert
from examples.desktop_missing_graders import check_rect_overlay_position_and_size


def generated_wide_rgb_profile():
    library = ctypes.util.find_library("lcms2")
    if not library: pytest.skip("LittleCMS2 profile-generation library unavailable")
    cms = ctypes.CDLL(library)
    class xyY(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("Y", ctypes.c_double)]
    class Primaries(ctypes.Structure):
        _fields_ = [("red", xyY), ("green", xyY), ("blue", xyY)]
    cms.cmsBuildGamma.argtypes = [ctypes.c_void_p, ctypes.c_double]; cms.cmsBuildGamma.restype = ctypes.c_void_p
    cms.cmsCreateRGBProfile.argtypes = [ctypes.POINTER(xyY), ctypes.POINTER(Primaries), ctypes.POINTER(ctypes.c_void_p)]
    cms.cmsCreateRGBProfile.restype = ctypes.c_void_p
    cms.cmsSaveProfileToMem.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    cms.cmsCloseProfile.argtypes = [ctypes.c_void_p]; cms.cmsFreeToneCurve.argtypes = [ctypes.c_void_p]
    curve = cms.cmsBuildGamma(None, 2.2)
    white = xyY(.3127, .3290, 1)
    primaries = Primaries(xyY(.68, .32, 1), xyY(.265, .690, 1), xyY(.150, .060, 1))
    handle = cms.cmsCreateRGBProfile(ctypes.byref(white), ctypes.byref(primaries), (ctypes.c_void_p*3)(curve, curve, curve))
    try:
        size = ctypes.c_uint32(); assert cms.cmsSaveProfileToMem(handle, None, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        assert cms.cmsSaveProfileToMem(handle, buffer, ctypes.byref(size))
        return bytes(buffer.raw[:size.value])
    finally:
        cms.cmsCloseProfile(handle); cms.cmsFreeToneCurve(curve)


@pytest.fixture
def profiles_and_images(tmp_path):
    wide = generated_wide_rgb_profile(); srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    background = Image.new("RGBA", (480, 320), (55, 80, 110, 255))
    overlay = Image.new("RGBA", (800, 800), "white")
    ImageDraw.Draw(overlay).polygon([(0, 790), (400, 0), (790, 790)], fill=(255, 192, 0, 255))
    bg_path, overlay_path = tmp_path / "background.png", tmp_path / "overlay.png"
    background.save(bg_path, icc_profile=wide); overlay.save(overlay_path, icc_profile=srgb)
    transformed = convert(overlay, ImageCms.ImageCmsProfile(io.BytesIO(srgb)), ImageCms.ImageCmsProfile(io.BytesIO(wide)))
    result = background.copy(); result.paste(transformed.resize((160, 160), Image.Resampling.LANCZOS), (320, 0))
    result_path = tmp_path / "result.png"; result.save(result_path, icc_profile=wide)
    return bg_path, overlay_path, result_path, wide


def test_correct_mixed_profile_composite_passes_without_widening_tolerances(tmp_path, profiles_and_images):
    background, overlay, result, _ = profiles_and_images
    assert check_rect_overlay_position_and_size(result, background_path=background, overlay_path=overlay) == 0
    assert check_color_managed_overlay(result, background_path=background, overlay_path=overlay, directory=tmp_path / "evidence") == 1
    evidence = json.loads((tmp_path / "evidence/evidence.json").read_text())
    assert evidence["color_management"]["numeric_tolerances_changed"] is False
    assert evidence["color_management"]["result_conversion_applied"] is False
    assert evidence["policy"]["background_channel_tolerance"] == 2
    assert evidence["policy"]["overlay_matching_fraction_min"] == .99
    assert evidence["result_file_unchanged"]


@pytest.mark.parametrize("damage", ["wrong_corner", "wrong_size", "wrong_content", "background_edit"])
def test_color_management_does_not_accept_content_or_geometry_errors(tmp_path, profiles_and_images, damage):
    background, overlay, result, wide = profiles_and_images
    with Image.open(background) as source, Image.open(result) as actual:
        source, actual = source.convert("RGBA"), actual.convert("RGBA")
        patch = actual.crop((320, 0, 480, 160))
        if damage == "wrong_corner": source.paste(patch, (0, 0)); actual = source
        elif damage == "wrong_size": source.paste(patch.resize((164, 160)), (316, 0)); actual = source
        elif damage == "wrong_content": actual.paste("blue", (320, 0, 480, 160))
        else: actual.putpixel((0, 319), (255, 0, 255, 255))
        actual.save(result, icc_profile=wide)
    assert check_color_managed_overlay(result, background_path=background, overlay_path=overlay, directory=tmp_path / "negative") == 0
