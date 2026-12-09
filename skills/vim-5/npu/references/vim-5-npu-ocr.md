# PP-OCRv4 image OCR on VIM 5

Use the bundled A311Y3 ADLA detector and recognizer for Chinese and English
text in still images. Run the commands from the installed skill directory.

## One-time setup

Use a VIM 5 running ARM64 Linux with a working Amlogic NPU driver and access to
`/dev/adla0`. Create an isolated Python 3.10 environment. Download the
`amlnn_edge_toolkit-1.0.0-cp310-cp310-linux_aarch64.whl` from the
[official AMLNN toolkit](https://github.com/Amlogic-NN/amlnn-toolkit/tree/main/amlnn_toolkit/whl/aarch64).

Set `AMLNN_WHEEL` to the absolute path of the downloaded wheel.

```bash
conda create -n vim5_ocr_py310 python=3.10 -y
conda run -n vim5_ocr_py310 python -m pip install \
  -r assets/ppocr/requirements.txt "$AMLNN_WHEEL"
ocr_python="$(conda run -n vim5_ocr_py310 python -c 'import sys; print(sys.executable)')"
python3 scripts/vim-5_npu_status.py status --ocr-python "$ocr_python"
```

Look for `ocr_image_ready=yes`. This checks Python imports, asset files, and
NPU device access. Run OCR on an image with known text to verify inference.

## Run OCR

```bash
conda run -n vim5_ocr_py310 python scripts/vim-5_ocr_image.py \
  /path/to/image.jpg --json-output /path/to/result.json
```

The JSON file contains an array with recognized text, recognition confidence,
and four box corners in original image pixels.
An image with no recognized text produces an empty array.

The skill installer copies both compiled models with the skill. Inference
runs offline after the Python dependencies are installed. See
[`assets/ppocr/README.md`](../assets/ppocr/README.md) for model provenance and checksums.
