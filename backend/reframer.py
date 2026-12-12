import asyncio
import subprocess
import json
import os
import ffbin  # type: ignore
import math
import sys
import types
from PIL import Image # type: ignore

# mediapipe internally imports cv2 only for its drawing utilities (drawing_styles.py ->
# drawing_utils.py). Our code never calls any drawing functions. We pre-stub cv2 in
# sys.modules so the native OpenCV binary (and its libGL dependency) is never loaded.
if 'cv2' not in sys.modules:
    _cv2_stub = types.ModuleType('cv2')
    sys.modules['cv2'] = _cv2_stub

import mediapipe as mp # type: ignore
from mediapipe.tasks import python # type: ignore
from mediapipe.tasks.python import vision # type: ignore
import io
from typing import Optional, Any
import logging

logger = logging.getLogger(__name__)

model_path = os.path.join(os.path.dirname(__file__), 'blaze_face_short_range.tflite')

def _ensure_model_exists():
  if not os.path.exists(model_path):
    import urllib.request
    url = "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite"
    urllib.request.urlretrieve(url, model_path)

_ensure_model_exists()
base_options = python.BaseOptions(model_asset_path=model_path)


def _run(cmd: list[str], timeout: float, text: bool = False) -> subprocess.CompletedProcess:
  """Run FFmpeg/ffprobe with a time limit so a stuck process can't hang the pipeline."""
  try:
    return subprocess.run(cmd, capture_output=True, text=text, timeout=timeout)
  except subprocess.TimeoutExpired as exc:
    raise RuntimeError(f"{os.path.basename(cmd[0])} took longer than {timeout:.0f}s and was stopped") from exc

options = vision.FaceDetectorOptions(base_options=base_options)
face_detector = vision.FaceDetector.create_from_options(options)

async def process_clip(
  video_path: str,
  suggestion: dict[str, Any],
  output_dir: str,
  project_id: str,
  forced_layout_mode: Optional[str] = None,
  layout: str = "facecam",
) -> dict[str, Any]:
  """
  Full pipeline for one clip:
  1. Cut raw clip at suggestion timestamps
  2. Sample frames using FFmpeg
  3. Detect faces in sampled frames (with deduplication)
  4. Generate keyframes & apply dynamic face-reactive zoom using sendcmd
  5. Return clip metadata
  """

  raw_clip = os.path.join(
    output_dir,
    f"raw_{project_id}_{suggestion['start']}.mp4"
  )
  output_clip = os.path.join(
    output_dir,
    f"clip_{project_id}_{suggestion['start']}.mp4"
  )
  duration = suggestion['end'] - suggestion['start']

  # FFmpeg and face detection block for seconds to minutes, so they run in a
  # worker thread; otherwise the whole server (progress updates included)
  # would freeze while a clip renders.
  try:
    await _cut_raw_clip(
      video_path, suggestion['start'],
      suggestion['end'], raw_clip
    )

    width, height = await asyncio.to_thread(_get_video_dimensions, raw_clip)
    frames = await asyncio.to_thread(_extract_sample_frames, raw_clip)
    face_data = await asyncio.to_thread(_detect_faces_all_frames, frames, width, height)

    layout_mode = "dynamic_zoom"
    facecam = await asyncio.to_thread(_find_facecam, frames) if layout == "facecam" else None
    if layout == "blur_fit" and await _reframe_blur_fit(raw_clip, output_clip):
      layout_mode, face_count = "blur_fit", len(face_data) and 1
    elif facecam and await _reframe_facecam_stacked(raw_clip, output_clip, width, height, facecam):
      layout_mode, face_count = "facecam_stacked", 1
    else:
      success, face_count = await _reframe_dynamic_zoom(raw_clip, output_clip, width, height, face_data, duration)
      if not success:
        await _reframe_static_fallback(raw_clip, output_clip, width, height, face_data)
  finally:
    if os.path.exists(raw_clip):
      os.remove(raw_clip)

  return {
    "file_path": output_clip,
    "start_time": suggestion['start'],
    "end_time": suggestion['end'],
    "duration": duration,
    "title": suggestion.get('title', ''),
    "reason": suggestion.get('reason', ''),
    "viral_score": suggestion.get('viral_score', 0),
    "face_count": face_count,
    "layout_mode": layout_mode,
    "needs_user_confirm": False,
    "reframed": True
  }


