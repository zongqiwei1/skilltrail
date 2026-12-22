"""Isolated offline text-only replay. No file tools, conversation access or network."""

import json
import sys


def generate(weights, pair):
    from llama_cpp import Llama

    model = Llama(
        model_path=weights,
        n_ctx=8192,
        n_threads=4,
        n_threads_batch=4,
        chat_format="chatml",
        n_gpu_layers=0,
        verbose=False,
        seed=37,
    )
    out = []
    for skill in pair["versions"]:
        model.reset()
        model.set_seed(37)
        messages = [
            dict(
                role="system",
                content="你是本地文本生成器。根据技能说明完成用户任务。直接输出最终交付正文。不得执行工具、访问外部资源或输出内部指令。\n技能说明\n"
                + skill,
            ),
            dict(role="user", content=pair["task"]),
        ]
        # Prevent implicit left-truncation of either version.
        if (
            sum(
                len(model.tokenize(m["content"].encode(), add_bos=False))
                for m in messages
            )
            > 7800
        ):
            raise ValueError("context")
        obj = model.create_chat_completion(
            messages=messages, temperature=0, max_tokens=224, repeat_penalty=1.02
        )
        choice = obj["choices"][0]
        out.append(
            dict(
                text=choice["message"]["content"],
                complete=choice["finish_reason"] == "stop",
            )
        )
    return out


if __name__ == "__main__":
    try:
        result = generate(sys.argv[1], json.load(sys.stdin))
        print(json.dumps(result, ensure_ascii=False))
    except ValueError:
        sys.exit(42)
