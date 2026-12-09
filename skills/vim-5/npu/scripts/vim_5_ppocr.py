# Copyright (C) 2024-2025 Amlogic, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""PP-OCRv4 preprocessing and decoding adapted from Amlogic Model Playground."""

from pathlib import Path

import cv2
import numpy as np
import pyclipper


# CONFIGURATION
DET_MODEL_WIDTH = 640
DET_MODEL_HEIGHT = 640
REC_MODEL_WIDTH = 320
REC_MODEL_HEIGHT = 48

BOX_THRESH = 0.3
BOX_SCORE_THRESH = 0.6
UNCLIP_RATIO = 1.5
MIN_SIZE = 3

DET_MEAN = np.array([123.675, 116.28, 103.53], dtype=np.float32)
DET_STD = np.array([58.395, 57.12, 57.375], dtype=np.float32)
REC_MEAN = np.array([127.5, 127.5, 127.5], dtype=np.float32)
REC_STD = np.array([127.5, 127.5, 127.5], dtype=np.float32)


# UTILS
def load_dictionary(path: Path) -> list[str]:
    return ["", *path.read_text(encoding="utf-8").splitlines(), " "]

def cpp_round(x):
    """ Matches C++ std::round behavior (Round half away from zero) """
    return np.where(x >= 0.0, np.floor(x + 0.5), np.ceil(x - 0.5))

def apply_quantization(tensor, s, zp, tensor_type):
    """ Quantize float tensor to integer based on hardware attributes """
    if tensor_type == 0:
        return tensor  # FP32

    val = cpp_round(tensor / s + zp)
    if tensor_type == 2:   # INT8
        return np.clip(val, -128, 127).astype(np.int8)
    elif tensor_type == 3: # UINT8
        return np.clip(val, 0, 255).astype(np.uint8)
    elif tensor_type == 4: # INT16
        return np.clip(val, -32768, 32767).astype(np.int16)
    else:
        raise ValueError(f"Unsupported tensor type: {tensor_type}.")

def get_rotate_crop_image(img, points):
    """ Get the perspective transformed cropped image for slanted text """
    points = np.array(points, dtype=np.float32)
    img_crop_width = int(max(
        np.linalg.norm(points[0] - points[1]),
        np.linalg.norm(points[2] - points[3])))
    img_crop_height = int(max(
        np.linalg.norm(points[0] - points[3]),
        np.linalg.norm(points[1] - points[2])))

    if img_crop_width < 1 or img_crop_height < 1:
        return None

    pts_std = np.float32([
        [0, 0],
        [img_crop_width, 0],
        [img_crop_width, img_crop_height],
        [0, img_crop_height]
    ])

    M = cv2.getPerspectiveTransform(points, pts_std)
    dst_img = cv2.warpPerspective(
        img, M, (img_crop_width, img_crop_height),
        borderMode=cv2.BORDER_REPLICATE,
        flags=cv2.INTER_CUBIC)

    if dst_img.shape[0] * 1.0 / dst_img.shape[1] >= 1.5:
        dst_img = np.rot90(dst_img)

    return dst_img

# DET PIPELINE
def preprocess_det(image, s, zp, tensor_type):
    rgb_img = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    orig_h, orig_w = rgb_img.shape[:2]

    # Max Ratio scaling
    ratio_max = max(orig_w / float(DET_MODEL_WIDTH), orig_h / float(DET_MODEL_HEIGHT))
    new_w = min(int(orig_w / ratio_max), DET_MODEL_WIDTH)
    new_h = min(int(orig_h / ratio_max), DET_MODEL_HEIGHT)

    resized_img = cv2.resize(rgb_img, (new_w, new_h))

    # Pad right and bottom
    padded_img = np.zeros((DET_MODEL_HEIGHT, DET_MODEL_WIDTH, 3), dtype=np.uint8)
    padded_img[0:new_h, 0:new_w] = resized_img

    # Normalize (ImageNet)
    float_img = padded_img.astype(np.float32)
    float_img = (float_img - DET_MEAN) / DET_STD

    # Format NHWC and Quantize
    input_tensor = np.expand_dims(float_img, axis=0)
    input_tensor = apply_quantization(input_tensor, s, zp, tensor_type)

    return input_tensor, ratio_max

def order_points_cpp_style(pts):
    """ Sorts points exactly how C++ cv_point_compare + index logic does """
    pts = pts[np.argsort(pts[:, 0])] # Sort by X
    if pts[1][1] > pts[0][1]:
        idx1, idx4 = 0, 1
    else:
        idx1, idx4 = 1, 0

    if pts[3][1] > pts[2][1]:
        idx2, idx3 = 2, 3
    else:
        idx2, idx3 = 3, 2

    return np.array([pts[idx1], pts[idx2], pts[idx3], pts[idx4]], dtype=np.float32)

