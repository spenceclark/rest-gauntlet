# /// script
# requires-python = ">=3.14,<3.15"
# dependencies = ["tiktoken==0.14.0", "tokenizers==1.0.1"]
# ///
"""Counts tokens in the reduced specification with public tokenizers.

Run with `uv run scripts/measure_spec.py`. It downloads tokenizer files and calls no model.
The counts cover the document alone, without the prompt, tools or chat template.
"""

import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import tiktoken
from tokenizers import Tokenizer

SPEC = Path(__file__).parents[1] / "src/rest_gauntlet/spec/data/openapi.json"
HUGGING_FACE = {
    "Qwen/Qwen3.5-9B": "c202236235762e1c871ad0ccb60c8ee5ba337b9a",
    "Qwen/Qwen3.8-27B": "37561816e66b5b9153b1b64c10968c18c1e6f4a0",
    "deepseek-ai/DeepSeek-V4.1-Flash-1214": "1589ebaad349c28fa53ee02584ff0b48c1728522",
    "mistralai/Mistral-Medium-3.5-128B": "ff62230e1c990bdf05bbf6efa1c73fefe094ebf4",
    "mistralai/Mistral-Large-4-1T-A52B": "6c0166e17ab8a3d504ff1553804abec9fb0993dc",
}


def count_hugging_face(repository: str, text: str) -> int:
    url = f"https://huggingface.co/{repository}/resolve/{HUGGING_FACE[repository]}/tokenizer.json"
    with urllib.request.urlopen(url, timeout=60) as response:
        tokenizer = Tokenizer.from_str(response.read().decode()).compile()
    # Some tokenizer files are saved with truncation on, which would cap the count.
    return len(tokenizer.encode(text, add_special_tokens=False, truncation=None).ids)


def count_tiktoken(encoding: str, text: str) -> int:
    return len(tiktoken.get_encoding(encoding).encode(text, disallowed_special=()))


def main() -> None:
    text = SPEC.read_bytes().decode()
    with ThreadPoolExecutor() as pool:
        jobs = {name: pool.submit(count_hugging_face, name, text) for name in HUGGING_FACE}
        jobs["tiktoken o200k_base"] = pool.submit(count_tiktoken, "o200k_base", text)
        tokens = {name: job.result() for name, job in jobs.items()}
    size = {"bytes": len(text.encode()), "characters": len(text)}
    print(json.dumps({**size, "tokens": tokens}, indent=2))


if __name__ == "__main__":
    main()
