"""Lens profiles and clip calibration for the actual transmitted field of view."""

import json, math
from pathlib import Path
import numpy as np
import cv2 as cv
import av

BASE = Path(__file__).resolve().parents[1]
SAMPLE = BASE / "lenses/O3-Avata-16x9.json"


def profile(file):
    if Path(file).stat().st_size > 2_000_000:
        raise ValueError("Choose a smaller lens profile.")
    obj = json.loads(Path(file).read_text(encoding="utf-8-sig"))
    if obj.get("distortion_model") not in (
        None,
        "opencv_fisheye",
        "fisheye",
    ) or obj.get("digital_lens"):
        raise ValueError(
            "Choose a single OpenCV fisheye profile without digital stretch."
        )
    dim = obj["calib_dimension"]
    p = obj["fisheye_params"]
    w, h = int(dim["w"]), int(dim["h"])
    K = np.array(p["camera_matrix"], np.float64).reshape(3, 3)
    D = np.array(p["distortion_coeffs"], np.float64).reshape(4, 1)
    if (
        min(w, h) < 1
        or not np.isfinite(K).all()
        or not np.isfinite(D).all()
        or not (0 < K[0, 2] < w and 0 < K[1, 2] < h and K[0, 0] > 1 and K[1, 1] > 1)
    ):
        raise ValueError("Invalid lens geometry.")
    return w, h, K, D


def maps(mode, cal, w, h, strength):
    if cal is not None:
        W, H, K, D = cal
        if abs((w / h) / (W / H) - 1) > 0.025:
            return None
        K = np.diag([w / W, h / H, 1.0]) @ K
        target = cv.fisheye.estimateNewCameraMatrixForUndistortRectify(
            K, D, (w, h), np.eye(3), balance=0
        )
        if not np.isfinite(target).all() or target[0, 0] < 1:
            raise ValueError("Unsupported lens parameters")
        a, b = cv.fisheye.initUndistortRectifyMap(
            K, D, np.eye(3), target, (w, h), cv.CV_32FC1
        )
    else:
        f = w * 0.68
        K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]])
        k = {"O3 Normal": -0.085, "O3 Wide": -0.22, "O3 Ultra": -0.34}.get(mode, -0.35)
        a, b = cv.initUndistortRectifyMap(
            K, np.array([k, 0.0, 0.0, 0.0]), None, K, (w, h), cv.CV_32FC1
        )
    t = strength / 100
    a *= t
    b *= t
    a += np.arange(w, dtype=np.float32)[None, :] * (1 - t)
    b += np.arange(h, dtype=np.float32)[:, None] * (1 - t)
    return a, b


def solve(points, w, h):
    if len(points) < 9:
        raise ValueError(
            f"Only {len(points)} different grid views. Fill more of the frame and show the whole grid at 12–20 different angles."
        )
    world = np.zeros((1, 54, 3), np.float64)
    world[0, :, :2] = np.mgrid[0:9, 0:6].T.reshape(-1, 2)
    K = np.eye(3)
    K[0, 0] = K[1, 1] = w * 0.62
    K[:2, 2] = [w / 2, h / 2]
    err, K, D, _, _ = cv.fisheye.calibrate(
        [world] * len(points),
        points,
        (w, h),
        K,
        np.zeros((4, 1)),
        flags=cv.fisheye.CALIB_USE_INTRINSIC_GUESS
        | cv.fisheye.CALIB_RECOMPUTE_EXTRINSIC
        | cv.fisheye.CALIB_FIX_SKEW,
        criteria=(cv.TERM_CRITERIA_EPS | cv.TERM_CRITERIA_COUNT, 50, 1e-7),
    )
    if (
        not math.isfinite(err)
        or err > 2.0
        or not 0.15 * w < K[0, 0] < 3 * w
        or not 0.15 * w < K[1, 1] < 3 * w
    ):
        raise ValueError(
            "Calibration fit is poor. Try a sharper clip with a flat board and more varied angles."
        )
    return dict(
        name="DRIFT • Custom lens",
        calib_dimension=dict(w=w, h=h),
        fisheye_params=dict(
            camera_matrix=K.tolist(),
            distortion_coeffs=D.ravel().tolist(),
            RMS_error=err,
        ),
        num_images=len(points),
    )


def calibrate(path, progress):
    points = []
    with av.open(str(path)) as clip:
        stream = clip.streams.video[0]
        step = max(1, int(float(stream.average_rate or 30) * 0.32))
        for i, frame in enumerate(clip.decode(stream)):
            if i % step:
                continue
            if i > step * 119 or len(points) >= 24:
                break
            im = frame.to_ndarray(format="gray")
            h, w = im.shape
            if not progress(len(points), int(i / step)):
                return
            ratio = min(1.0, 1000 / w)
            small = cv.resize(im, None, fx=ratio, fy=ratio)
            ok, pts = cv.findChessboardCornersSB(
                small, (9, 6), flags=cv.CALIB_CB_NORMALIZE_IMAGE
            )
            if not ok:
                continue
            pts = (pts.reshape(1, 54, 2) / ratio).astype(np.float64)
            if np.ptp(pts[0, :, 0]) < 0.15 * w:
                continue
            if all(np.mean(np.abs(pts - p)) > 0.022 * w for p in points):
                points.append(pts)
    return solve(points, w, h)