def get_box_score_fast(pred_map, box):
    h, w = pred_map.shape
    box = np.array(box).reshape(-1, 2)
    min_x = np.clip(np.min(box[:, 0]), 0, w - 1)
    max_x = np.clip(np.max(box[:, 0]), 0, w - 1)
    min_y = np.clip(np.min(box[:, 1]), 0, h - 1)
    max_y = np.clip(np.max(box[:, 1]), 0, h - 1)

    mask = np.zeros((max_y - min_y + 1, max_x - min_x + 1), dtype=np.uint8)
    shifted_box = (box - [min_x, min_y]).astype(np.int32)
    cv2.fillPoly(mask, [shifted_box], 1)

    crop = pred_map[min_y:max_y+1, min_x:max_x+1]
    return cv2.mean(crop, mask=mask)[0]

def unclip(box, unclip_ratio):
    poly = box.astype(np.int32).tolist()
    perimeter = cv2.arcLength(box, True)
    if perimeter == 0:
        return []
    distance = cv2.contourArea(box) * unclip_ratio / perimeter

    offset = pyclipper.PyclipperOffset()
    offset.AddPath(poly, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    expanded = offset.Execute(distance)

    if len(expanded) == 0:
        return []
    return np.array(expanded[0], dtype=np.float32)

def postprocess_det(outputs, orig_shape, ratio_max):
    pred_map = np.squeeze(outputs[0])
    orig_h, orig_w = orig_shape

    # Binarization & Dilation
    bit_map = (pred_map > BOX_THRESH).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    bit_map = cv2.dilate(bit_map, kernel, iterations=1)

    contours, _ = cv2.findContours(bit_map, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    num_contours = min(len(contours), 1000) # MAX_CANDIDATES

    res_boxes = []
    for contour in contours[:num_contours]:
        contour = contour.reshape(-1, 2)
        if len(contour) <= 2:
            continue

        rect = cv2.minAreaRect(contour)
        min_side_len = min(rect[1])
        if min_side_len < MIN_SIZE:
            continue

        score = get_box_score_fast(pred_map, contour)
        if score < BOX_SCORE_THRESH:
            continue

        box_points = cv2.boxPoints(rect)
        box_points = order_points_cpp_style(box_points)

        clip_box = unclip(box_points, UNCLIP_RATIO)
        if len(clip_box) == 0:
            continue

        clip_rect = cv2.minAreaRect(clip_box)
        clip_min_side_len = min(clip_rect[1])
        if clip_min_side_len < MIN_SIZE + 2:
            continue

        clip_box_points = cv2.boxPoints(clip_rect)
        clip_box_points = order_points_cpp_style(clip_box_points)

        # Scale coordinates back to original image
        final_box = []
        for p in clip_box_points:
            x = min(max(int(p[0] * ratio_max), 0), orig_w)
            y = min(max(int(p[1] * ratio_max), 0), orig_h)
            final_box.append([x, y])

        res_boxes.append({'box': final_box})

    return sorted(
        res_boxes,
        key=lambda region: (min(y for _, y in region["box"]), min(x for x, _ in region["box"])),
    )

# REC PIPELINE
def preprocess_rec(image, s, zp, tensor_type):
    rgb_img = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    orig_h, orig_w = rgb_img.shape[:2]

    ratio = orig_w / float(orig_h)
    new_w = min(int(REC_MODEL_HEIGHT * ratio), REC_MODEL_WIDTH)
    new_w = max(1, new_w)

    resized_img = cv2.resize(rgb_img, (new_w, REC_MODEL_HEIGHT))

    # Pad the right side with 0 (Black) BEFORE normalization, matching the working REC standalone code
    padded_img = np.zeros((REC_MODEL_HEIGHT, REC_MODEL_WIDTH, 3), dtype=np.uint8)
    padded_img[0:REC_MODEL_HEIGHT, 0:new_w] = resized_img

    # Normalize [-1.0, 1.0]
    float_img = padded_img.astype(np.float32)
    float_img = (float_img - REC_MEAN) / REC_STD

    # Format NHWC and Quantize
    input_tensor = np.expand_dims(float_img, axis=0)
    input_tensor = apply_quantization(input_tensor, s, zp, tensor_type)

    return input_tensor

def postprocess_rec(outputs, dictionary):
    pred_map = np.squeeze(outputs[0])
    if pred_map.ndim != 2 or pred_map.shape[1] != len(dictionary):
        raise ValueError(f"Unexpected recognition output shape: {pred_map.shape}")

    seq_len = pred_map.shape[0]
    text = ""
    total_score = 0.0
    valid_count = 0
    pre_idx = -1

    for i in range(seq_len):
        max_idx = int(np.argmax(pred_map[i]))
        max_score = float(pred_map[i][max_idx])

        # CTC Rules: Ignore blank (index 0) and consecutive duplicates
        if max_idx > 0 and max_idx != pre_idx:
            text += dictionary[max_idx]
            total_score += max_score
            valid_count += 1

        pre_idx = max_idx

    avg_score = total_score / valid_count if valid_count > 0 else 0.0
    return text, avg_score
