"""Thin synchronous batch sampler over Tinker for chat models."""
import threading
import time

import tinker
from tinker_cookbook import renderers
from tinker_cookbook.tokenizer_utils import get_tokenizer


class ChatSampler:
    def __init__(
        self, model: str, renderer: str, max_tokens: int = 4096, temperature: float = 0.0, request_timeout: float = 300,
        model_path: str | None = None,
    ):
        self.model, self.request_timeout = model, request_timeout
        self._tok_lock = threading.Lock()  # HF fast tokenizers are not thread-safe
        self.renderer = renderers.get_renderer(renderer, get_tokenizer(model), model_name=model)
        # model_path = a trained checkpoint, e.g. tinker://.../sampler_weights/final; model still picks the tokenizer
        self.client = (tinker.ServiceClient().create_sampling_client(model_path=model_path) if model_path
                       else tinker.ServiceClient().create_sampling_client(base_model=model))
        self.params = tinker.SamplingParams(
            max_tokens=max_tokens, temperature=temperature, stop=self.renderer.get_stop_sequences()
        )

    def chat_many(self, conversations: list[list[dict]]) -> list[dict]:
        """Submit all conversations at once; returns [{text, output_tokens, truncated}]."""
        return [samples[0] for samples in self.sample_many(conversations, n=1)]

    def sample_many(self, conversations: list[list[dict]], n: int = 1) -> list[list[dict]]:
        """n samples per conversation (one request each, shared prefill); returns per-conversation lists."""
        with self._tok_lock:
            prompts = [
                self.renderer.build_generation_prompt(
                    [renderers.Message(role=m["role"], content=m["content"]) for m in conv]
                )
                for conv in conversations
            ]
        t0 = time.time()
        futures = [self.client.sample(prompt=p, num_samples=n, sampling_params=self.params) for p in prompts]
        out = []
        for i, f in enumerate(futures):
            seqs = None
            for attempt in range(4):
                try:
                    seqs = f.result(timeout=self.request_timeout).sequences
                    break
                except Exception as e:  # noqa: BLE001 - includes TimeoutError from a hung request
                    print(f"[sampler {self.model}] request {i} failed ({type(e).__name__}), retry {attempt + 1}", flush=True)
                    time.sleep(2**attempt)
                    f = self.client.sample(prompt=prompts[i], num_samples=n, sampling_params=self.params)
            if seqs is None:  # gave up: return empty samples rather than kill a long job
                out.append([{"text": "", "output_tokens": 0, "truncated": False, "error": True}] * n)
                continue
            samples = []
            for seq in seqs:
                with self._tok_lock:
                    text = renderers.get_text_content(self.renderer.parse_response(seq.tokens)[0])
                truncated = self.params.max_tokens is not None and len(seq.tokens) >= self.params.max_tokens
                samples.append({"text": text, "output_tokens": len(seq.tokens), "truncated": truncated})
            out.append(samples)
        print(f"[sampler {self.model}] {len(out)} requests x {n} in {time.time() - t0:.0f}s", flush=True)
        return out

    def __call__(self, prompt) -> str:
        """GEPA LanguageModel protocol: str or list of messages -> str."""
        conv = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else prompt
        return self.chat_many([conv])[0]["text"]
