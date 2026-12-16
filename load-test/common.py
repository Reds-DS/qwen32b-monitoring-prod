"""Shared by the load tests: connect to vLLM and stream one answer."""
import json
import os
import random
import time

from locust import HttpUser
from locust.exception import StopUser

MAX_TOKENS = int(os.environ.get("MAX_TOKENS") or 512)
THINKING = os.environ.get("ENABLE_THINKING", "").lower() == "true"
API_KEY = os.environ.get("VLLM_API_KEY")


class VllmUser(HttpUser):
    abstract = True

    def on_start(self):
        if API_KEY:
            self.client.headers["Authorization"] = f"Bearer {API_KEY}"
        self.base = self.host.rstrip("/")
        # Many users joining at once can have connections dropped, so try a few times.
        for attempt in range(1, 6):
            with self.client.get(f"{self.base}/v1/models", name="model lookup", timeout=30, catch_response=True) as response:
                try:
                    response.raise_for_status()
                    self.model = response.json()["data"][0]["id"]
                    return
                except Exception as error:
                    response.failure(f"attempt {attempt}: {error}")
            time.sleep(attempt * random.uniform(1, 2))
        raise StopUser()

    def ask(self, messages, name):
        """Send the messages and return the answer text, or None if the request failed."""
        body = {
            "model": self.model,
            "messages": messages,
            "max_tokens": MAX_TOKENS,
            "stream": True,
            "chat_template_kwargs": {"enable_thinking": THINKING},
        }
        start = time.perf_counter()
        first_token = None
        finished = False
        answer = []
        with self.client.post(
            f"{self.base}/v1/chat/completions", json=body, name=name,
            stream=True, timeout=(10, 120), catch_response=True,
        ) as response:
            try:
                response.raise_for_status()
                for line in response.iter_lines(chunk_size=None):
                    if not line.startswith(b"data: "):
                        continue
                    data = line[len(b"data: "):]
                    if data == b"[DONE]":
                        finished = True
                        break
                    chunk = json.loads(data)
                    if "error" in chunk:
                        raise RuntimeError(chunk["error"])
                    delta = chunk["choices"][0]["delta"] if chunk.get("choices") else {}
                    content = delta.get("content")
                    if content:
                        answer.append(content)
                    # Thinking can be streamed in a separate field.
                    if first_token is None and (content or delta.get("reasoning") or delta.get("reasoning_content")):
                        first_token = (time.perf_counter() - start) * 1000
                if not finished:
                    raise RuntimeError("stream ended before the answer was complete")
                response.success()
            except Exception as error:
                finished = False
                response.failure(str(error))
            # With streaming, Locust would otherwise only time the response headers.
            response.request_meta["response_time"] = (time.perf_counter() - start) * 1000
        if first_token is not None:
            self.environment.events.request.fire(
                request_type="TTFT", name=name, response_time=first_token,
                response_length=0, exception=None, context={},
            )
        return "".join(answer) if finished else None
