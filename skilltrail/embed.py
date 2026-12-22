"""Offline sentence vectors. Run in an isolated Python with ORT and tokenizers."""

import json
from pathlib import Path
import sys


def embed(path, texts):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    ort.disable_telemetry_events()
    tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>") or 0)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(path / "model.onnx"), options, providers=["CPUExecutionProvider"]
    )
    for start in range(0, len(texts), 8):
        items = tokenizer.encode_batch(texts[start : start + 8])
        inputs = dict(
            input_ids=np.array([v.ids for v in items], dtype=np.int64),
            attention_mask=np.array([v.attention_mask for v in items], dtype=np.int64),
            token_type_ids=np.array([v.type_ids for v in items], dtype=np.int64),
        )
        hidden = session.run(
            None, {i.name: inputs[i.name] for i in session.get_inputs()}
        )[0]
        mask = inputs["attention_mask"][:, :, None]
        summed = (hidden * mask).sum(1)
        normalized = summed / np.maximum(
            np.linalg.norm(summed, axis=1, keepdims=True), 1e-9
        )
        yield from normalized.round(7).tolist()


if __name__ == "__main__":
    print(
        json.dumps(
            list(embed(Path(sys.argv[1]), json.load(sys.stdin))), allow_nan=False
        )
    )
