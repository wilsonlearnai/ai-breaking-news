"""Cut the main subject (person, plane, passport, building...) out of its photo for the overlay poster.
ISNet general-use (ONNX, via onnxruntime) - the same model rembg uses, run directly so the runner only installs onnxruntime.
cut(im, dest) -> dest (RGBA PNG cropped to the subject) or None when the model is missing or the mask looks wrong. Never raises."""
import os, sys, pathlib, urllib.request
import numpy as np
from PIL import Image, ImageFilter

URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx"
MODEL = pathlib.Path(os.environ.get("CUTOUT_MODEL", pathlib.Path.home() / ".cache" / "isnet-general-use.onnx"))
_sess = None

def session():
    global _sess
    if _sess is None:
        import onnxruntime as ort
        if not MODEL.exists():
            MODEL.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(URL, MODEL)
        _sess = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
    return _sess

def mask_of(im):
    s = session()
    x = np.asarray(im.convert("RGB").resize((1024, 1024), Image.LANCZOS), dtype=np.float32)
    x = x / max(float(x.max()), 1e-6)
    x = (x - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([1.0, 1.0, 1.0], dtype=np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    y = s.run(None, {s.get_inputs()[0].name: x})[0][0, 0]
    y = (y - y.min()) / max(float(y.max() - y.min()), 1e-6)
    return Image.fromarray((y * 255).astype(np.uint8)).resize(im.size, Image.LANCZOS)

def cut(im, dest):
    try:
        im = im.convert("RGB"); im.thumbnail((1600, 1600))
        m = mask_of(im)
        a = np.asarray(m)
        cover = float((a > 128).mean())
        if not 0.12 <= cover <= 0.92:  # nothing found, or the whole frame: not a usable cut-out
            print(f"cutout skipped (subject covers {cover:.0%})", file=sys.stderr); return None
        m = m.point(lambda v: 0 if v < 70 else 255 if v > 140 else int((v - 70) / 70 * 255))  # firm alpha: no see-through patches inside the subject
        m = m.filter(ImageFilter.GaussianBlur(1.2))  # soft edge so it sits in the scene
        rgba = im.copy(); rgba.putalpha(m)
        box = m.point(lambda v: 255 if v > 40 else 0).getbbox()
        if box: rgba = rgba.crop(box)
        rgba.save(dest)
        return str(dest)
    except Exception as e:
        print("cutout failed:", str(e)[:150], file=sys.stderr); return None
