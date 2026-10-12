# Image Input Across Providers

How each provider SDK takes an image alongside a prompt, and how llm7shi folds them into one convention: an `images` key on user messages, plus `Client(...)(prompt, images=[...])`. The design rationale that spans modules is kept in [llm7shi/image.md](../llm7shi/image.md); this document is the reference for the raw APIs that rationale was built on.

The SDK details below were checked against the versions installed when the feature was added: `google-genai` 2.22.0, `openai` 3.7.0, `ollama` 0.6.2. The samples show the raw SDK calls, not llm7shi. Every path was run end to end through `examples/image.py`: Ollama (a local `qwen3.5:4b`), Gemini (`gemini-3.8-flash`), OpenAI's Responses API and Chat Completions (`gpt-6-luna`, the latter with `--completion`), and OpenRouter as an OpenAI-compatible vendor (`dots-studio/dots-3-note-preview:free`). Each described the image correctly in the turn that attached it and in a follow-up that only had it through the history.

## Google (Gemini API, `google-genai`)

Images are `Part` objects in `contents`, next to text parts. The SDK offers four ways to build one:

| Form | Use |
|---|---|
| `PIL.Image.Image` passed directly in `contents` | Converted to an inline blob by the SDK (`_transformers.py`); needs Pillow |
| `types.Part.from_bytes(data=..., mime_type=...)` | Inline bytes; `mime_type` is required |
| `client.files.upload(file=...)` | Upload once, then pass the returned `File`; for large files or reuse across requests (Gemini Developer API) |
| `types.Part.from_uri(file_uri=..., mime_type=...)` | A file URI such as `gs://...` (Vertex AI) or one returned by the Files API |

`from_bytes` and `from_uri` also take `media_resolution`, which trades image tokens for detail.

```python
import mimetypes
from google import genai
from google.genai import types

client = genai.Client()

path = "photo.jpg"
# guess_type returns a (type, encoding) tuple, so `guess_type(path) or default`
# would never fall back; pick the type out first
mime_type = mimetypes.guess_type(path)[0] or "image/jpeg"
with open(path, "rb") as f:
    image = types.Part.from_bytes(data=f.read(), mime_type=mime_type)

response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents=[image, "Describe this image."],
)
print(response.text)
```

In a multi-turn request, each turn is a `types.Content(role="user" | "model", parts=[...])`, and image parts can go in any user turn. Google's guidance is to put a single image before the text.

## OpenAI Chat Completions (also OpenRouter, Groq, llama.cpp, ...)

A message's `content` changes from a string to a list of typed parts. An image part carries a URL, either a public `https://` URL or a Base64 data URL. The SDK does not read local files: a bare path in `url` is sent as-is and rejected by the server, so local images must be encoded by the caller.

```python
import base64
from openai import OpenAI

client = OpenAI()

with open("photo.jpg", "rb") as f:
    data_url = "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()

response = client.chat.completions.create(
    model="gpt-4.1-mini",
    messages=[{
        "role": "user",
        "content": [
            {"type": "text", "text": "Describe this image."},
            {"type": "image_url", "image_url": {"url": data_url, "detail": "auto"}},
        ],
    }],
)
print(response.choices[0].message.content)
```

`detail` (`"auto"`, `"low"`, `"high"`) is optional. OpenAI-compatible servers accept the same shape, but whether images actually work depends on the server and the model. llama-server, for example, needs a model loaded with its multimodal projector.

## OpenAI Responses API

The Responses API (used by llm7shi for real OpenAI, see [20260903-responses-api.md](20260903-responses-api.md)) renames the part types: text is `input_text` and images are `input_image`. An image is given by `image_url` (a URL or data URL) or by `file_id` from the Files API, and the part is flat rather than nested under `image_url`.

```python
response = client.responses.create(
    model="gpt-5.6-luna",
    input=[{
        "role": "user",
        "content": [
            {"type": "input_image", "image_url": data_url, "detail": "auto"},
            {"type": "input_text", "text": "Describe this image."},
        ],
    }],
)
print(response.output_text)
```

The SDK's `ResponseInputImageParam` marks `detail` as `Required` (`"high"`, `"low"`, `"auto"`, `"original"`), while its docstring says it defaults to `"auto"`. llm7shi omits it, and the server accepts that: a real run with `gpt-6-luna` described the image correctly, both in the turn that attached it and in a follow-up that only had it through the history. The `Required` in the type is a static-typing artifact, not a server requirement.

## Ollama (`ollama`)

Images go into a separate `images` list on the message. `content` stays a plain string. `generate()` takes the same list as a keyword argument.

```python
from ollama import chat

response = chat(
    model="qwen3.5:4b",
    messages=[{
        "role": "user",
        "content": "Describe this image.",
        "images": ["photo.jpg"],
    }],
)
print(response.message.content)
```

