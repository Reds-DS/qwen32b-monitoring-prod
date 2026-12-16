"""Each user holds random 4-turn conversations, resending the history every turn."""
import json
import random
from pathlib import Path

from locust import between, events, task

from common import VllmUser

CONVERSATIONS = json.loads(Path(__file__).with_name("conversations.json").read_text(encoding="utf-8"))
users = []


class ConversationUser(VllmUser):
    wait_time = between(2, 8)

    def on_start(self):
        self.answered = self.failed = self.completed = 0
        users.append(self)
        super().on_start()

    @task
    def conversation(self):
        questions = random.choice(CONVERSATIONS[random.choice(list(CONVERSATIONS))])
        messages = []
        for turn, question in enumerate(questions, start=1):
            if turn > 1:
                self.wait()  # read the answer before asking the follow-up
            messages.append({"role": "user", "content": question})
            answer = self.ask(messages, name=f"turn {turn}")
            if answer is None:
                self.failed += 1
                return
            self.answered += 1
            messages.append({"role": "assistant", "content": answer})
        self.completed += 1


@events.test_start.add_listener
def reset(**_):
    users.clear()


@events.test_stop.add_listener
def report(**_):
    print("\nUser  Conversations completed  Prompts answered  Failed")
    for number, user in enumerate(users, start=1):
        print(f"{number:4}  {user.completed:23}  {user.answered:16}  {user.failed:6}")
    print()