def _extract_sample_frames(video_path: str) -> list[Image.Image]:
  """
  Extract 1 frame per second as raw bytes using FFmpeg.
  No temp files — pipe directly to memory.
  """
  ffmpeg_path = ffbin.ffmpeg()
  result = _run([
    ffmpeg_path, "-i", video_path,
    "-vf", "fps=1",
    "-f", "image2pipe",
    "-vcodec", "mjpeg",
    "pipe:1"
  ], timeout=300)

  raw = result.stdout
  frames = []
  start = 0
  while True:
    start = raw.find(b'\xff\xd8', start)
    if start == -1:
      break
    end = raw.find(b'\xff\xd9', start)
    if end == -1:
      break
    jpeg_bytes = bytes(raw[start:end + 2])
    try:
      img = Image.open(io.BytesIO(jpeg_bytes))
      frames.append(img)
    except Exception:
      pass
    start = end + 2

  return frames


def _detect_faces_all_frames(
  frames: list[Image.Image],
  vid_width: int,
  vid_height: int
) -> list[list[dict]]:
  """
  Run MediaPipe face detection on each PIL frame.
  Applies deduplication tracking rules.
  """
  import numpy as np # type: ignore

  all_faces = []
  for frame in frames:
    rgb = np.array(frame.convert('RGB'))
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    results = face_detector.detect(mp_image)
    faces = []
    if results.detections:
      for det in results.detections:
        bb = det.bounding_box
        cx = bb.origin_x + bb.width / 2
        cy = bb.origin_y + bb.height / 2
        fw = bb.width
        fh = bb.height
        size = bb.height / vid_height

        # Deduplication Rule: Remove size < 0.05
        if size < 0.05:
            continue

        faces.append({
          "cx": cx, "cy": cy,
          "w": fw, "h": fh,
          "size": size
        })

    # Deduplication Rule: Remove detections within 50px of another
    valid_faces = []
    for f in faces:
        is_dup = False
        for vf in valid_faces:
            if math.hypot(f['cx'] - vf['cx'], f['cy'] - vf['cy']) < 50:
                is_dup = True
                break
        if not is_dup:
            valid_faces.append(f)

    all_faces.append(valid_faces)
  return all_faces


