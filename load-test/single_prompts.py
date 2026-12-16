"""Each user sends random, unrelated prompts."""
import json
import random
from pathlib import Path

from locust import between, task

from common import VllmUser

PROMPTS = json.loads(Path(__file__).with_name("prompts.json").read_text(encoding="utf-8"))


class SinglePromptUser(VllmUser):
    wait_time = between(2, 8)

    @task
    def chat(self):
        category = random.choice(list(PROMPTS))
        self.ask([{"role": "user", "content": random.choice(PROMPTS[category])}], name=category)
