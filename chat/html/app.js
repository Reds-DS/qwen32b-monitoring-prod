const $ = id => document.getElementById(id);
const scroller = $("scroll");
let conversation = JSON.parse(sessionStorage.getItem("conversation") || "[]");
let model = null;
let running = null; // AbortController while an answer is streaming

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

// Without a reasoning parser, vLLM streams the thinking inside <think> tags.
function split(text) {
  const match = text.match(/^\s*<think>([\s\S]*?)(?:<\/think>([\s\S]*)|$)/);
  return match ? { thinking: match[1].trim(), answer: (match[2] || "").trim() } : { thinking: "", answer: text };
}

function addUser(text) {
  $("messages").append(element("div", "user", text));
}

function addAssistant() {
  const box = element("div", "assistant");
  const details = element("details");
  const thought = element("div");
  details.append(element("summary", "", "Thinking"), thought);
  details.hidden = true;
  const answer = element("div", "answer");
  const note = element("p", "note", "Waiting for the model…");
  box.append(details, answer, note);
  $("messages").append(box);
  return {
    render({ thinking, answer: text }) {
      details.hidden = !thinking;
      thought.textContent = thinking;
      answer.innerHTML = DOMPurify.sanitize(marked.parse(text), { FORBID_TAGS: ["style", "img", "form", "input"], FORBID_ATTR: ["style"] });
      for (const link of answer.querySelectorAll("a")) { link.target = "_blank"; link.rel = "noopener noreferrer"; }
      for (const table of answer.querySelectorAll("table")) {
        const wrapper = element("div", "table");
        table.replaceWith(wrapper);
        wrapper.append(table);
      }
    },
    note(text, bad = false) {
      note.textContent = text;
      note.hidden = !text;
      note.classList.toggle("bad", bad);
    },
  };
}

async function errorText(response) {
  const body = await response.text();
  if (response.status === 401) return "The API key was refused. Check VLLM_API_KEY in .env.";
  if ([404, 502, 503, 504].includes(response.status)) return "The model can't be reached. Check that the pod and vLLM are running.";
  try {
    const data = JSON.parse(body);
    const message = data.error?.message || data.message;
    if (/context length|maximum.*tokens/i.test(message)) return "This conversation is too long for the model. Start a new chat.";
    if (message) return message;
  } catch {}
  return `The request failed (HTTP ${response.status}).`;
}

async function connect() {
  try {
    const response = await fetch("/v1/models");
    if (!response.ok) throw new Error(await errorText(response));
    model = (await response.json()).data[0].id;
    $("model").textContent = model;
    $("model").className = "";
  } catch (error) {
    model = null;
    $("model").textContent = error.message;
    $("model").className = "bad";
  }
}

async function stream(signal, onText) {
  const response = await fetch("/v1/chat/completions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    signal,
    body: JSON.stringify({
      model,
      messages: conversation,
      stream: true,
      chat_template_kwargs: { enable_thinking: $("thinking").checked },
    }),
  });
  if (!response.ok) throw new Error(await errorText(response));
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "", reason = null;
  while (true) {
    const { done, value } = await reader.read();
    if (done) throw new Error("The connection was lost before the answer was complete.");
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) {
      if (!line.startsWith("data: ")) continue;
      const data = line.slice(6).trim();
      if (data === "[DONE]") return reason;
      const chunk = JSON.parse(data);
      if (chunk.error) throw new Error(chunk.error.message || "The model returned an error.");
      const choice = chunk.choices?.[0];
      if (!choice) continue;
      reason = choice.finish_reason || reason;
      onText(choice.delta.content || "", choice.delta.reasoning || choice.delta.reasoning_content || "");
    }
  }
}

async function send(text) {
  running = new AbortController();
  $("send").textContent = "Stop";
  conversation.push({ role: "user", content: text });
  addUser(text);
  const view = addAssistant();
  scroller.scrollTop = scroller.scrollHeight;

  let content = "", reasoning = "", frame = 0;
  const current = () => {
    const parts = split(content);
    return { thinking: reasoning || parts.thinking, answer: parts.answer };
  };
  const draw = () => {
    frame = 0;
    const follow = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 60;
    const parts = current();
    view.render(parts);
    view.note(parts.answer ? "" : parts.thinking ? "Thinking…" : "Waiting for the model…");
    if (follow) scroller.scrollTop = scroller.scrollHeight;
  };

  let note = "", bad = false;
  try {
    if (!model) await connect();
    if (!model) throw new Error($("model").textContent);
    const reason = await stream(running.signal, (more, thought) => {
      content += more;
      reasoning += thought;
      frame ||= requestAnimationFrame(draw);
    });
    if (reason === "length") note = "The answer was cut off because the conversation reached the model's limit. Start a new chat.";
  } catch (error) {
    bad = error.name !== "AbortError";
    note = bad ? error.message : "Stopped.";
  }
  cancelAnimationFrame(frame);
  draw();
  view.note(note, bad);

  const { answer } = current();
  if (answer) {
    conversation.push({ role: "assistant", content: answer });
  } else {
    conversation.pop(); // nothing was answered: give the question back for another try
    if (!$("input").value) $("input").value = text;
    resize();
  }
  sessionStorage.setItem("conversation", JSON.stringify(conversation));
  running = null;
  $("send").textContent = "Send";
  $("input").focus();
}

function resize() {
  const input = $("input");
  input.style.height = "auto";
  input.style.height = input.scrollHeight + 2 + "px";
}

$("form").addEventListener("submit", event => {
  event.preventDefault();
  if (running) return running.abort();
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = "";
  resize();
  send(text);
});
$("input").addEventListener("input", resize);
$("input").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!running) $("form").requestSubmit();
  }
});
$("new").addEventListener("click", () => {
  sessionStorage.removeItem("conversation");
  location.reload();
});

for (const message of conversation) {
  if (message.role === "user") addUser(message.content);
  else {
    const view = addAssistant();
    view.render({ thinking: "", answer: message.content });
    view.note("");
  }
}
scroller.scrollTop = scroller.scrollHeight;
connect();