def _find_facecam(frames: list[Image.Image]) -> Optional[dict]:
  """
  Locate a streamer facecam overlay: a small face sitting in the same spot in most frames.
  The short-range face model misses faces this small on a full 1080p frame, so detect on
  overlapping quarter-size tiles, where the face is big enough. Returns the face's median
  centre and height in source pixels, or None (IRL footage: faces move around).
  """
  import numpy as np # type: ignore

  sampled = frames[::3]
  hits = []  # (frame_idx, cx, cy, face_h)
  for i, frame in enumerate(sampled):
    rgb = np.array(frame.convert('RGB'))
    H, W = rgb.shape[:2]
    th, tw = H // 4, W // 4
    for y in range(0, H - th + 1, th // 2):
      for x in range(0, W - tw + 1, tw // 2):
        tile = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb[y:y+th, x:x+tw]))
        for det in face_detector.detect(tile).detections:
          bb = det.bounding_box
          if bb.height < 0.2 * H:  # facecam faces are small; big faces are the main shot
            hits.append((i, x + bb.origin_x + bb.width / 2, y + bb.origin_y + bb.height / 2, bb.height))
  if not sampled or not hits:
    return None

  # ponytail: one median position per clip; a facecam that moves mid-clip gets the median spot
  radius = 0.04 * frames[0].width
  best = max(hits, key=lambda h: len({o[0] for o in hits if math.hypot(o[1] - h[1], o[2] - h[2]) < radius}))
  near = [o for o in hits if math.hypot(o[1] - best[1], o[2] - best[2]) < radius]
  if len({o[0] for o in near}) < 0.6 * len(sampled):
    return None
  med = lambda vals: sorted(vals)[len(vals) // 2]
  return {"cx": med([o[1] for o in near]), "cy": med([o[2] for o in near]), "h": med([o[3] for o in near])}


def facecam_graph(vid_width: int, vid_height: int, cam: dict) -> str:
  """Filter chain (input label supplied by the caller): facecam 4:3 panel on top, gameplay centre below, 1080x1920."""
  cam_h = min(2.6 * cam["h"], vid_height)
  cam_w = min(cam_h * 4 / 3, vid_width)
  cam_x = max(0.0, min(cam["cx"] - cam_w / 2, vid_width - cam_w))
  cam_y = max(0.0, min(cam["cy"] - 0.55 * cam_h, vid_height - cam_h))
  top_h = 810  # 1080 * 3/4
  bot_h = 1920 - top_h
  game_w = min(vid_height * 1080 / bot_h, vid_width)
  game_x = (vid_width - game_w) / 2
  return (
    f"split[fa][fb];"
    f"[fa]crop={int(cam_w)}:{int(cam_h)}:{int(cam_x)}:{int(cam_y)},scale=1080:{top_h}[ftop];"
    f"[fb]crop={int(game_w)}:{vid_height}:{int(game_x)}:0,scale=1080:{bot_h}[fbot];"
    f"[ftop][fbot]vstack,setsar=1"
  )


def blur_fit_graph() -> str:
  """Whole frame centred on a blurred, darkened fill of itself, 1080x1920."""
  return ("split[ba][bb];"
          "[ba]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2,eq=brightness=-0.12[bbg];"
          "[bb]scale=1080:-2[bfg];"
          "[bbg][bfg]overlay=0:(H-h)/2,setsar=1")


async def _reframe_facecam_stacked(
  input_path: str,
  output_path: str,
  vid_width: int,
  vid_height: int,
  cam: dict
) -> bool:
  """
  Stream layout for 9:16: facecam region on top (4:3, 2.6x face height, face just below
  centre: wider/taller boxes spill into chat docked under the cam), gameplay centre below.
  """
  filter_cx = "[0:v]" + facecam_graph(vid_width, vid_height, cam)
  cmd = [ffbin.ffmpeg(), "-i", input_path, "-filter_complex", filter_cx, "-c:a", "copy", output_path, "-y"]
  try:
    result = await asyncio.to_thread(_run, cmd, 900)
  except RuntimeError as exc:
    logger.error(f"FFmpeg facecam stacked reframe failed: {exc}")
    return False
  if result.returncode != 0:
    logger.error(f"FFmpeg facecam stacked reframe failed: {result.stderr.decode()}")
    return False
  return True


async def _reframe_blur_fit(input_path: str, output_path: str) -> bool:
  """
  Whole frame, nothing cropped: the 16:9 picture centred on a blurred, darkened fill of itself.
  For moment/cinematic clips, where cropping to the middle third throws away the composition.
  """
  filter_cx = "[0:v]" + blur_fit_graph()
  cmd = [ffbin.ffmpeg(), "-i", input_path, "-filter_complex", filter_cx, "-c:a", "copy", output_path, "-y"]
  try:
    result = await asyncio.to_thread(_run, cmd, 900)
  except RuntimeError as exc:
    logger.error(f"FFmpeg blur-fit reframe failed: {exc}")
    return False
  if result.returncode != 0:
    logger.error(f"FFmpeg blur-fit reframe failed: {result.stderr.decode()[-400:]}")
    return False
  return True


def _ease_in_out(t: float) -> float:
    return 2 * t * t if t < 0.5 else 1 - math.pow(-2 * t + 2, 2) / 2


async def _reframe_dynamic_zoom(
  input_path: str,
  output_path: str,
  vid_width: int,
  vid_height: int,
  face_data: list[list[dict]],
  duration: float
) -> tuple[bool, int]:
    fps = 30
    total_frames = int(duration * fps)

    # Majority vote for face count
    face_counts = [len(f) for f in face_data]
    overall_face_count = max(set(face_counts), key=face_counts.count) if face_counts else 0

    # Step 3: Build per-second keyframes list
    sec_targets = []
    total_secs = math.ceil(duration)
    for sec_data in face_data:
        if sec_data:
            # Pick the largest face to track
            face = max(sec_data, key=lambda f: f['size'])
            size = face['size']
            if size < 0.10: zoom_target = 2.8
            elif size < 0.20: zoom_target = 2.2
            elif size < 0.35: zoom_target = 1.7
            else: zoom_target = 1.3
            sec_targets.append({
                "has_face": True,
                "zoom": zoom_target,
                "cx": face['cx'],
                "cy": face['cy']
            })
        else:
            sec_targets.append({
                "has_face": False,
                "zoom": 1.0,
                "cx": vid_width / 2.0,
                "cy": vid_height / 2.0
            })

    # Pad sec_targets to fill entire duration if frames were missed
    while len(sec_targets) < total_secs:
        sec_targets.append(sec_targets[-1] if sec_targets else {"has_face": False, "zoom": 1.0, "cx": vid_width / 2.0, "cy": vid_height / 2.0})

    frame_crops = []
    last_face_zoom = 1.0
    last_face_cx = vid_width / 2.0
    last_face_cy = vid_height / 2.0

    frames_since_face_lost = 0
    ZOOM_OUT_HOLD = int(2 * fps)  # wait 2s after face loss before zoom-out starts
    ZOOM_OUT_DUR = int(1 * fps)   # complete zoom-out transition in ~1s
    NO_FACE_ZOOM_RETAIN = 0.75    # keep 75% of last face zoom (relative to 1.0)
    REACQUIRE_DUR = int(0.7 * fps)  # smooth zoom/pan back to face in ~0.7s

    # Track rendered state so reacquire can ease from current framing.
    rendered_zoom = 1.0
    rendered_cx = vid_width / 2.0
    rendered_cy = vid_height / 2.0
    prev_has_face = False

    reacquire_frames = REACQUIRE_DUR
    reacquire_start_zoom = rendered_zoom
    reacquire_start_cx = rendered_cx
    reacquire_start_cy = rendered_cy
    reacquire_end_zoom = rendered_zoom
    reacquire_end_cx = rendered_cx
    reacquire_end_cy = rendered_cy

    # Step 4 & 5: Interpolate keyframes and convert to crop parameters
    for f_idx in range(total_frames):
        sec = min(int(f_idx / fps), total_secs - 1)
        target = sec_targets[sec]

        current_zoom = 1.0
        current_cx = vid_width / 2.0
        current_cy = vid_height / 2.0

        if target["has_face"]:
            frames_since_face_lost = 0
            face_zoom = target["zoom"]
            face_cx = target["cx"]
            face_cy = target["cy"]

            # Start a smooth transition when a face is re-detected.
            if not prev_has_face:
                reacquire_frames = 0
                reacquire_start_zoom = rendered_zoom
                reacquire_start_cx = rendered_cx
                reacquire_start_cy = rendered_cy
                reacquire_end_zoom = face_zoom
                reacquire_end_cx = face_cx
                reacquire_end_cy = face_cy

            if reacquire_frames < REACQUIRE_DUR:
                t = min(1.0, (reacquire_frames + 1) / float(REACQUIRE_DUR))
                eased = _ease_in_out(t)
                current_zoom = reacquire_start_zoom + (reacquire_end_zoom - reacquire_start_zoom) * eased
                current_cx = reacquire_start_cx + (reacquire_end_cx - reacquire_start_cx) * eased
                current_cy = reacquire_start_cy + (reacquire_end_cy - reacquire_start_cy) * eased
                reacquire_frames += 1
            else:
                current_zoom = face_zoom
                current_cx = face_cx
                current_cy = face_cy

            last_face_zoom = face_zoom
            last_face_cx = face_cx
            last_face_cy = face_cy
        else:
            frames_since_face_lost += 1
            reacquire_frames = REACQUIRE_DUR
            if frames_since_face_lost > ZOOM_OUT_HOLD:
                progress = min(1.0, (frames_since_face_lost - ZOOM_OUT_HOLD) / float(ZOOM_OUT_DUR))
                eased = _ease_in_out(progress)
                target_zoom = 1.0 + (last_face_zoom - 1.0) * NO_FACE_ZOOM_RETAIN
                current_zoom = last_face_zoom + (target_zoom - last_face_zoom) * eased
                current_cx = last_face_cx + (vid_width / 2.0 - last_face_cx) * eased
                current_cy = last_face_cy + (vid_height / 2.0 - last_face_cy) * eased
            else:
                # Hold before zooming out
                current_zoom = last_face_zoom
                current_cx = last_face_cx
                current_cy = last_face_cy

        prev_has_face = target["has_face"]
        rendered_zoom = current_zoom
        rendered_cx = current_cx
        rendered_cy = current_cy

        crop_h = float(vid_height) / current_zoom
        crop_w = crop_h * 9.0 / 16.0

        # Ensure we don't request a width larger than the original video horizontally
        if crop_w > vid_width:
            crop_w = vid_width
            crop_h = crop_w * 16.0 / 9.0
            if crop_h > vid_height:
                crop_h = vid_height
            crop_w = crop_h * 9.0 / 16.0

        crop_x = current_cx - crop_w / 2.0
        crop_y = current_cy - crop_h / 2.0

        crop_x = max(0.0, min(crop_x, float(vid_width) - crop_w))
        crop_y = max(0.0, min(crop_y, float(vid_height) - crop_h))

        frame_crops.append({
            "ts": f_idx / float(fps),
            "w": int(crop_w), "h": int(crop_h),
            "x": int(crop_x), "y": int(crop_y)
        })

    # Step 6: Write sendcmd file
    cmd_file = input_path + ".sendcmd"
    lines = []
    for c in frame_crops:
        ts_str = f"{c['ts']:.3f}"
        lines.append(f"{ts_str} crop w {c['w']}, crop h {c['h']}, crop x {c['x']}, crop y {c['y']};")

    with open(cmd_file, 'w') as f:
        f.write('\n'.join(lines))

    filter_cmd_file = cmd_file.replace('\\', '/')

    # Step 7: Apply sendcmd with FFmpeg padding output logic to 1080x1920
    filter_cx = (
      f"sendcmd=f='{filter_cmd_file}',"
      f"crop={int(vid_height*9/16)}:{vid_height}:0:0,"
      f"scale=1080:1920:force_original_aspect_ratio=decrease,"
      f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2"
    )

    ffmpeg_path = ffbin.ffmpeg()
    cmd = [
      ffmpeg_path,
      "-i", input_path,
      "-vf", filter_cx,
      "-c:a", "copy",
      output_path, "-y"
    ]

    try:
        result = await asyncio.to_thread(_run, cmd, 900)
    except RuntimeError as exc:
        logger.error(f"FFmpeg dynamic sendcmd reframe failed: {exc}")
        return False, overall_face_count
    finally:
        if os.path.exists(cmd_file):
            os.remove(cmd_file)

    if result.returncode != 0:
        logger.error(f"FFmpeg dynamic sendcmd reframe failed: {result.stderr.decode(errors='replace')[-1500:]}")
        return False, overall_face_count

    return True, overall_face_count


async def _reframe_static_fallback(
  input_path: str,
  output_path: str,
  vid_width: int,
  vid_height: int,
  face_data: list[list[dict]]
) -> None:
  """
  Fallback static crop in case dynamic sendcmd fails.
  """
  all_faces = [f for sec_data in face_data for f in sec_data]

  if not all_faces:
      avg_cx = vid_width / 2.0
  else:
      avg_cx = sum(f['cx'] for f in all_faces) / len(all_faces)

  crop_h = vid_height
  crop_w = crop_h * 9.0 / 16.0

  if crop_w > vid_width:
      crop_w = vid_width
      crop_h = crop_w * 16.0 / 9.0

  crop_x = avg_cx - crop_w / 2.0
  crop_x = max(0.0, min(crop_x, float(vid_width) - crop_w))
  crop_y = (vid_height - crop_h) / 2.0

  filter_cx = (
      f"crop={int(crop_w)}:{int(crop_h)}:{int(crop_x)}:{int(crop_y)},"
      f"scale=1080:1920:force_original_aspect_ratio=decrease,"
      f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2"
  )

  ffmpeg_path = ffbin.ffmpeg()
  cmd = [
    ffmpeg_path, "-i", input_path,
    "-vf", filter_cx,
    "-c:a", "copy", output_path, "-y"
  ]
  result = await asyncio.to_thread(_run, cmd, 900)
  if result.returncode != 0:
    raise RuntimeError(
      f"FFmpeg static fallback reframe failed: {result.stderr.decode(errors='replace')[-500:]}"
    )


def _get_video_dimensions(video_path: str) -> tuple[int, int]:
  """
  Use ffprobe to get width and height.
  """
  ffprobe_path = ffbin.ffprobe()
  cmd = [
      ffprobe_path,
      "-v", "error", "-select_streams", "v:0",
      "-show_entries", "stream=width,height", "-of", "json", video_path
  ]
  result = _run(cmd, timeout=60, text=True)
  if result.returncode != 0:
      raise RuntimeError(f"FFprobe failed: {result.stderr}")
  data = json.loads(result.stdout)
  stream = data["streams"][0]
  return stream["width"], stream["height"]

async def _cut_raw_clip(
  video_path: str,
  start: float,
  end: float,
  output_path: str
) -> None:
  """
  ffmpeg -ss {start} -i {video_path} ...
  """
  duration = end - start
  ffmpeg_path = ffbin.ffmpeg()
  cmd = [
      ffmpeg_path, "-y", "-ss", str(start), "-i", video_path,
      "-t", str(duration), "-c", "copy", output_path
  ]
  result = await asyncio.to_thread(_run, cmd, 300, True)
  if result.returncode != 0:
      raise RuntimeError(f"FFmpeg failed cutting raw clip: {result.stderr[-500:]}")
