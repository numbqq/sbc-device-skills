#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Read text from an image using PP-OCRv4 on the VIM 5 NPU."""

from __future__ import annotations

import argparse
import json
from contextlib import ExitStack
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "ppocr"
DET_MODEL = ASSETS / "model" / "ppocr_det_static_w8a8.adla"
REC_MODEL = ASSETS / "model" / "ppocr_rec_static_w8a16.adla"
DICTIONARY = ASSETS / "ppocr_keys_v1.txt"


def tensor_parameters(runtime):
    attr = runtime.get_tensor_info()["inputs"][0]
    return float(attr["scale"]), int(attr["zp"]), int(attr["type"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Path to the input image")
    parser.add_argument(
        "--json-output", type=Path, help="Write UTF-8 JSON containing text, confidence, and box coordinates"
    )
    args = parser.parse_args()

    try:
        for path in (args.image, DET_MODEL, REC_MODEL, DICTIONARY):
            if not path.is_file():
                raise FileNotFoundError(f"File not found: {path}")

        import cv2
        from amlnn.api import AMLNN

        from vim_5_ppocr import (
            get_rotate_crop_image,
            load_dictionary,
            postprocess_det,
            postprocess_rec,
            preprocess_det,
            preprocess_rec,
        )

        image = cv2.imread(str(args.image))
        if image is None:
            raise ValueError(f"Cannot decode image: {args.image}")
        dictionary = load_dictionary(DICTIONARY)

        with ExitStack() as stack:
            detector, recognizer = AMLNN(), AMLNN()
            for runtime, model in ((detector, DET_MODEL), (recognizer, REC_MODEL)):
                if runtime.init_runtime(mode="native", enable_perf=False) != 0:
                    raise RuntimeError(f"Could not initialize AMLNN for {model.name}")
                stack.callback(runtime.uninit)
                runtime.load_model(path=str(model))

            det_input, ratio = preprocess_det(image, *tensor_parameters(detector))
            det_outputs = detector.inference(inputs=[det_input])
            if not det_outputs:
                raise RuntimeError("Text detection returned no output tensor")
            regions = postprocess_det(det_outputs, image.shape[:2], ratio)
            rec_parameters = tensor_parameters(recognizer)
            results = []
            for region in regions:
                box = region["box"]
                crop = get_rotate_crop_image(image, box)
                if crop is None:
                    continue
                rec_input = preprocess_rec(crop, *rec_parameters)
                rec_outputs = recognizer.inference(inputs=[rec_input])
                if not rec_outputs:
                    raise RuntimeError("Text recognition returned no output tensor")
                text, confidence = postprocess_rec(rec_outputs, dictionary)
                if text:
                    results.append({"text": text, "confidence": confidence, "box": box})

        if args.json_output is not None:
            args.json_output.write_text(
                json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        print(f"text_regions={len(results)}")
        for result in results:
            print(result["text"])
    except ImportError as exc:
        parser.exit(1, f"OCR dependency unavailable: {exc}. See references/vim-5-npu-ocr.md.\n")
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"OCR failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
