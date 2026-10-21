"""Thin synchronous batch sampler over Tinker for chat models."""
import time

import tinker
from tinker_cookbook import renderers
from tinker_cookbook.tokenizer_utils import get_tokenizer


class ChatSampler:
    def __init__(self, model: str, renderer: str, max_tokens: int = 4096, temperature: float = 0.0):
        self.renderer = renderers.get_renderer(renderer, get_tokenizer(model), model_name=model)
        self.client = tinker.ServiceClient().create_sampling_client(base_model=model)
        self.params = tinker.SamplingParams(
            max_tokens=max_tokens, temperature=temperature, stop=self.renderer.get_stop_sequences()
        )

    def chat_many(self, conversations: list[list[dict]]) -> list[dict]:
        """Submit all conversations at once; returns [{text, output_tokens, truncated}]."""
        prompts = [
            self.renderer.build_generation_prompt(
                [renderers.Message(role=m["role"], content=m["content"]) for m in conv]
            )
            for conv in conversations
        ]
        futures = [self.client.sample(prompt=p, num_samples=1, sampling_params=self.params) for p in prompts]
        out = []
        for i, f in enumerate(futures):
            for attempt in range(4):
                try:
                    seq = f.result().sequences[0]
                    break
                except Exception:  # noqa: BLE001
                    if attempt == 3:
                        raise
                    time.sleep(2**attempt)
                    f = self.client.sample(prompt=prompts[i], num_samples=1, sampling_params=self.params)
            text = renderers.get_text_content(self.renderer.parse_response(seq.tokens)[0])
            out.append(
                {"text": text, "output_tokens": len(seq.tokens), "truncated": len(seq.tokens) >= self.params.max_tokens}
            )
        return out

    def __call__(self, prompt) -> str:
        """GEPA LanguageModel protocol: str or list of messages -> str."""
        conv = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else prompt
        return self.chat_many([conv])[0]["text"]
