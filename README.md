# Qwen3-32B on RunPod: latency under load

This project measures the latency of Qwen3-32B in 16-bit precision (BF16, the
half-precision format its weights are published in) on one A100 GPU with 80 GB of
VRAM. Locust simulates real users who send multiple requests at the same time, vLLM
serves the model, and Prometheus and Grafana record the results.

## Conclusion

The setup handles **100 to 150 users**, with 1 user joining per second over a
5-minute test, while keeping acceptable performance on:

- **TTFT:** time to first token
- **E2E latency:** time to receive the full answer
- **Throughput:** tokens generated per second

To run this test (use `-u 100` for the lower end):

    docker compose run --rm locust --headless --only-summary -u 150 -r 1 -t 5m

## Next steps

Use a quantized Qwen model to improve latency without compromising accuracy on a
specified task. Accuracy will be benchmarked with
[lm-eval](https://github.com/EleutherAI/lm-evaluation-harness).

## Setup

vLLM `/metrics` and `nvidia-smi`, both over one SSH connection -> Prometheus -> Grafana.
Nothing is installed on the pod.

1. Copy `.env.example` to `.env` and fill it in. The comments say where to find each value.
2. Run `docker compose up -d --build`.
3. Open http://localhost:3000 and log in as `admin` with `GRAFANA_PASSWORD`.

The pod's address changes when it is recreated, and the SSH port can change on a
restart. Update `.env` and run `docker compose up -d` again.

## Chat

Open http://localhost:8080 to chat with the model. It starts with the rest of the
stack (`docker compose up -d`). The page is in `chat/html`, and a small nginx proxy
adds the API key so the browser never sees it. Only this PC can open it.

## Troubleshooting

- Scrape status and errors: http://localhost:9090/targets
- GPU panels empty: `docker compose logs pod-exporter`
- Latency panels empty: normal until the model receives requests.

## Load test

Each simulated user holds random 4-turn conversations from
`load-test/conversations.json`. The history is resent on every turn.

Choose the number of users (`-u`) and the duration (`-t`):

    docker compose run --rm locust --headless --only-summary -u 5 -r 1 -t 10m

`-r` is how many users join per second. Keep it at 5 or below: a large burst of new
connections gets dropped before it reaches the model. Ctrl+C stops early and still prints the results.

For the web page instead, run `docker compose --profile load-test up -d locust`
and open http://localhost:8089.

For unrelated single prompts (`load-test/prompts.json`), add
`-f /load-test/single_prompts.py` to the command.

`POST` rows are full answer times and `TTFT` rows are time to first token. The
Aggregated row mixes both, so read the other rows instead.
