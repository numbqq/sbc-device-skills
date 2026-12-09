# PP-OCRv4 assets for VIM 5

The detection and recognition models are adapted from the PaddleOCR project.
Amlogic distributes the static ONNX exports and the ADLA conversion recipe in
its [PP-OCRv4 system example](https://github.com/Amlogic-NN/amlnn-model-playground/tree/a1937460937559a028cd9771e82c6f9b33a014c1/examples/ppocr_v4_system).
The skill uses the example's Chinese recognition dictionary and adapts its
Python image pipeline. See the accompanying Amlogic and PaddleOCR Apache 2.0
license texts.

The models were compiled using Amlogic Edge Toolkit 1.0.0 for target `007`
(A311Y3). The detector uses the example's W8A8 configuration and sign-image
calibration dataset. The recognizer uses W8A16 with FP16 activations.

```bash
sha256sum -c SHA256SUMS.txt
```
