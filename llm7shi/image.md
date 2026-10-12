# llm7shi/image.py - Image Input

For each provider's raw image API, with sample code, and a walkthrough of how they map onto this convention, see [docs/20261012-image-input.md](../docs/20261012-image-input.md).

## Why This Implementation Exists

Each provider takes images in its own shape: Gemini as `Part.from_bytes`, the
Responses API as `input_image` parts, Chat Completions as `image_url` parts
holding a data URL, and Ollama as an `images` field on the message. Without a
shared convention, image input would only be reachable through the
provider-specific modules, never through `compat` or `Client`.

### An `images` Key Instead of List Content
**Problem**: OpenAI-style list content (`content: [{type: text}, {type: image_url}]`)
would change `content` from `str` to a list, and validation, parameter display,
XML serialization and `Client`'s history all assume a string.

**Solution**: Images ride on an optional `images` key of `user` messages, the
shape Ollama already uses. `content` stays a string, so text-only requests are
sent exactly as before. The cost is that text and images can't be interleaved
within one message; separate messages in the same turn cover that.

### Normalized Once, Converted at Each Provider Boundary
**Problem**: Paths, `Path`s and bytes have to be read and typed somewhere; left
to each provider path or SDK, the same input could succeed on one provider and
fail, or be misread, on another.

**Solution**: `Image.load()` turns every source into bytes plus a MIME type,
and each provider path (`utils.openai_messages_to_contents`,
`openai._messages_to_responses_input` / `_messages_to_chat_messages`,
`ollama.generate_content`) converts that into its own format, placing images
before the text everywhere as Gemini recommends so the order doesn't vary by
provider. Conversion happens in the provider layer, not in `Client`, because
the target formats are provider-specific; no function gained a new argument,
only the message shape grew a key. URLs, Gemini's Files API and Pillow images
are left out to keep the convention minimal.