Each entry becomes an `ollama.Image`, whose serializer accepts a `Path`, `bytes`, or a `str`. A string is read as a file if the path exists. If it doesn't exist and ends in `.png`/`.jpg`/`.jpeg`/`.webp`, the serializer raises. Otherwise it tries to use the string as Base64. So a mistyped path to an image with any other extension (such as `.gif`) is not reported as a missing file but as invalid image data, or passes through if it happens to decode as Base64.

## Summary of the Differences

| | Gemini | Chat Completions | Responses API | Ollama |
|---|---|---|---|---|
| Where the image goes | a `Part` in the turn's `parts` | a part in a list `content` | a part in a list `content` | `images` list beside a string `content` |
| Image part | `Part.from_bytes(data, mime_type)` | `{"type": "image_url", "image_url": {"url": ...}}` | `{"type": "input_image", "image_url": ...}` | list entry |
| Local file | read it yourself (or PIL / Files API) | encode to a data URL yourself | encode to a data URL yourself (or Files API) | path accepted directly |
| MIME type | explicit argument | inside the data URL | inside the data URL | not needed |
| Text part shape | `Part(text=...)` | `{"type": "text"}` | `{"type": "input_text"}` | `content` string |
| Detail control | `media_resolution` | `detail` | `detail` | none |

Even the Responses API, from the same SDK as Chat Completions, uses different part names and nesting.

## How llm7shi Abstracts It

### One message shape: an `images` key

llm7shi's messages were already OpenAI-style `{"role", "content": str}` dicts, and validation, parameter display, XML logging and `Client`'s history all assume `content` is a string. Instead of switching to list content, user messages gain an optional `images` list, the shape Ollama already uses:

```python
from llm7shi.compat import generate_with_schema

generate_with_schema(
    [{"role": "user", "content": "Describe this image.", "images": ["photo.jpg"]}],
    model="google:gemini-2.5-flash",  # or openai:, openrouter:, llama.cpp:, ollama:
)
```

Text-only messages are therefore sent exactly as before on every provider. The trade-off is that text and images can't be interleaved inside one message. Separate user messages in the same turn cover that case. `is_openai_messages()` rejects `images` on non-user roles and non-list values, so a stray key fails early instead of being dropped by one converter and sent by another.

### Normalize once, convert at each provider boundary

`Image.load()` (`llm7shi/image.py`) accepts a path, a `Path`, bytes, or an existing `Image`, and returns bytes plus a MIME type. The type comes from the file extension, or for bytes from the PNG/JPEG/GIF/WebP signature. Reading the file in llm7shi rather than in each SDK means a missing path fails the same way everywhere, which sidesteps Ollama's path-or-Base64 guessing. Each provider path then maps the normalized image to its own format:

| Provider path | Conversion |
|---|---|
| Gemini (`utils.openai_messages_to_contents`) | `Part.from_bytes(data, mime_type)` before `Part(text=...)` |
| Responses API (`openai._messages_to_responses_input`) | `input_image` with a data URL, before `input_text` |
| Chat Completions (`openai._messages_to_chat_messages`) | list `content` with `image_url` data URLs before the text, only for messages that carry images |
| Ollama (`ollama.generate_content`) | `images` as a list of bytes |

Images are placed before the text on every path, following Gemini's recommendation, so the order doesn't depend on the provider. No function gained a parameter. Only the message shape grew a key, which keeps the low-level layer as thin as before.

### `Client`: images per turn, kept in the history

```python
from llm7shi import Client

client = Client(model="ollama:qwen3.5:4b")
client("Describe this image.", images=["photo.jpg"])
client("What colors appear in it?")  # the image is still in the history
```

`images=` attaches the images to the turn's last prompt message (not to the schema-description message that `add_json_descriptions=True` appends). They are loaded once at call time and kept as `Image` objects in the history, so follow-up questions can refer to them. In exchange, every later turn resends them and pays their input tokens again.

`to_xml()` saves an image with a path as a reference, `<image src="photo.jpg" mime="image/jpeg"/>`, to keep the log readable. Only images given as bytes are embedded as Base64. `load_xml()` reads referenced files back, so a saved history depends on those files still being in place.

`llm7shi chat` exposes the same thing interactively. `/image <path>` queues an image for the next message, `/image` lists the queue, and `/image clear` empties it. A failed turn keeps the queue so the message can simply be retyped.

### Left out on purpose

- **URLs and provider file stores** (Gemini Files API, `gs://` URIs, OpenAI `file_id`): each works on only some providers, so supporting them would break "the same call everywhere". `gemini.upload_file()` remains available for Gemini-only code.
- **`PIL.Image` input**: Pillow is not a dependency. Encoding to bytes first works with every provider.
- **`media_resolution` / `detail`**: the scales don't line up across providers, and Ollama has none. Each provider's default applies.

## Open Points

- **Other OpenAI-compatible vendors**: the Chat Completions image format has been checked against real OpenAI and OpenRouter. Groq, llama.cpp and the like accept the same shape, but support depends on the server and model, so each should be checked with a vision-capable model through `examples/image.py -m <model>`.
